"""
Edge TTS — Microsoft's neural voices, free, no account and no key.

WHY IT IS HERE NEXT TO PIPER
    Piper runs on this computer and needs nothing but a download. Edge TTS
    needs internet for every sentence, but its Italian voices (Elsa, Isabella,
    Diego) are among the most natural freely available: prosody, breathing
    pauses and intonation are close to a person reading aloud. The panel lets
    anyone choose; neither is hard-wired.

    Text is sent to Microsoft's online service to be spoken. For a fully
    private assistant, choose Piper.

HOW IT FITS THE PIPELINE
    The contract is the same as Piper's: `speak(text, voice, language)` yields
    24 kHz mono 16-bit PCM in small chunks. Edge returns MP3, which is decoded
    with PyAV (`av`, already a dependency of this project) and resampled to the
    speaker rate. The engine already hands this provider one sentence at a time,
    so the first sentence starts playing while the next is still being written.

LANGUAGE
    When "follow the language you speak" is on and Whisper reported a language,
    the matching voice is used (Italian -> Elsa, English -> Aria, ...). Italian
    is the default when nothing is known.
"""

from __future__ import annotations

import io
from importlib.util import find_spec
from typing import AsyncIterator

from . import audio
from .base import DEFAULT_CAPS, Field

DEFAULT_VOICE = "it-IT-ElsaNeural"

# language code (as Whisper reports it) -> a good default voice
LANGUAGE_VOICES = {
    "it": "it-IT-ElsaNeural",
    "en": "en-US-AriaNeural",
    "es": "es-ES-ElviraNeural",
    "fr": "fr-FR-DeniseNeural",
    "de": "de-DE-KatjaNeural",
    "pt": "pt-BR-FranciscaNeural",
    "ru": "ru-RU-SvetlanaNeural",
    "tr": "tr-TR-EmelNeural",
    "uz": "uz-UZ-MadinaNeural",
}

VOICES = (
    "it-IT-ElsaNeural",
    "it-IT-IsabellaNeural",
    "it-IT-DiegoNeural",
    "en-US-AriaNeural",
    "en-US-JennyNeural",
    "en-GB-SoniaNeural",
    "es-ES-ElviraNeural",
    "fr-FR-DeniseNeural",
    "de-DE-KatjaNeural",
    "pt-BR-FranciscaNeural",
    "ru-RU-SvetlanaNeural",
    "tr-TR-EmelNeural",
    "uz-UZ-MadinaNeural",
)


def available() -> bool:
    return find_spec("edge_tts") is not None and find_spec("av") is not None


def choices_for(field_key: str) -> tuple:
    return VOICES if field_key == "voice" else ()


def _rate(speed: float) -> str:
    """Edge wants a signed percentage: 1.0 -> '+0%', 1.15 -> '+15%', 0.9 -> '-10%'."""
    pct = int(round((float(speed) - 1.0) * 100))
    pct = max(-50, min(100, pct))
    return f"{pct:+d}%"


def decode_mp3(data: bytes) -> bytes:
    """MP3 bytes -> 24 kHz mono signed 16-bit PCM."""
    import av

    out = bytearray()
    with av.open(io.BytesIO(data)) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="s16", layout="mono", rate=audio.SPEAKER_RATE)
        for frame in container.decode(stream):
            for f in resampler.resample(frame):
                out += bytes(f.planes[0])[: f.samples * 2]
        for f in resampler.resample(None) or []:
            out += bytes(f.planes[0])[: f.samples * 2]
    return bytes(out)


class EdgeTTS:
    def __init__(self, cfg: dict):
        self.voice = (cfg.get("voice") or DEFAULT_VOICE).strip()
        self.follow = str(cfg.get("follow_language", "1")).lower() not in ("0", "false", "no", "")
        try:
            self.speed = float(cfg.get("speed") or 1.0)
        except (TypeError, ValueError):
            self.speed = 1.0
        self.caps = dict(DEFAULT_CAPS)
        self.caps["audio_out"] = True
        self.last_voice = ""

    def _pick(self, language: str) -> str:
        if self.follow and language:
            return LANGUAGE_VOICES.get(language.lower().split("-")[0], self.voice)
        return self.voice

    async def _fetch_mp3(self, text: str, voice: str) -> bytes:
        """The network call, isolated so tests can replace it."""
        import edge_tts

        comm = edge_tts.Communicate(text, voice, rate=_rate(self.speed))
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk.get("type") == "audio":
                buf += chunk["data"]
        return bytes(buf)

    async def speak(self, text: str, voice: str = "", language: str = "") -> AsyncIterator[bytes]:
        import asyncio

        chosen = voice or self._pick(language)
        self.last_voice = chosen
        mp3 = await self._fetch_mp3(text, chosen)
        if not mp3:
            raise RuntimeError("Edge TTS returned no audio (no internet connection?)")
        pcm = await asyncio.to_thread(decode_mp3, mp3)
        for piece in audio.chunk(pcm):
            yield piece


def _make(cfg: dict) -> EdgeTTS:
    return EdgeTTS(cfg)


PROVIDER = {
    "id": "edge_tts",
    "kind": "tts",
    "label": "Edge TTS",
    "hint": "Very natural Italian and multilingual voices - free, needs internet",
    "requires": ("edge_tts", "av"),
    "install": "edge-tts",
    "catalog": (
        {
            "id": "edge_tts",
            "label": "Edge TTS (online)",
            "note": "free - very natural - needs internet",
            "local": False,
            "values": {},
        },
    ),
    "needs": (
        Field(
            "voice",
            "Voice",
            kind="choice",
            choices=VOICES,
            default=DEFAULT_VOICE,
            hint="Elsa and Isabella are the natural Italian women's voices; Diego is a man's",
        ),
        Field(
            "follow_language",
            "Follow the language you speak",
            kind="bool",
            default="1",
            required=False,
            hint="Uses the matching voice for whatever language was heard",
        ),
        Field(
            "speed",
            "Speed",
            kind="number",
            default=1.0,
            required=False,
            advanced=True,
            hint="1.0 is normal; 1.1 is a little brisker",
        ),
    ),
    "caps": {"audio_out": True},
    "factory": _make,
}
