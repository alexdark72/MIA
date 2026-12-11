"""Reverb for MIA's voice.

Numpy only. The impulse response is synthetic (exponentially decaying noise,
fixed seed so it sounds the same every run) and is convolved with the voice in
overlap-add blocks, so it works on the small chunks the player receives and the
reverb tail carries over from one chunk to the next.
"""

from __future__ import annotations

import time

import numpy as np

SAMPLE_RATE = 24000
DECAY_SECONDS = 1.3   # time for the tail to fall by 60 dB


def _impulse(decay: float, rate: int = SAMPLE_RATE) -> np.ndarray:
    n = int(rate * decay)
    rng = np.random.default_rng(7)
    t = np.arange(n) / rate
    ir = rng.standard_normal(n) * np.exp(-6.9 * t / decay)
    # Darker tail (a one-pole low-pass) so it reads as a room, not as hiss.
    for i in range(1, n):  # n is a few tens of thousands, done once
        ir[i] = 0.55 * ir[i] + 0.45 * ir[i - 1]
    ir[0] = 0.0
    ir /= max(1e-9, float(np.sqrt(np.sum(ir ** 2))))
    return ir.astype(np.float32)


class Reverb:
    def __init__(self, amount: float = 0.0, decay: float = DECAY_SECONDS):
        self.amount = max(0.0, min(1.0, float(amount)))
        self._ir = _impulse(decay)
        self._tail = np.zeros(len(self._ir) - 1, dtype=np.float32)

    def set_amount(self, amount: float) -> None:
        self.amount = max(0.0, min(1.0, float(amount)))

    @property
    def active(self) -> bool:
        return self.amount > 0.005

    def _wet(self, x: np.ndarray) -> np.ndarray:
        n = len(x) + len(self._ir) - 1
        size = 1 << (n - 1).bit_length()
        y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(self._ir, size), size)[:n].astype(np.float32)
        y[: len(self._tail)] += self._tail
        self._tail = y[len(x):].copy()
        return y[: len(x)]

    def process(self, pcm: bytes) -> bytes:
        """int16 mono bytes in, same length out. The tail is kept for later."""
        if not pcm:
            return pcm
        if not self.active:
            self._tail[:] = 0
            return pcm
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        wet = self._wet(x)
        # Dry stays, wet is added: 100% roughly doubles the energy, so the
        # dry level is lowered a little as the effect grows.
        out = x * (1.0 - 0.35 * self.amount) + wet * (self.amount * 1.6)
        return np.clip(out, -32768, 32767).astype(np.int16).tobytes()

    def flush(self, max_seconds: float = 1.5) -> bytes:
        """What is left of the tail once the voice stops; silence in, tail out."""
        if not self.active or not np.any(np.abs(self._tail) > 1.0):
            self._tail[:] = 0
            return b""
        n = min(len(self._tail), int(SAMPLE_RATE * max_seconds))
        out = self.process(np.zeros(n, dtype=np.int16).tobytes())
        self._tail[:] = 0
        return out


# -- settings (shared by the player and the settings panel) -----------------
_cache = {"t": 0.0, "v": 0}


def get_percent() -> int:
    """Reverb intensity 0-100, re-read from the config at most once a second."""
    now = time.monotonic()
    if now - _cache["t"] > 1.0:
        try:
            from memory.config_manager import load_api_keys
            _cache["v"] = max(0, min(100, int(load_api_keys().get("voice_reverb", 0) or 0)))
        except Exception:
            _cache["v"] = 0
        _cache["t"] = now
    return _cache["v"]


def set_percent(value: int) -> int:
    from memory.config_manager import _patch_config
    v = max(0, min(100, int(value)))
    _patch_config(voice_reverb=v)
    _cache.update(t=time.monotonic(), v=v)
    return v
