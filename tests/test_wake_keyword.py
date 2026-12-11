import json
import time
import unittest

import numpy as np

from core import wake_keyword as wk


class IsWakeUtteranceTests(unittest.TestCase):
    def test_accepts_short_calls(self):
        for text in ("mia", "ehi mia", "ciao mia", "ok mia", "[unk] mia", "ciao [unk] mia", "Mia"):
            self.assertTrue(wk.is_wake_utterance(text), text)

    def test_rejects_ordinary_speech(self):
        for text in ("", "[unk]", "la mia macchina", "mia [unk]", "dammi la mia penna ora",
                     "[unk] [unk] [unk] mia", "ciao"):
            self.assertFalse(wk.is_wake_utterance(text), text)

    def test_custom_word(self):
        self.assertTrue(wk.is_wake_utterance("ehi luna", "luna"))
        self.assertFalse(wk.is_wake_utterance("ehi mia", "luna"))

    def test_grammar_contains_word_and_unk(self):
        g = json.loads(wk.grammar("mia"))
        self.assertIn("mia", g)
        self.assertIn("ehi mia", g)
        self.assertIn("[unk]", g)


class FakeRecognizer:
    """Returns the scripted texts, one per AcceptWaveform call."""

    def __init__(self, texts):
        self.texts = list(texts)
        self._last = ""

    def AcceptWaveform(self, data):
        self._last = self.texts.pop(0) if self.texts else ""
        return True

    def Result(self):
        return json.dumps({"text": self._last})


class DetectorTests(unittest.TestCase):
    def _run(self, texts):
        hits = []
        det = wk.KeywordWakeDetector(
            on_detect=lambda: hits.append(1),
            logger=lambda m: None,
            recognizer_factory=lambda: FakeRecognizer(texts),
        )
        self.assertTrue(det.start())
        for _ in texts:
            det.feed(np.zeros(160, dtype=np.int16))
            time.sleep(0.05)
        time.sleep(0.3)
        det.stop()
        return hits

    def test_detects_mia(self):
        self.assertEqual(len(self._run(["ehi mia"])), 1)

    def test_ignores_sentence_with_mia(self):
        self.assertEqual(self._run(["la mia macchina"]), [])

    def test_cooldown_suppresses_repeat(self):
        self.assertEqual(len(self._run(["mia", "mia"])), 1)

    def test_start_fails_cleanly_without_model(self):
        def boom():
            raise RuntimeError("no model")

        det = wk.KeywordWakeDetector(lambda: None, logger=lambda m: None, recognizer_factory=boom)
        self.assertFalse(det.start())
        self.assertFalse(det.ready)


if __name__ == "__main__":
    unittest.main()
