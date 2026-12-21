"""Local wake detection. Only a boolean crosses the microphone thread boundary."""
from collections import deque
import re
import threading

import numpy as np
import speech


def triggered(audio):
    with speech.guard:
        words, _ = speech.recognizer().transcribe(
            audio, language='en', beam_size=2, hotwords='Open Ultron',
            without_timestamps=True, condition_on_previous_text=False, vad_filter=True)
        parts = list(words)
        if not parts or any(p.no_speech_prob > .5 or p.avg_logprob < -1 for p in parts):
            return False
        text = ' '.join(p.text for p in parts).casefold()
        return re.findall(r'\w+', text) in (['open', 'ultron'], ['open', 'ultra', 'on'])


def listen(cancel: threading.Event, status, opened):
    import sounddevice as sd
    # 50 ms blocks, with pre-roll to retain the initial vowel in "open".
    pre = deque(maxlen=6)
    frames = []
    loud = quiet = 0
    with sd.InputStream(samplerate=16000, channels=1, dtype='float32', blocksize=800) as mic:
        status('Listening')
        while not cancel.is_set():
            block, overflow = mic.read(800)
            samples = block[:, 0].copy()
            if overflow:
                frames.clear()
                pre.clear()
                loud = quiet = 0
            if np.mean(samples ** 2) > .009 ** 2:
                loud += 1
                quiet = 0
            else:
                quiet += 1
                loud = 0
            if not frames:
                pre.append(samples)
                if loud >= 2:
                    frames.extend(pre)
                    pre.clear()
                continue
            frames.append(samples)
            if quiet < 11 and len(frames) < 85:
                continue
            if len(frames) >= 16 and not cancel.is_set():
                hit = triggered(np.concatenate(frames))
                if hit and not cancel.is_set():
                    opened()
                    return
            frames.clear()
            quiet = loud = 0
