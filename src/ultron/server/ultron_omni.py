"""Omni mode: broad read/act with confirmations only for irreversible actions.

Also hosts the omni extras that make the original Ultron assistant more capable
without changing its look:

- Omni mode state + emergency kill switch (also blocks every tool when engaged).
- A redacted audit trail (JSON lines on disk, on top of the existing SQLite
  action log).
- Automatic deep-memory helper (rule-based facts saved to the `memory` table so
  they survive restarts and are injected into every future turn).
- 3D studio: writes an interactive Three.js/WebGL scene (no Blender needed)
  into ``~/.openjarvis/studio`` and opens it in the browser.
- Automation: one-off/daily scheduled actions (open app/site, morning brief or
  ask Ultron something) run by a small background scheduler.
- Proactive monitoring: battery, RAM, disk and CPU alerts pushed as events.

Interface matches the other tool modules: TOOLS, NAMES, run(name, args, said).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir

logger = logging.getLogger(__name__)

HOME = get_config_dir()
STATE_FILE = HOME / "omni_mode.json"
AUDIT_FILE = HOME / "omni-audit.log"
OMNI_DB = HOME / "omni.db"
STUDIO_DIR = HOME / "studio"

_LOCK = threading.RLock()

_DEFAULTS: dict[str, Any] = {
    "enabled": True,  # Omni mode: broad read/act, approve only irreversible
    "kill_switch": False,
    "proactive": True,
    "auto_memory": True,
    "local_only": False,
    "kill_reason": "",
    "kill_at": 0.0,
}


# ---------------------------------------------------------------------------
# State + audit
# ---------------------------------------------------------------------------


def state() -> dict[str, Any]:
    """Current Omni settings (defaults: enabled, proactive and auto-memory on)."""
    out = dict(_DEFAULTS)
    try:
        saved = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(saved, dict) or any(
            type(saved.get(k, v)) is not bool for k, v in _DEFAULTS.items() if isinstance(v, bool)
        ):
            raise ValueError("Invalid Omni settings")
        out.update({k: saved[k] for k in _DEFAULTS if k in saved})
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        out.update(enabled=False, kill_switch=True, local_only=True, kill_reason="Cannot read Omni settings")
    return out


def set_state(**changes: Any) -> dict[str, Any]:
    with _LOCK:
        cur = state()
        for key, value in changes.items():
            if key in _DEFAULTS:
                cur[key] = value
        cur["kill_switch"] = bool(cur.get("kill_switch"))
        cur["enabled"] = bool(cur.get("enabled"))
        cur["proactive"] = bool(cur.get("proactive"))
        cur["auto_memory"] = bool(cur.get("auto_memory"))
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=1), encoding="utf-8")
        tmp.replace(STATE_FILE)
    return cur


def active() -> bool:
    """True when Omni mode is enabled and the kill switch is not engaged."""
    s = state()
    return bool(s["enabled"]) and not s["kill_switch"]


def kill_switch() -> bool:
    return bool(state().get("kill_switch"))


def offline() -> bool:
    flags = state()
    return flags["local_only"] or flags["kill_switch"]


def effective() -> bool:
    return active()


def kill(reason: str = "voice command") -> str:
    """Engage the emergency kill switch: blocks all tools, automations and cloud calls."""
    set_state(
        kill_switch=True,
        kill_reason=str(reason)[:200],
        kill_at=time.time(),
    )
    try:  # stop active PC control / vision right away
        from ultron.server import assistant_tools, pilot_mode, ultron_brain

        ultron_brain._DRAFTS.clear()
        ultron_brain._FINAL.clear()
        assistant_tools.clear_file_results()
        ultron_brain._VISION.update(on=False, mini=False, at=time.time())

        if pilot_mode.active():
            pilot_mode.set_on(False)
        from ultron.server import self_dev

        self_dev.stop()
    except Exception:
        logger.debug("pilot stop during kill switch failed", exc_info=True)
    audit("kill_switch_on", reason)
    return (
        "Emergency stop engaged. Kill switch is on: every tool, automation and "
        "background action is locked. Say 'release kill switch' when you want me back."
    )


def release() -> str:
    set_state(kill_switch=False, kill_reason="", kill_at=0.0)
    audit("kill_switch_off", "released")
    return "Kill switch released. " + ("Omni mode is on." if active() else "Omni mode remains off.")


def audit(event: str, detail: Any = "") -> None:
    """Append one redacted line to the Omni audit log (separate from the SQLite action log)."""
    try:
        from ultron.server.ultron_safety import redact

        row = {
            "ts": time.time(),
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "event": str(event)[:80],
            "detail": redact(str(detail))[:500],
        }
        line = json.dumps(row, ensure_ascii=False)
        with _LOCK:
            HOME.mkdir(parents=True, exist_ok=True)
            try:
                if AUDIT_FILE.exists() and AUDIT_FILE.stat().st_size > 600_000:
                    keep = AUDIT_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()[-1500:]
                    AUDIT_FILE.write_text("\n".join(keep) + "\n", encoding="utf-8")
            except OSError:
                pass
            with AUDIT_FILE.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except Exception:
        logger.debug("omni audit write failed", exc_info=True)


def audit_tail(limit: int = 100) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 100), 500))
    try:
        lines = AUDIT_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()[-limit:]
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for raw in reversed(lines):
        try:
            out.append(json.loads(raw))
        except ValueError:
            continue
    return out


# ---------------------------------------------------------------------------
# Auto-confirm policy for Omni mode
# ---------------------------------------------------------------------------

def auto_confirm_allowed(name: str, result: dict[str, Any], mod_name: str) -> bool:
    """Whether Omni mode may run this prepared action without asking again.

    Irreversible things (sending mail, powering the PC, deleting files, running
    a downloaded program, applying code changes, active bug-bounty scans, or
    clicks/presses on destructive targets) still require the user's explicit yes.
    """
    return (active() and name == "move_file" and result.get("action") == "move_file"
            and mod_name.rsplit(".", 1)[-1] == "assistant_tools")


# ---------------------------------------------------------------------------
# Deep memory (auto facts)
# ---------------------------------------------------------------------------

_FACT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:my name is|call me)\s+([A-Za-z][a-zA-Z]{1,20})\b", re.I), "name"),
    (re.compile(r"\b(?:i live in|i'm from|i am from|i stay in)\s+([A-Za-z][A-Za-z -]{2,40})", re.I), "city"),
    (re.compile(r"\bi (?:like|love|prefer|enjoy)\s+([^.!?]{3,80})", re.I), "preference"),
    (re.compile(r"\bi (?:work as|work at|study at|study in)\s+([^.!?]{3,60})", re.I), "work"),
    (re.compile(r"\bmy (?:favourite|favorite)\s+([a-z ]{2,20})\s+is\s+([^.!?]{2,40})", re.I), "favorite"),
    (re.compile(r"\b(?:mera naam|mera nam)\s+([A-Za-z]{2,20})", re.I), "name"),
    (re.compile(r"\b(?:main|mai)\s+([A-Za-z]{3,25})\s+(?:mein|me)\s+(?:rehta|rehti)\s+hu", re.I), "city"),
    (re.compile(r"\b(?:en peyar|en peru)\s+(?!enna\b)([A-Za-z]{2,20})", re.I), "name"),
    (re.compile(r"என் பெயர்\s+([\u0b80-\u0bff]{2,32})"), "name"),
    (re.compile(r"\bnaan\s+([A-Za-z]{3,25})\s*(?:la|le|il)\s+(?:irukken|iruken)", re.I), "city"),
]
_SKIP_FACT = re.compile(
    r"\b(password|passcode|otp|cvv|card number|api ?key|secret|token|aadhaar|pan number)\b",
    re.I,
)
_SKIP_START = re.compile(r"^(sorry|not|going|trying|just|here|ready|fine|good|ok|okay|back)\b", re.I)


def extract_facts(text: str) -> list[str]:
    """Small rule-based extractor: durable facts worth remembering across sessions."""
    if not text or len(text) < 6 or _SKIP_FACT.search(text) or re.search(
        r"\?|(?:^|\s)(?:forget|remove|delete|never remember|do not|don't|remember that)\b", text, re.I
    ):
        return []
    text = re.sub(r"\s+and\s+(?=my |i |i'm )", ". ", text, flags=re.I)
    found: list[str] = []
    for pat, kind in _FACT_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        value = m.group(m.lastindex or 1).strip(" ,.!?")
        if not value or _SKIP_START.match(value) or len(value) < 2:
            continue
        if kind == "name":
            fact = f"User's name is {value[:1].upper() + value[1:]}."
        elif kind == "city":
            fact = f"User lives in {value}."
        elif kind == "preference":
            fact = f"User likes {value}."
        elif kind == "work":
            g = m.group(0).strip()
            fact = g[0].upper() + g[1:] + "."
        elif kind == "favorite":
            fact = f"User's favorite {m.group(1).strip()} is {m.group(2).strip()}."
        else:
            fact = f"{text.strip()[:160]}."
        if fact not in found:
            found.append(fact)
    return found[:2]


def auto_remember(text: str) -> list[str]:
    """Extract + store facts from a user's message (best-effort, never raises)."""
    try:
        if not state().get("auto_memory", True) or not active() or offline():
            return []
        from ultron.server import assistant_tools

        saved = []
        for fact in extract_facts(text):
            if assistant_tools.save_fact(fact):
                saved.append(fact)
                audit("memory_auto", "Stored one fact")
        return saved
    except Exception:
        logger.debug("auto memory failed", exc_info=True)
        return []


