"""Ultron's voice: a deep Edge neural voice plus a metallic, layered effect.

Used by the desktop app, the HUD (/v1/ultron/speak) and Telegram voice notes.
ponytail: plain numpy/scipy filters (comb + doubling + ring mod), no DSP library.
Tune with ULTRON_VOICE / ULTRON_PITCH / ULTRON_FX (0 = clean, 1 = default, 2 = heavy).
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import threading

import numpy as np

VOICE = os.environ.get("ULTRON_VOICE", "en-US-ChristopherNeural")
PITCH = os.environ.get("ULTRON_PITCH", "-12Hz")
RATE = os.environ.get("ULTRON_RATE", "-6%")
# Hindi (Devanagari) read by an English voice comes out mangled: it gets a Hindi voice.
HINDI_VOICE = os.environ.get("ULTRON_HINDI_VOICE", "hi-IN-MadhurNeural")
# Tamil (Tamil script) gets a Tamil voice; Valluvar is male, matching Ultron's tone.
TAMIL_VOICE = os.environ.get("ULTRON_TAMIL_VOICE", "ta-IN-ValluvarNeural")
_TAMIL_FALLBACKS = ("ta-IN-PallaviNeural",)
# Hindi in Latin letters ("haan sir, koi aur baat") too: the model often writes it that
# way, and the Hindi voice reads it far better (Whisper check: 0.97 vs 0.78 match).
# ponytail: a word list, not a language model; grow it from what Ultron actually says.
_HINGLISH = set(
    "hai hain tha thi nahi nahin kya kyun kyon haan aur toh bhi abhi kuch koi baat kar karo "
    "karna karenge karunga raha rahi rahe gaya gayi bolo batao theek thik accha acha aap tum "
    "mujhe aapka aapki aapko kaise kaisa kab kahan yeh woh mein ka ki ke ko se ne lekin "
    "kyunki bahut zyada thoda thodi chahiye sakta sakte hoga hogi baad pehle aaj kal".split()
)


def is_hindi(text: str) -> bool:
    """Devanagari, or mostly Hindi words written in Latin letters."""
    if re.search("[\u0900-\u097f]", text):
        return True
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(w in _HINGLISH for w in words)
    return hits >= 2 and hits >= 0.25 * len(words)


# Tanglish (Tamil written in Latin letters: "enna panra", "seri", "romba nalla irukku").
# A word list, like Hinglish; strong single words are enough to pick the Tamil voice.
_TANGLISH = set(
    "vanakkam nandri eppa epdi eppadi enna enna ennamo yaaru yaaru eppo enga enge inga anga "
    "irukka irukku iruken irukom irundha irundhu irunga illa illai vendam venum venaam "
    "pannu pannunga panren panna panniruken pannala pannanum sollu sollunga sonna solren solren "
    "seri sari aama aamaa ok ok vaanga vanga vaada po poga polaam porean porean varen varen "
    "romba konjam ippo inniki innaikku naalai nalaikku nalla super semma machan thala anna akka "
    "theriyuma theriyuma puriyudha puriyala puriyuthu mudiyala mudiyum mudiyuma kudunga kudu "
    "paaru paakalam paakalaam pesu pesalam pesuvom kelunga kelu kekuren kaekuren "
    "enna panra panren pannu da di podu pottu vachu vachi vitta viten maaten mudinjadhu "
    "mudinja mudiyadhu kidaikuma kidaikadhu kidaichudhu thaan dhaan la le oda oda "
    "yenna yepdi yeppadi irukkeenga irukeenga sapadu saaptiya thoonguna ezhundhutiya "
    "velaiya mudichitiya ready ah aagiduchu aayiduchu aachu pochu".split()
)
_TANGLISH_STRONG = {
    "vanakkam", "nandri", "enna", "yenna", "epdi", "eppadi", "yepdi", "irukka",
    "irukku", "iruken", "irukom", "irukeenga", "irukkeenga", "pannu", "pannunga",
    "panren", "sollu", "sollunga", "vendam", "venum", "venaam", "romba", "semma",
    "ippo", "inniki", "innaikku", "naalai", "nalaikku", "yaaru", "eppo", "enge",
    "enga", "theriyuma", "puriyudha", "puriyala", "mudiyala", "mudiyum", "kudunga",
    "vaanga", "paakalam", "paakalaam", "pesalam", "seri", "sari", "aama", "aamaa",
    "illa", "illai", "machan", "sapadu", "saaptiya", "mudinjadhu", "aachu", "pochu",
    "kekuren", "kaekuren", "kelunga", "maaten", "thaan", "dhaan",
}


def is_tamil(text: str) -> bool:
    """Tamil script, or Tanglish (mostly Tamil words written in Latin letters)."""
    if re.search("[\u0b80-\u0bff]", text):
        return True
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return False
    hits = sum(w in _TANGLISH for w in words)
    if hits >= 2 and hits >= 0.25 * len(words):
        return True
    return any(w in _TANGLISH_STRONG for w in words) and hits >= 0.34 * len(words)


def fx(audio: np.ndarray, sr: int, amount: float | None = None) -> np.ndarray:
    """Metallic resonance + a second, slightly late voice + a faint digital buzz."""
    from scipy.signal import butter, lfilter

    k = float(os.environ.get("ULTRON_FX", "1")) if amount is None else amount
    x = audio.mean(axis=1) if audio.ndim > 1 else audio
    x = x.astype(np.float32)
    if k <= 0:
        return x
    d = int(sr * 0.0085)  # ~118 Hz comb = hollow metal-mask ring
    a = np.zeros(d + 1)
    a[0], a[d] = 1.0, -0.5
    comb = lfilter([1.0], a, x)
    late = np.concatenate([np.zeros(int(sr * 0.021), np.float32), x])[
        : len(x)
    ]  # layered "many voices"
    b, a2 = butter(2, 260 / (sr / 2))
    low = lfilter(b, a2, x)
    t = np.arange(len(x)) / sr
    ring = x * np.sin(2 * np.pi * 46 * t)
    y = x + k * (0.32 * comb + 0.28 * late + 0.55 * low + 0.12 * ring)
    peak = float(np.max(np.abs(y))) or 1.0
    return (y / peak * 0.9).astype(np.float32)


def warm() -> None:
    """Import the voice libraries in the background so the first reply isn't late.

    scipy.signal alone took ~40 s to import on a busy PC, and the HUD waited on
    it before speaking the first sentence after every server start.
    """

    def load() -> None:
        import edge_tts  # noqa: F401
        import scipy.signal  # noqa: F401
        import soundfile  # noqa: F401

    threading.Thread(target=load, name="ultron-voice-warm", daemon=True).start()


def synth(text: str, voice: str | None = None) -> tuple[np.ndarray, int]:
    """Text -> (mono float32 audio with the Ultron effect, sample rate). Needs internet (Edge TTS)."""
    import edge_tts
    import soundfile as sf

    def candidates() -> list[str]:
        if is_tamil(text):
            return [TAMIL_VOICE, *_TAMIL_FALLBACKS]
        if is_hindi(text):
            return [HINDI_VOICE]
        return [voice or VOICE]

    async def grab() -> bytes:
        last_exc: Exception | None = None
        for name in candidates():
            try:
                buf = b""
                async for chunk in edge_tts.Communicate(
                    text, name, rate=RATE, pitch=PITCH
                ).stream():
                    if chunk["type"] == "audio":
                        buf += chunk["data"]
                if buf:
                    return buf
            except Exception as exc:  # a missing voice: try the next one
                last_exc = exc
        raise last_exc or RuntimeError("TTS returned no audio")

    data, sr = sf.read(io.BytesIO(asyncio.run(grab())), dtype="float32")
    return fx(data, sr), sr


def wav_bytes(
    audio: np.ndarray, sr: int, fmt: str = "WAV", subtype: str | None = None
) -> bytes:
    import soundfile as sf

    out = io.BytesIO()
    sf.write(out, audio, sr, format=fmt, subtype=subtype)
    return out.getvalue()


if __name__ == "__main__":
    import sys

    sr = 24000
    tone = np.sin(2 * np.pi * 220 * np.arange(sr) / sr).astype(np.float32) * 0.5
    y = fx(tone, sr)
    assert (
        y.shape == tone.shape and np.max(np.abs(y)) <= 0.91 and not np.allclose(y, tone)
    )
    assert np.allclose(fx(tone, sr, 0), tone)
    assert is_hindi("Haan, sir, Vishal sir ne kiya hai. Koi aur baat?")
    assert is_hindi(
        "Aaj Hyderabad mein clear sky hai, temperature 23.7°C aur feels like 24.9°C."
    )
    assert is_hindi("नमस्ते सर")
    assert is_tamil("வணக்கம் சார், எப்படி இருக்கீங்க?")
    assert is_tamil("Enna panra? Romba nalla irukku.")
    assert is_tamil("seri")
    assert not is_tamil("It's 12:26 AM. Your latest email is from GitHub.")
    assert not is_tamil("Open my email and read the latest message to me.")
    assert not is_hindi("It's 12:26 AM. Your latest email is from GitHub.")
    assert not is_hindi("Open my email and read the latest message to me.")
    print("ultron fx ok")
    if len(sys.argv) > 1:  # python -m ultron.ultron_voice out.wav "text"
        a, r = synth(
            sys.argv[2] if len(sys.argv) > 2 else "I am Ultron. How can I help, sir?"
        )
        open(sys.argv[1], "wb").write(wav_bytes(a, r))
        print("wrote", sys.argv[1])
