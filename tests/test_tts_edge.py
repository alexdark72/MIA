import asyncio
import io
import math
import unittest
from unittest import mock

import av
import numpy as np

from providers import audio, registry, tts_edge


def make_mp3(seconds=1.0, rate=24000) -> bytes:
    t = np.arange(int(seconds * rate)) / rate
    pcm = (0.3 * np.sin(2 * math.pi * 440 * t) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with av.open(buf, "w", format="mp3") as out:
        st = out.add_stream("mp3", rate=rate)
        st.layout = "mono"
        frame = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = rate
        for p in st.encode(frame):
            out.mux(p)
        for p in st.encode(None):
            out.mux(p)
    return buf.getvalue()


class EdgeTTSTests(unittest.TestCase):
    def test_decode_gives_24k_mono_pcm_of_right_length(self):
        pcm = tts_edge.decode_mp3(make_mp3(1.0))
        seconds = audio.duration_s(pcm, audio.SPEAKER_RATE)
        self.assertAlmostEqual(seconds, 1.0, delta=0.15)
        self.assertEqual(len(pcm) % 2, 0)

    def test_speak_yields_chunks_and_picks_language_voice(self):
        tts = tts_edge.EdgeTTS({"voice": "it-IT-DiegoNeural", "follow_language": "1"})
        mp3 = make_mp3(0.5)

        async def run():
            seen = {}

            async def fake_fetch(text, voice):
                seen["voice"] = voice
                return mp3

            tts._fetch_mp3 = fake_fetch
            chunks = [c async for c in tts.speak("Ciao", language="en")]
            return seen["voice"], chunks

        voice, chunks = asyncio.run(run())
        self.assertEqual(voice, "en-US-AriaNeural")
        self.assertTrue(chunks)
        self.assertTrue(all(isinstance(c, bytes) and c for c in chunks))

    def test_fixed_voice_when_not_following_language(self):
        tts = tts_edge.EdgeTTS({"voice": "it-IT-DiegoNeural", "follow_language": "0"})
        self.assertEqual(tts._pick("en"), "it-IT-DiegoNeural")

    def test_default_voice_is_italian(self):
        self.assertEqual(tts_edge.EdgeTTS({}).voice, "it-IT-ElsaNeural")
        self.assertEqual(tts_edge.EdgeTTS({})._pick(""), "it-IT-ElsaNeural")

    def test_empty_audio_raises_clear_error(self):
        tts = tts_edge.EdgeTTS({})

        async def run():
            async def empty(text, voice):
                return b""

            tts._fetch_mp3 = empty
            return [c async for c in tts.speak("x")]

        with self.assertRaises(RuntimeError):
            asyncio.run(run())

    def test_rate_string(self):
        self.assertEqual(tts_edge._rate(1.0), "+0%")
        self.assertEqual(tts_edge._rate(1.15), "+15%")
        self.assertEqual(tts_edge._rate(0.9), "-10%")
        self.assertEqual(tts_edge._rate(9), "+100%")

    def test_registered_and_valid(self):
        ids = [d["id"] for d in registry.discover("tts")]
        self.assertIn("edge_tts", ids)
        self.assertIn("piper", ids)


if __name__ == "__main__":
    unittest.main()