# ---------------------------------------------------------------------------
# 3D studio (Three.js / WebGL; no Blender)
# ---------------------------------------------------------------------------

_COLORS = {
    "red": "#ff2a1f",
    "blue": "#2f7bff",
    "green": "#2fd46b",
    "gold": "#ffc247",
    "yellow": "#ffd43b",
    "purple": "#b388ff",
    "violet": "#b388ff",
    "pink": "#ff6fb5",
    "orange": "#ff8c1a",
    "cyan": "#3ee6ff",
    "white": "#e8ecf4",
    "black": "#15171c",
    "silver": "#b9c2cf",
    "grey": "#8a93a0",
    "gray": "#8a93a0",
}


def _scene_parts(desc: str) -> tuple[str, str]:
    """(base color, JS body building the scene with helpers b(), c(), s(), k(), t())."""
    low = desc.lower()
    color = next((hexv for k, hexv in _COLORS.items() if k in low), "#ff3b2e")
    lines: list[str] = []
    matched = False
    if re.search(r"\b(engine|crankshaft|slider.crank|piston)\b", low):
        return color, _ENGINE.replace("__PAINT__", color)
    # Compose bounded primitive groups. Only numbers and known colors enter the script.
    pattern = r"\b(?:(\d{1,2}) )?(?:(" + "|".join(_COLORS) + r") )?(cube|box|sphere|ball|cone|cylinder|pyramid|torus)(?:s|es)?\b"
    groups = list(re.finditer(pattern, low))[:8]
    if groups:
        specs = []
        for m in groups:
            count = max(1, min(24, int(m[1] or 1)))
            specs.extend([(m[3], _COLORS.get(m[2], color))] * count)
        specs = specs[:48]
        cols = min(8, len(specs))
        for i, (kind, shade) in enumerate(specs):
            x, y, z = (i % cols - (cols - 1) / 2) * 1.55, 0.65, (i // cols) * 1.55
            if "stack" in low:
                x, y, z = 0, 0.65 + i * 1.3, 0
            elif "circle" in low or "circular" in low:
                import math

                angle = i * math.tau / len(specs)
                dist = max(1.8, len(specs) * 0.26)
                x, z = dist * math.cos(angle), dist * math.sin(angle)
            pos = f"'{shade}',{x:.4f},{y:.4f},{z:.4f}"
            if kind in ("sphere", "ball"):
                lines.append(f"s(0.65,{pos});")
            elif kind == "cylinder":
                lines.append(f"c(0.6,0.6,1.3,{pos});")
            elif kind in ("cone", "pyramid"):
                lines.append(f"k(0.7,1.3,{pos},0,{4 if kind == 'pyramid' else 32});")
            elif kind == "torus":
                lines.append(f"t(0.5,0.15,{pos});")
            else:
                lines.append(f"b(1.3,1.3,1.3,{pos},false);")
        return color, "\n".join(lines)
    if re.search(r"\b(car|vehicle|truck|taxi|suv|race)\b", low):
        matched = True
        lines += [
            f"b(3.2, 0.55, 1.5, '{color}', 0, 0.62, 0, true);",
            "b(1.7, 0.55, 1.35, '#1b1f27', -0.15, 1.16, 0, false);",
            "b(1.5, 0.42, 1.2, '#7fd3ff', -0.15, 1.2, 0, true);",
            "for (const x of [-1.05, 1.05]) for (const z of [-0.78, 0.78]) c(0.36, 0.36, 0.28, '#111318', x, 0.36, z, Math.PI/2, 24);",
            "s(0.14, '#fff3b0', 1.56, 0.7, 0.5); s(0.14, '#fff3b0', 1.56, 0.7, -0.5);",
            "s(0.12, '#ff2a1f', -1.56, 0.72, 0.5); s(0.12, '#ff2a1f', -1.56, 0.72, -0.5);",
        ]
    if re.search(r"\b(robot|android|bot|mech|cyborg)\b", low):
        matched = True
        lines += [
            f"b(1.1, 1.35, 0.7, '{color}', 0, 2.35, 0, true);",
            "b(0.75, 0.6, 0.65, '#c7ced9', 0, 3.45, 0, true);",
            "s(0.09, '#3ee6ff', 0.2, 3.5, 0.33); s(0.09, '#3ee6ff', -0.2, 3.5, 0.33);",
            "c(0.05, 0.05, 0.35, '#c7ced9', 0, 3.95, 0, 0, 12); s(0.09, '#ff2a1f', 0, 4.15, 0);",
            "for (const sx of [-0.78, 0.78]) { b(0.32, 1.15, 0.34, '#9aa3b0', sx, 2.3, 0, true); s(0.2, '#c7ced9', sx, 1.65, 0); }",
            "for (const sx of [-0.32, 0.32]) { b(0.36, 1.4, 0.38, '#8b94a3', sx, 0.72, 0, true); b(0.48, 0.18, 0.75, '#1b1f27', sx, 0.09, 0.12, false); }",
        ]
    if re.search(r"\b(house|home|villa|cottage|hut|building)\b", low) and not re.search(r"\bcity\b", low):
        matched = True
        lines += [
            f"b(2.8, 1.8, 2.2, '{color}', 0, 0.9, 0, false);",
            "k(2.3, 1.3, '#7a1f19', 0, 2.4, 0, 0, 4);",
            "b(0.62, 1.15, 0.1, '#4a2c18', 0, 0.58, 1.12, false);",
            "b(0.55, 0.55, 0.08, '#8fe3ff', -0.85, 1.15, 1.12, false); b(0.55, 0.55, 0.08, '#8fe3ff', 0.85, 1.15, 1.12, false);",
            "b(0.3, 0.9, 0.3, '#5a5f68', 0.8, 2.45, -0.5, false);",
        ]
    if re.search(r"\b(planet|earth|world|globe|mars|jupiter|saturn)\b", low):
        matched = True
        sphere_color = "#2f7bff" if "earth" in low or "world" in low else color
        lines += [
            f"s(1.5, '{sphere_color}', 0, 1.7, 0, 48);",
            "s(0.55, '#2fd46b', 0.85, 2.25, 0.85, 16); s(0.42, '#2fd46b', -0.75, 2.4, 0.95, 16); s(0.5, '#2fd46b', -0.9, 1.3, 0.8, 16);",
            "s(0.25, '#ffffff', 0.6, 2.55, -1.0, 12); s(0.3, '#ffffff', -0.8, 1.1, -1.1, 12);",
            "t(2.5, 0.08, '#ffc247', 0, 1.7, 0, Math.PI/2.4, 0.2);",
        ]
    if re.search(r"\b(rocket|missile|spaceship|shuttle)\b", low):
        matched = True
        lines += [
            f"c(0.55, 0.55, 2.4, '{color}', 0, 2.0, 0, 0, 32);",
            "c(0.02, 0.55, 1.1, '#e8ecf4', 0, 3.75, 0, 0, 32);",
            "for (const a of [0, 2.09, 4.19]) { const f = k(0.5, 0.9, '#e8ecf4', Math.cos(a)*0.62, 0.85, Math.sin(a)*0.62, 0, 3); f.rotation.z = Math.sin(a)*0.35; f.rotation.x = Math.cos(a)*0.35; root.add(f); }",
            "c(0.3, 0.02, 0.8, '#ff8c1a', 0, 0.45, 0, 0, 20); c(0.16, 0.01, 0.45, '#ffd43b', 0, 0.2, 0, 0, 16);",
        ]
    if re.search(r"\b(city|skyline|skyline|town|metropolis)\b", low):
        matched = True
        lines += [
            "const cols = ['" + color + "', '#1e5eff', '#20c997', '#ffb703', '#9b5de5', '#f15bb5'];",
            "let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;",
            "for (let gx = -3; gx <= 3; gx++) for (let gz = -3; gz <= 3; gz++) { if (Math.abs(gx) < 1 && Math.abs(gz) < 1) continue; const h = 0.8 + rnd() * 3.6; const w = 0.55 + rnd() * 0.35; b(w, h, w, cols[Math.floor(rnd()*cols.length)], gx * 1.2, h / 2, gz * 1.2, rnd() > 0.5); }",
            f"b(1.3, 5.2, 1.3, '{color}', 0, 2.6, 0, true); s(0.22, '#ff2a1f', 0, 5.5, 0);",
        ]
    if re.search(r"\b(drone|quadcopter|helicopter)\b", low):
        matched = True
        lines += [
            f"b(0.8, 0.28, 0.8, '{color}', 0, 2.2, 0, true);",
            "for (const [x, z] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) { b(0.9, 0.08, 0.08, '#6f7783', x * 0.55, 2.2, z * 0.55, true); t(0.42, 0.06, '#b9c2cf', x, 2.32, z, Math.PI / 2, 28); }",
            "s(0.24, '#15171c', 0, 1.95, 0.15); s(0.1, '#3ee6ff', 0, 1.95, 0.36);",
        ]
    if re.search(r"\b(tree|forest|garden|flower|plant)\b", low):
        matched = True
        lines += [
            "c(0.22, 0.32, 2.0, '#5a3a22', 0, 1.0, 0, 0, 16);",
            f"s(1.15, '{color if color != '#ff3b2e' else '#2fd46b'}', 0, 2.7, 0, 24); s(0.85, '#2fd46b', 0.7, 2.2, 0.3, 20); s(0.85, '#1f9d55', -0.7, 2.25, -0.2, 20); s(0.75, '#34c77b', 0.1, 3.2, 0.1, 20);",
        ]
    if re.search(r"\b(sword|blade|katana)\b", low):
        matched = True
        lines += [
            f"b(0.26, 3.2, 0.08, '{color if color != '#ff3b2e' else '#dfe6ef'}', 0, 2.3, 0, true);",
            "b(1.1, 0.16, 0.2, '#ffc247', 0, 0.7, 0, true);",
            "c(0.09, 0.09, 0.7, '#3a2a1f', 0, 0.3, 0, 0, 16); s(0.14, '#ffc247', 0, -0.1, 0);",
        ]
    if re.search(r"\b(ring|spiral|portal|torus|donut|vortex)\b", low) and not matched:
        matched = True
        lines += [
            f"t(1.5, 0.35, '{color}', 0, 2.0, 0, 0, 0.3); t(1.0, 0.18, '#ffc247', 0, 2.0, 0, Math.PI / 2, 0.25);",
            "s(0.5, '#f4f7ff', 0, 2.0, 0, 32);",
        ]
    if not matched:
        lines += [
            f"const knot = new THREE.Mesh(new THREE.TorusKnotGeometry(1.05, 0.32, 140, 20), mat('{color}', true)); knot.position.y = 1.9; root.add(knot);",
            "t(2.2, 0.05, '#3ee6ff', 0, 1.9, 0, Math.PI / 2.4, 0.22);",
            "for (let i = 0; i < 5; i++) { const a = (i / 5) * Math.PI * 2; s(0.16, '#ffc247', Math.cos(a) * 2.1, 1.9 + Math.sin(a * 2) * 0.5, Math.sin(a) * 2.1, 14); }",
        ]
    if re.search(r"\b(star|galaxy|space|night|universe)\b", low):
        lines += [
            "const starGeo = new THREE.BufferGeometry(); const sp = []; for (let i = 0; i < 900; i++) { const r = 14 + Math.random() * 26; const t = Math.random() * Math.PI * 2, p = Math.acos(2 * Math.random() - 1); sp.push(r * Math.sin(p) * Math.cos(t), r * Math.cos(p) + 4, r * Math.sin(p) * Math.sin(t)); } starGeo.setAttribute('position', new THREE.Float32BufferAttribute(sp, 3)); root.add(new THREE.Points(starGeo, new THREE.PointsMaterial({ color: 0xbfd4ff, size: 0.18 })));",
        ]
    return color, "\n".join(lines)


_ENGINE = """
  // Single-cylinder slider-crank. Shaft along Z, piston constrained to the Y axis.
  const fill = new THREE.DirectionalLight(0xe5efff, 1.1);
  fill.position.set(-4,4,6); scene.add(fill);
  const finish = m => { m.material.metalness=.48; m.material.roughness=.34; };
  const crankRadius = 0.72, rodLength = 2.35, axleY = 1.35;
  const shaft = c(.18,.18,2.65,'#95a0b0',0,axleY,0,0,48);
  shaft.rotation.x = Math.PI/2;
  const wheel = t(1.0,.16,'__PAINT__',0,axleY,-.92);
  const arms = [-.38,.38].map(z => b(.34,1.32,.22,'__PAINT__',0,axleY,z,true));
  const pin = c(.155,.155,1.06,'#ffbe55',0,axleY,0,0,40);
  pin.rotation.x = Math.PI/2;
  const rod = b(.25,rodLength,.24,'#c8cdd7',0,2.5,0,true);
  const piston = c(.57,.57,.82,'#a9b3bd',0,4.42,0,0,64);
  const rings = [.14,.28].map(y => t(.57,.035,'#353940',0,4.42+y,0,Math.PI/2));
  const joint = c(.12,.12,1.19,'#ffbe55',0,4.42,0,0,40);
  joint.rotation.x = Math.PI/2;
  const liner = add(new THREE.CylinderGeometry(.65,.65,2.45,64,1,true),'#7acfff',0,3.75,0,false);
  [piston,rod,shaft,pin,joint,wheel,...rings,...arms].forEach(finish);
  Object.assign(liner.material,{transparent:true,opacity:.21,depthWrite:false,side:THREE.DoubleSide});
  for (const z of [-.94,.94]) {
    b(2.95,.2,.46,'#384354',0,.1,z,true);
    for (const side of [-1,1]) b(.2,1.19,.28,'#657080',side*1.34,.7,z,true);
  }
  let angle=0, running=!matchMedia('(prefers-reduced-motion: reduce)').matches;
  const drive = document.createElement('button'), step = document.createElement('button');
  const speed = document.createElement('input');
  speed.type='range'; speed.min='1'; speed.max='90'; speed.value='24';
  speed.setAttribute('aria-label','Crankshaft revolutions per minute');
  const sync = () => { drive.textContent = (running?'Stop':'Run')+' engine · '+speed.value+' rpm'; };
  drive.onclick=()=>{running=!running;sync();};
  speed.oninput=sync;
  step.textContent='Step 15°';
  step.onclick=()=>{running=false;angle+=Math.PI/12;sync();};
  document.querySelector('nav').append(drive,step,speed); sync();
  mechanism = dt => {
    if (running) angle=(angle+dt*Number(speed.value)*Math.PI/30)%(2*Math.PI);
    const x=crankRadius*Math.sin(angle), dy=crankRadius*Math.cos(angle);
    const lift=Math.sqrt(rodLength*rodLength-x*x), y=axleY+dy+lift;
    for(const arm of arms) {
      arm.position.x=x*.35; arm.position.y=axleY+dy*.35; arm.rotation.z=-angle;
    }
    wheel.rotation.z=-angle;
    pin.position.set(x,axleY+dy,0);
    rod.position.set(x/2,axleY+dy+lift/2,0);
    rod.rotation.z=Math.atan2(x,lift);
    piston.position.y=joint.position.y=y;
    rings.forEach((ring,i)=>ring.position.y=y+.14*(i+1));
  };
  resetMechanism=()=>{angle=0;running=false;mechanism(0);sync();};
  mechanism(0);
"""


_SCENE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>__TITLE__</title>
<style>
  html, body { margin: 0; height: 100%; overflow: hidden; background: #05060a; color: #e8ecf4; font-family: "Segoe UI", system-ui, sans-serif; }
  #info { position: fixed; left: 20px; top: 18px; z-index: 2; max-width: 420px; pointer-events: none; }
  #info h1 { font-size: 15px; letter-spacing: .28em; margin: 0 0 6px; color: #ff3b2e; font-weight: 700; }
  #info p { margin: 0; font-size: 13px; opacity: .78; line-height: 1.45; }
  #hint { position: fixed; right: 20px; bottom: 16px; font-size: 12px; opacity: .55; z-index: 2; }
  nav { position: fixed; left: 14px; bottom: 16px; z-index: 3; display:flex; flex-wrap:wrap; gap:6px }
  button { background: rgba(45,14,15,.94); color: #ffd7d2; border: 1px solid rgba(255,59,46,.5); border-radius: 999px; padding: 9px 12px; font: inherit; font-size: 12px; cursor: pointer; }
  button:hover,button[aria-pressed=true] { background: rgba(180,50,38,.8); }
  canvas {touch-action:none}
  @media(max-width:680px){#hint{display:none}}
</style>
</head>
<body>
<div id="info"><h1>U L T R O N &middot; 3D STUDIO</h1><p>__TITLE__</p></div>
<nav><button id="toggle">Pause rotation</button><button id="reset">Reset</button><button id="wire" aria-pressed="false">Wireframe</button><button id="save">Save PNG</button></nav>
<div id="hint">Drag to orbit &middot; scroll to zoom</div>
<script src="assets/three.min.js"></script>
<script>
window.addEventListener('load', () => {
  const error = msg => { document.querySelector('#info p').textContent = msg; document.querySelector('nav').style.display = 'none'; };
  if (!window.THREE) return error('Three.js is missing. Restore assets/three.min.js in the studio folder.');
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x05060a);
  scene.fog = new THREE.FogExp2(0x05060a, 0.022);
  const camera = new THREE.PerspectiveCamera(45, innerWidth / innerHeight, 0.1, 200);
  let renderer;
  try { renderer = new THREE.WebGLRenderer({ antialias: true }); }
  catch { return error('WebGL is unavailable. Check browser graphics acceleration.'); }
  renderer.setSize(innerWidth, innerHeight);
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  document.body.appendChild(renderer.domElement);
  scene.add(new THREE.HemisphereLight(0x8fb4ff, 0x1a0b0b, 0.75));
  const key = new THREE.DirectionalLight(0xffffff, 1.15);
  key.position.set(6, 10, 7); key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024); key.shadow.camera.left = -10; key.shadow.camera.right = 10; key.shadow.camera.top = 10; key.shadow.camera.bottom = -10;
  scene.add(key);
  const rim = new THREE.PointLight(0xff3b2e, 1.4, 30); rim.position.set(-6, 5, -5); scene.add(rim);
  const rim2 = new THREE.PointLight(0x3ee6ff, 1.0, 28); rim2.position.set(6, 3, -6); scene.add(rim2);
  const grid = new THREE.GridHelper(40, 40, 0x4a1f1f, 0x1a1d26); grid.position.y = 0.01; scene.add(grid);
  const root = new THREE.Group(); scene.add(root);
  const mat = (color, metal) => new THREE.MeshStandardMaterial({ color, metalness: metal ? 0.85 : 0.25, roughness: metal ? 0.25 : 0.55 });
  function add(geo, color, x, y, z, metal) { const m = new THREE.Mesh(geo, mat(color, metal)); m.position.set(x, y, z); m.castShadow = true; m.receiveShadow = true; root.add(m); return m; }
  const b = (w, h, d, color, x, y, z, metal) => add(new THREE.BoxGeometry(w, h, d), color, x, y, z, metal);
  const s = (r, color, x, y, z, seg) => add(new THREE.SphereGeometry(r, seg || 24, seg || 24), color, x, y, z, true);
  const c = (rt, rb, h, color, x, y, z, rz, seg) => { const m = add(new THREE.CylinderGeometry(rt, rb, h, seg || 24), color, x, y, z, true); if (rz) m.rotation.z = rz; return m; };
  const k = (r, h, color, x, y, z, ry, seg) => { const m = add(new THREE.ConeGeometry(r, h, seg || 24), color, x, y, z, false); if (ry) m.rotation.y = ry; return m; };
  const t = (R, r, color, x, y, z, rx, tube) => { const m = add(new THREE.TorusGeometry(R, r, 20, 48), color, x, y, z, true); m.rotation.x = rx || 0; if (tube) m.rotation.y = tube; return m; };
  let mechanism = null, resetMechanism = null;
  __BODY__
  root.traverse(o => { if (o.isMesh) o.castShadow = o.receiveShadow = true; });
  // Simple orbit controls (no external addons).
  let theta = 0.65, phi = 1.12, radius, auto = !matchMedia('(prefers-reduced-motion: reduce)').matches, drag = false, px = 0, py = 0;
  const bounds = new THREE.Box3();
  root.traverse(o => { if (o.isMesh) bounds.expandByObject(o); });
  const sphere = bounds.getBoundingSphere(new THREE.Sphere());
  const target = sphere.center;
  const fit = () => sphere.radius * 1.14 / Math.sin(Math.atan(Math.tan(camera.fov * Math.PI / 360) * Math.min(1, camera.aspect)));
  const reset = () => { theta = 0.65; phi = 1.12; radius = fit(); camera.far = Math.max(200, radius * 6); camera.updateProjectionMatrix(); };
  reset();
  function place() {
    camera.position.set(target.x + radius * Math.sin(phi) * Math.sin(theta), target.y + radius * Math.cos(phi), target.z + radius * Math.sin(phi) * Math.cos(theta));
    camera.lookAt(target);
  }
  const el = renderer.domElement;
  el.addEventListener('pointercancel', () => { drag = false; });
  el.addEventListener('pointerdown', e => { drag = true; px = e.clientX; py = e.clientY; el.setPointerCapture(e.pointerId); });
  el.addEventListener('pointerup', e => { drag = false; });
  el.addEventListener('pointermove', e => { if (!drag) return; theta -= (e.clientX - px) * 0.008; phi = Math.max(0.25, Math.min(1.52, phi - (e.clientY - py) * 0.006)); px = e.clientX; py = e.clientY; });
  el.addEventListener('wheel', e => { e.preventDefault(); radius = Math.max(sphere.radius * 0.5, Math.min(fit() * 3, radius * Math.exp(e.deltaY * 0.001))); }, { passive: false });
  const toggle = document.getElementById('toggle');
  const label = () => { toggle.textContent = auto ? 'Pause rotation' : 'Resume rotation'; };
  label();
  toggle.onclick = () => { auto = !auto; label(); };
  document.getElementById('reset').onclick = () => {
    auto = drag = false;
    if (resetMechanism) resetMechanism();
    label(); reset(); place(); renderer.render(scene, camera);
  };
  document.getElementById('wire').onclick = e => {
    const on = e.target.getAttribute('aria-pressed') !== 'true';
    e.target.setAttribute('aria-pressed', String(on));
    root.traverse(o => { if (o.isMesh) o.material.wireframe = on; });
  };
  document.getElementById('save').onclick = () => {
    renderer.render(scene, camera);
    const a = document.createElement('a');
    a.download = 'ultron-scene.png'; a.href = el.toDataURL('image/png'); a.click();
  };
  addEventListener('resize', () => { camera.aspect = innerWidth / innerHeight; reset(); renderer.setSize(innerWidth, innerHeight); });
  const clock = new THREE.Clock();
  function frame() {
    requestAnimationFrame(frame);
    const dt = Math.min(clock.getDelta(), 0.05);
    if (mechanism) mechanism(dt);
    if (auto && !drag) theta += dt * 0.28;
    place();
    renderer.render(scene, camera);
  }
  frame();
});
</script>
</body>
</html>
"""


def build_scene(description: str, name: str = "", open_browser: bool = True) -> dict[str, Any]:
    """Generate an interactive Three.js scene HTML file under ~/.openjarvis/studio."""
    desc = re.sub(r"\s+", " ", str(description or "")).strip()[:300]
    if not desc:
        desc = "a futuristic Ultron monument"
    _color, body = _scene_parts(desc)
    title = (name or desc[:48]).strip() or "scene"
    safe = re.sub(r"[^a-zA-Z0-9]+", "-", title.lower()).strip("-")[:40] or "scene"
    STUDIO_DIR.mkdir(parents=True, exist_ok=True)
    path = STUDIO_DIR / f"{safe}-{time.time_ns()}.html"
    html = (
        _SCENE_HTML.replace("__TITLE__", title.replace("<", "").replace(">", ""))
        .replace("__BODY__", body)
    )
    path.write_text(html, encoding="utf-8")
    opened = False
    if open_browser and not kill_switch():
        try:
            opened = webbrowser.open(path.as_uri())
        except Exception:
            logger.debug("could not open 3D scene", exc_info=True)
    audit("3d_scene", "Scene saved locally")
    return {"created": str(path), "description": desc, "opened": bool(opened)}


# ---------------------------------------------------------------------------
# Automation
# ---------------------------------------------------------------------------

_DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _omni_db():
    from ultron.server.ultron_safety import transaction

    return transaction(
        OMNI_DB,
        """
        CREATE TABLE IF NOT EXISTS automations (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            at TEXT NOT NULL,
            days TEXT DEFAULT 'daily',
            action TEXT NOT NULL,
            target TEXT DEFAULT '',
            enabled INTEGER DEFAULT 1,
            last_fired TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS fired (k TEXT PRIMARY KEY, v TEXT);
        """
    )


def _parse_at(raw: str) -> str | None:
    m = re.match(r"^\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?\s*$", str(raw or ""), re.I)
    if not m:
        return None
    h, mi, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if (ampm and not 1 <= h <= 12) or (not ampm and not m.group(2)):
        return None
    if ampm:
        h = h % 12 + (12 if ampm == "pm" else 0)
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    return f"{h:02d}:{mi:02d}"


def _parse_days(raw: str | None) -> str:
    text = str(raw or "daily").strip().lower()
    if not text or text in ("daily", "everyday", "every day", "all", "everyday day", "roz"):
        return "daily"
    if text in ("weekdays", "weekday", "workdays"):
        return "mon,tue,wed,thu,fri"
    if text in ("weekends", "weekend"):
        return "sat,sun"
    aliases = {d: d[:3] for d in "monday tuesday wednesday thursday friday saturday sunday".split()}
    picked = [aliases.get(tok, tok) for tok in re.split(r"[\s,]+", text) if tok and tok != "and"]
    return ",".join(dict.fromkeys(picked)) if all(d in _DAY_NAMES for d in picked) else ""


def add_automation(name: str, at: str, action: str, target: str = "", days: str = "daily") -> dict[str, Any]:
    name = re.sub(r"\s+", " ", str(name or "")).strip()[:80] or "Automation"
    when = _parse_at(at)
    if not when:
        return {"error": "Give the time as HH:MM (24-hour), e.g. 08:00 or 20:30."}
    act = str(action or "").strip().lower().replace(" ", "_")
    aliases = {
        "app": "open_app",
        "open": "open_app",
        "website": "open_website",
        "site": "open_website",
        "url": "open_website",
        "ask": "prompt",
        "say": "prompt",
        "message": "prompt",
    }
    act = aliases.get(act, act)
    if act not in ("open_app", "open_website", "brief", "prompt"):
        return {"error": "action must be one of: open_app, open_website, brief, prompt."}
    target = str(target or "").strip()[:400]
    if act != "brief" and not target:
        return {"error": f"'{act}' needs a target (app name, website, or the prompt)."}
    day_spec = _parse_days(days)
    if not day_spec:
        return {"error": "Use daily, weekdays, weekends, or specific weekdays such as Mon, Wed."}
    from ultron.server.ultron_safety import looks_secret

    if looks_secret(name + " " + target):
        return {"error": "Remove credentials and private codes from the schedule."}
    if act == "prompt" and re.search(r"kill\s*switch|emergency\s+stop|omni\s+(mode|on|off)", target, re.I):
        return {"error": "Emergency controls cannot be scheduled."}
    with _omni_db() as con:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("SELECT 1 FROM automations WHERE name=? COLLATE NOCASE", (name,)).fetchone():
            return {"error": "An automation with this name already exists. Choose a different name."}
        cur = con.execute(
            "INSERT INTO automations (name, at, days, action, target, enabled) VALUES (?,?,?,?,?,1)",
            (name, when, day_spec, act, target),
        )
        new_id = cur.lastrowid
    audit("automation_add", f"#{new_id} at {when} {day_spec} {act}")
    return {
        "id": new_id,
        "name": name,
        "at": when,
        "days": day_spec,
        "action": act,
        "target": target,
    }


def list_automations() -> list[dict[str, Any]]:
    try:
        with _omni_db() as con:
            rows = con.execute(
                "SELECT id, name, at, days, action, target, enabled, last_fired FROM automations ORDER BY at, id"
            ).fetchall()
    except Exception:
        return []
    return [
        {
            "id": r[0],
            "name": r[1],
            "at": r[2],
            "days": r[3],
            "action": r[4],
            "target": r[5],
            "enabled": bool(r[6]),
            "last_fired": r[7],
        }
        for r in rows
    ]


def remove_automation(id_or_name: str) -> str:
    key = str(id_or_name or "").strip()
    if not key:
        return "Say which automation to remove (id or name)."
    with _omni_db() as con:
        if key.lstrip("#").isdigit():
            n = con.execute(
                "DELETE FROM automations WHERE id=?", (int(key.lstrip("#")),)
            ).rowcount
        else:
            matches = con.execute("SELECT id FROM automations WHERE name=? COLLATE NOCASE", (key,)).fetchall()
            if len(matches) != 1:
                return "Use the exact name or number of one automation."
            n = con.execute("DELETE FROM automations WHERE id=?", matches[0]).rowcount
    if n:
        audit("automation_remove", key)
    return f"Removed {n} automation(s)." if n else "No matching automation."


def _run_automation(a: dict[str, Any]) -> None:
    if not active() or offline():
        return
    act, target = a["action"], a["target"]
    try:
        if act == "open_app":
            from ultron.server import pc_control

            res = pc_control.run("open_app", {"name": target}, f"open {target} automatically")
            if isinstance(res, dict) and "confirm" in res:
                res = "Skipped: needs interactive approval."
            audit("automation_run", f"{a['name']}: open_app {target} -> {res}")
        elif act == "open_website":
            from ultron.server import pc_control

            res = pc_control.run("open_website", {"url_or_search": target}, f"open {target}")
            if isinstance(res, dict) and "confirm" in res:
                res = "Skipped: needs interactive approval."
            audit("automation_run", f"{a['name']}: open_website {target} -> {res}")
        elif act == "brief":
            from ultron.server import assistant_tools

            text = assistant_tools.scheduled_brief()
            if not text or not active() or offline():
                return
            assistant_tools.push_event("brief", text)
            audit("automation_run", f"{a['name']}: brief")
        elif act == "prompt":
            from ultron.server import assistant_tools, ultron_brain

            # Scheduled text is never a new operator, a confirmation, or a tool request.
            text = ultron_brain._chat([{"role": "user", "content": target}], tools=False).get("content")
            if not text or not active() or offline():
                return
            assistant_tools.push_event("automation", f"{a['name']}: {text}")
            audit("automation_run", f"{a['name']}: prompt")
    except Exception as exc:
        logger.warning("Automation %s failed: %s", a.get("name"), exc)
        audit("automation_error", f"{a.get('name')}: {exc}")


def _automation_loop() -> None:
    while True:
        try:
            if active() and not offline():
                now = datetime.now()
                today = now.strftime("%Y-%m-%d")
                hhmm = now.strftime("%H:%M")
                day = _DAY_NAMES[now.weekday()]
                with _omni_db() as con:
                    due = con.execute(
                        "SELECT id, name, at, days, action, target, last_fired FROM automations "
                        "WHERE enabled=1 AND at=?",
                        (hhmm,),
                    ).fetchall()
                    for row in due:
                        _id, name, at, days, action, target, last = row
                        if last == today:
                            continue
                        dayset = "daily" if days == "daily" else days.split(",")
                        if days == "daily" or day in dayset:
                            con.execute(
                                "UPDATE automations SET last_fired=? WHERE id=? AND last_fired<>? AND enabled=1",
                                (today, _id, today),
                            )
                            if not con.execute("SELECT changes()").fetchone()[0]:
                                continue
                            threading.Thread(
                                target=_run_automation,
                                args=(
                                    {
                                        "id": _id,
                                        "name": name,
                                        "at": at,
                                        "action": action,
                                        "target": target,
                                    },
                                ),
                                daemon=True,
                            ).start()
        except Exception:
            logger.debug("automation loop error", exc_info=True)
        time.sleep(10)


# ---------------------------------------------------------------------------
# Proactive monitoring
# ---------------------------------------------------------------------------

_COOLDOWN: dict[str, float] = {}
_PROACTIVE_LAST: dict[str, float] = {}


def _notify(kind: str, text: str, cooldown_s: float) -> None:
    now = time.time()
    if now - _COOLDOWN.get(kind, 0.0) < cooldown_s:
        return
    _COOLDOWN[kind] = now
    try:
        from ultron.server import assistant_tools

        assistant_tools.push_event("proactive", text)
        audit("proactive", f"{kind}: {text}")
    except Exception:
        logger.debug("proactive push failed", exc_info=True)


def _proactive_check() -> None:
    import shutil

    try:
        import psutil
    except Exception:
        return
    try:
        bat = psutil.sensors_battery()
        if bat is not None and not bat.power_plugged and 0 < bat.percent <= 20:
            _notify(
                "battery",
                f"Battery is low at {round(bat.percent)} percent. Plug in the charger, sir.",
                1800,
            )
        vm = psutil.virtual_memory()
        if vm.percent >= 93:
            _notify(
                "ram",
                f"Memory is almost full at {round(vm.percent)} percent. Close something heavy, sir.",
                1500,
            )
        for drive in {HOME.anchor, Path(__file__).resolve().anchor}:
            free_gb = shutil.disk_usage(drive).free / 2**30
            if free_gb < 6:
                _notify(
                    "disk-" + drive,
                    f"Only {free_gb:.1f} GB free on {drive}. Review large files in Windows Storage.",
                    3600,
                )
        cpu = psutil.cpu_percent(interval=None)
        hot = _PROACTIVE_LAST.get("cpu_streak", 0.0) + 1 if cpu >= 95 else 0
        _PROACTIVE_LAST["cpu_streak"] = hot
        if hot >= 3:
            _PROACTIVE_LAST["cpu_streak"] = 0
            try:
                processes = list(psutil.process_iter(["name", "cpu_percent"]))
                time.sleep(0.3)
                top = sorted(((p.cpu_percent(), p.info["name"]) for p in processes
                              if p.pid and p.is_running() and p.info.get("name")), reverse=True)
                who = ", ".join(n for pct, n in top[:2] if pct > 0)
            except Exception:
                who = ""
            _notify(
                "cpu",
                "CPU has been maxed out for a while" + (f" ({who})" if who else "") + ", sir.",
                900,
            )
    except Exception:
        logger.debug("proactive check failed", exc_info=True)


def _proactive_loop() -> None:
    time.sleep(25)  # let startup finish before watching
    try:
        import psutil

        psutil.cpu_percent(interval=None)
    except Exception:
        pass
    while True:
        try:
            if state().get("proactive", True) and active():
                _proactive_check()
        except Exception:
            logger.debug("proactive loop error", exc_info=True)
        time.sleep(30)


_BG_STARTED = {"done": False}
_BG_LOCK = threading.Lock()


def start_background() -> None:
    """Start automation scheduler + proactive monitor once."""
    with _BG_LOCK:
        if _BG_STARTED["done"]:
            return
        _BG_STARTED["done"] = True
    threading.Thread(target=_automation_loop, name="ultron-automation", daemon=True).start()
    threading.Thread(target=_proactive_loop, name="ultron-proactive", daemon=True).start()


# ---------------------------------------------------------------------------
# Tool interface (same shape as pc_control / assistant_tools)
# ---------------------------------------------------------------------------

_S = {"type": "string"}


def _fn(
    name: str, desc: str, props: dict[str, Any] | None = None, required: list[str] | None = None
) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {
                "type": "object",
                "properties": props or {},
                "required": required or [],
            },
        },
    }


TOOLS = [
    _fn(
        "make_3d_scene",
        "Create an interactive 3D Three.js/WebGL scene (car, robot, house, planet, city, "
        "drone, rocket, tree, sword, abstract...) and open it in the browser. No Blender needed.",
        {"description": _S, "name": _S},
        ["description"],
    ),
    _fn(
        "add_automation",
        "Schedule a repeating action every day (or chosen weekdays): open an app, open a website, "
        "give the morning brief, or ask Ultron a prompt. 'at' is 24-hour HH:MM.",
        {
            "name": _S,
            "at": _S,
            "action": _S,
            "target": _S,
            "days": _S,
        },
        ["name", "at", "action"],
    ),
    _fn("list_automations", "List scheduled automations."),
    _fn(
        "remove_automation",
        "Remove a scheduled automation by its id or name.",
        {"id_or_name": _S},
        ["id_or_name"],
    ),
]
NAMES = {t["function"]["name"] for t in TOOLS}


def run(name: str, args: dict[str, Any], said: str) -> Any:
    if not active():
        return "Omni mode is off. Enable it to use this tool."
    if name == "make_3d_scene":
        if not re.search(r"\b(3d|three\.?js|webgl|scene|model|render|visuali[sz]e|design)\b", said or "", re.I):
            if not re.search(r"\b(car|robot|house|planet|city|rocket|drone|tree|sword|spaceship|galaxy)\b", said or "", re.I):
                return "Only create a 3D scene when the user asks for a 3D model or scene."
        scene = build_scene(str(args.get("description", "")), str(args.get("name", "")))
        if not scene["opened"]:
            return f"Saved the scene at {scene['created']}. I couldn't open the browser."
        # A sentence, not a dict: the model tends to repeat the tool result as its
        # answer, and this is what the user hears.
        return (
            f"Opened a 3D scene of {scene['description']} in the browser "
            f"({Path(scene['created']).name}). Drag to orbit, scroll to zoom."
        )
    if name == "add_automation":
        if not re.search(
            r"\b(every|each|daily|automate|automatically|weekdays?|weekends?|"
            r"(?:create|add|set up) (?:an? )?(?:automation|routine)|roz|har din)\b",
            said or "",
            re.I,
        ):
            return "Only add automations when the user asks to schedule something recurring."
        res = add_automation(
            str(args.get("name", "")),
            str(args.get("at", "")),
            str(args.get("action", "")),
            str(args.get("target", "")),
            str(args.get("days", "daily")),
        )
        if "error" in res:
            return res["error"]
        return f"Scheduled '{res['name']}' at {res['at']} ({res['days']}) for {res['action']}."
    if name == "list_automations":
        return {"automations": list_automations()}
    if name == "remove_automation":
        key = str(args.get("id_or_name", "")).strip()
        if not key or not re.search(r"\b(remove|cancel|delete)\b.*\b(automation|routine)s?\b", said, re.I):
            return "Specify which automation to remove."
        if key.lower() not in said.lower():
            return "Say the exact automation name or number to remove."
        return {"confirm": f"Remove automation {key}? Say yes or cancel.",
                "action": "remove_automation", "args": {"id_or_name": key}}
    return f"Unknown omni tool {name}"


def execute(action: str, args: dict[str, Any]) -> str:
    if action == "remove_automation" and active():
        return remove_automation(args["id_or_name"])
    return f"Unknown action {action}"


if __name__ == "__main__":  # self-check
    print("omni state:", state())
    print("extract:", extract_facts("My name is Siva and I live in Hyderabad. I like biryani."))
    print("3d parts:", "cube" in _scene_parts("build a 3d car in red")[1] or "b(" in _scene_parts("build a 3d car in red")[1])
    print("auto confirm open_url:", auto_confirm_allowed("open_website", {"action": "open_url", "confirm": "x"}, "ultron.server.pc_control"))
    print("auto confirm power:", auto_confirm_allowed("power", {"action": "power", "confirm": "x"}, "ultron.server.assistant_tools"))
