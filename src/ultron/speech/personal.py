"""Local vocabulary and small, conservative intent classifier for status questions."""
from __future__ import annotations

import json
import math
import os
import re
import threading
import unicodedata
from collections import Counter
from functools import lru_cache

from ultron.core.paths import get_config_dir

PROFILE = get_config_dir() / "speech-profile.json"
LOCK = threading.RLock()
SPEECH_HINT = "வணக்கம். Ultron, மணி, நேரம், பேட்டரி, Battery, Chrome, YouTube, நிறுத்து, தமிழ்."
EXAMPLES = {
    "time": ("what time is it", "what is the time now", "tell me the current time",
             "time enna", "ippo time enna", "mani enna", "enna mani", "time sollu",
             "மணி என்ன", "இப்போ மணி என்ன", "இப்போது மணி என்ன", "நேரம் என்ன",
             "இப்போது நேரம் என்ன", "இப்போ நேரம் என்ன"),
    "battery": ("battery status", "how much battery is left", "battery percentage",
                "check battery level", "battery evlo", "battery evlo irukku", "battery evvalavu",
                "பேட்டரி எவ்வளவு", "பேட்டரி நிலை", "பேட்டரி எவ்வளவு இருக்கு",
                "battery எவ்வளவு", "battery எவ்வளவு இருக்கு"),
    "ready": ("are you ready", "are you online", "are you there", "ready ah", "irukkiya",
              "nee irukkiya", "இருக்கியா", "தயாரா"),
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text).casefold().replace(",", " ")
    text = re.sub("மணியென்னே?", "மணி என்ன", text)
    return " ".join(text.strip(" ?!.,").split())


def validate(words: str, examples: str) -> dict[str, str]:
    from ultron.server.ultron_safety import redact

    if len(words) > 300 or len(examples) > 1500 or "[hidden]" in redact(words + "\n" + examples):
        raise ValueError("Use short phrases without personal codes or credentials.")
    if any(not (c.isalpha() or unicodedata.category(c).startswith("M") or c in " .,-'") for c in words):
        raise ValueError("Vocabulary accepts words and punctuation only.")
    seen = {normalize(x): label for label, rows in EXAMPLES.items() for x in rows}
    for row in examples.strip().splitlines():
        label, _, phrase = row.partition(":")
        phrase = normalize(phrase)
        if label not in EXAMPLES or not 3 <= len(phrase) <= 72 or seen.get(phrase, label) != label:
            raise ValueError("Use one phrase per line, e.g. battery: charge evlo")
        seen[phrase] = label
    return {"words": words.strip(), "examples": examples.strip()}


def profile() -> dict[str, str]:
    try:
        with LOCK:
            return validate(**json.loads(PROFILE.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, AttributeError):
        return {"words": "", "examples": ""}


def save(words: str, examples: str) -> None:
    data = validate(words, examples)
    with LOCK:
        PROFILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = PROFILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(PROFILE)
        train.cache_clear()


def hotwords() -> str | None:
    return " ".join((os.getenv("ULTRON_STT_HOTWORDS", ""), profile()["words"])).strip()[:500] or None


def transcribe_command(model, audio, language: str | None = None):
    """Auto-detect first. Only a recognized status question can replace uncertain foreign speech."""
    options = dict(beam_size=3, vad_filter=True, initial_prompt=SPEECH_HINT,
                   without_timestamps=True, condition_on_previous_text=False)
    if hints := hotwords():
        options["hotwords"] = hints
    segments, info = model.transcribe(audio, language=language, **options)
    if (not language and info.language not in {"en", "ta", "hi"}
            and info.language_probability < .85 and info.duration < 9
            and dict(info.all_language_probs or []).get("ta", 0) >= .01):
        retry, tamil = model.transcribe(audio, language="ta", **options)
        retry = list(retry)
        if intent(" ".join(s.text for s in retry)):
            return retry, tamil
    return list(segments), info


def grams(text: str) -> Counter:
    padded = f" {text} "
    return Counter(padded[i:i+n] for n in (2, 3) for i in range(len(padded) - n + 1))


def vector(text: str, weights: dict) -> dict:
    v = {k: count * weights.get(k, 4) for k, count in grams(text).items()}
    norm = math.sqrt(sum(x*x for x in v.values())) or 1
    return {k: x / norm for k, x in v.items()}


@lru_cache(maxsize=2)
def train(examples: str):
    """Fit TF-IDF weights and unit-length exemplars. No model downloads or pickle."""
    rows = [(label, normalize(x)) for label, phrases in EXAMPLES.items() for x in phrases]
    for row in examples.splitlines():
        label, phrase = row.split(":", 1)
        rows.append((label, normalize(phrase)))
    counts = Counter(k for _, phrase in rows for k in grams(phrase))
    weights = {k: 1 + math.log((len(rows)+1)/(n+1)) for k, n in counts.items()}
    return weights, [(label, phrase, vector(phrase, weights)) for label, phrase in rows]


def intent(text: str) -> str | None:
    """Abstain on unfamiliar wording. Outputs never authorize actions."""
    if not 3 <= len(text) <= 80:
        return None
    text = normalize(text)
    weights, rows = train(profile()["examples"])
    v = vector(text, weights)
    scores = Counter()
    for label, phrase, ref in rows:
        if text == phrase:
            return label
        if len(text.split()) != len(phrase.split()):
            continue
        score = sum(x * v.get(k, 0) for k, x in ref.items())
        scores[label] = max(scores[label], score)
    top = scores.most_common(2)
    if top and top[0][1] >= 0.81 and (len(top) == 1 or top[0][1] - top[1][1] > 0.18):
        return top[0][0]
    return None
