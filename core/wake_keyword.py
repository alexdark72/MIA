"""
Custom wake-word detection for MIA ("MIA", "ehi MIA", "ciao MIA", "hey MIA").

WHY THIS EXISTS
    core/wake_word.py wraps openwakeword, which only ships pretrained phrases
    (such as "hey jarvis"). There is no pretrained "MIA" model, and training one
    needs a separate pipeline. This detector needs no training: it runs Vosk, an
    offline speech recogniser, with its vocabulary restricted to the wake word.
    Everything stays on the machine and the microphone is never sent anywhere.

HOW IT AVOIDS FALSE ALARMS
    "mia" is an everyday Italian word ("la mia macchina"). With a restricted
    grammar, ordinary speech comes out as "[unk]". A detection needs the word at
    the END of a SHORT utterance: "mia", "ehi mia", "ok mia" count, while
    "la mia macchina" (a word after it) or "dammi la mia" (too long) do not.
    See `is_wake_utterance`, which is pure and unit-tested.

SAME INTERFACE AS WakeWordDetector
    start(), stop(), feed(frame_int16), ready, set_threshold(). The threshold is
    accepted for compatibility and ignored: Vosk gives text, not a score.

SETUP
    pip install vosk, then the small Italian model (~50 MB) is downloaded once
    by `install()` into <models>/vosk-model-small-it-0.22.
"""

from __future__ import annotations

import json
import queue
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

from core.wake_word import WakeWordDetector

SAMPLE_RATE = 16000
WAKE_WORD = "mia"
# Words that may precede the wake word; anything else decodes to [unk].
PREFIXES = ("ehi", "hey", "ciao", "ok", "ehila")
MODEL_NAME = "vosk-model-small-it-0.22"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
UNK = "[unk]"
MAX_TOKENS = 3  # "ciao [unk] mia" at most


def grammar(wake_word: str = WAKE_WORD) -> str:
    """JSON list for KaldiRecognizer: the wake word, its prefixes, and [unk]."""
    words = [wake_word] + [f"{p} {wake_word}" for p in PREFIXES] + [UNK]
    return json.dumps(words, ensure_ascii=False)


def is_wake_utterance(text: str, wake_word: str = WAKE_WORD, max_tokens: int = MAX_TOKENS) -> bool:
    """True when `text` (a final Vosk result) is a call to the assistant.

    The wake word must be the last token and the utterance short. Pure function.
    """
    tokens = (text or "").lower().split()
    if not tokens or len(tokens) > max_tokens:
        return False
    return tokens[-1] == wake_word.lower()


def models_dir() -> Path:
    try:
        from core.paths import data

        return data("models")
    except Exception:
        return Path("models")


def model_path() -> Path:
    return models_dir() / MODEL_NAME


def is_installed() -> bool:
    import importlib.util

    return importlib.util.find_spec("vosk") is not None


def is_ready() -> bool:
    """Vosk importable AND the model folder present. Cheap, never raises."""
    try:
        return is_installed() and (model_path() / "am").is_dir()
    except Exception:
        return False


def install(logger: Callable[[str], None] = print) -> tuple[bool, str]:
    """One-click setup: pip-install vosk if missing, then download the model.
    Returns (ok, message). Never raises."""
    try:
        if not is_installed():
            import subprocess
            import sys

            logger("Wake word: installing vosk (one-time)…")
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install", "vosk"],
                capture_output=True, text=True, timeout=600,
            )
            if r.returncode != 0:
                return False, "could not install vosk: " + (r.stderr or "")[-200:]
        if not (model_path() / "am").is_dir():
            logger("Wake word: downloading the Italian speech model (~50 MB)…")
            models_dir().mkdir(parents=True, exist_ok=True)
            zpath = models_dir() / f"{MODEL_NAME}.zip"
            urllib.request.urlretrieve(MODEL_URL, zpath)
            with zipfile.ZipFile(zpath) as zf:
                zf.extractall(models_dir())
            zpath.unlink(missing_ok=True)
        return (True, "Wake word ready.") if is_ready() else (False, "model not found after download.")
    except Exception as exc:
        return False, f"setup failed: {exc}"


class KeywordWakeDetector(WakeWordDetector):
    """Always-listening 'MIA' detector. Drop-in for WakeWordDetector."""

    def __init__(self, on_detect, threshold: float = 0.5, logger=print, notify=None,
                 wake_word: str = WAKE_WORD, recognizer_factory=None):
        super().__init__(on_detect, threshold=threshold, logger=logger, notify=notify)
        self._wake_word = wake_word.lower().strip() or WAKE_WORD
        # Injectable so the logic can be tested without Vosk or a model.
        self._factory = recognizer_factory

    def _make_recognizer(self):
        if self._factory is not None:
            return self._factory()
        from vosk import KaldiRecognizer, Model, SetLogLevel

        SetLogLevel(-1)
        return KaldiRecognizer(Model(str(model_path())), SAMPLE_RATE, grammar(self._wake_word))

    def start(self) -> bool:
        if self._running:
            return True
        if self._thread is not None and self._thread.is_alive():
            self._logger("Wake word: previous detector thread is still stopping.")
            return False
        try:
            self._model = self._make_recognizer()
        except Exception as e:
            self._logger(f"Wake word: could not load Vosk model — {e}")
            self._notify("Wake word unavailable — use the WAKE NOW button.")
            self._model = None
            return False
        self._running = True
        self._ready = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="KeywordWakeThread")
        self._thread.start()
        self._logger(f"Wake word: listening for '{self._wake_word.upper()}'.")
        return True

    def _loop(self) -> None:
        rec = self._model
        while self._running:
            try:
                frame = self._queue.get()
                if frame is None or not self._running or rec is None:
                    break
                data = frame.tobytes() if hasattr(frame, "tobytes") else bytes(frame)
                if rec.AcceptWaveform(data):
                    text = json.loads(rec.Result()).get("text", "")
                else:
                    continue
                now = time.monotonic()
                if (
                    is_wake_utterance(text, self._wake_word)
                    and now - self._last_detection >= self._cooldown_seconds
                ):
                    self._drain()
                    self._last_detection = now
                    try:
                        self._on_detect()
                    except Exception as e:
                        self._logger(f"Wake word: on_detect error — {e}")
            except Exception as e:
                self._logger(f"Wake word: recognition error — {e}")
