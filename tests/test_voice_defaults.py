import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from memory import config_manager as cm


class VoiceDefaultsTests(unittest.TestCase):
    def _run(self, stored: dict):
        """get_voice() against an in-memory config. Returns (voice, config after)."""
        cfg = dict(stored)
        with mock.patch.object(cm, "load_api_keys", lambda: dict(cfg)), \
                mock.patch.object(cm, "_patch_config", lambda **f: cfg.update(f)):
            return cm.get_voice(), cfg

    def test_mia_speaks_with_a_female_voice_by_default(self):
        self.assertEqual(cm.DEFAULT_VOICE, "Kore")
        self.assertEqual(cm.VOICE_GENDER[cm.DEFAULT_VOICE], "F")
        voice, _ = self._run({})
        self.assertEqual(voice, "Kore")

    def test_female_voices_are_listed_first_and_every_voice_has_a_gender(self):
        self.assertEqual([cm.VOICE_GENDER[v] for v in cm.AVAILABLE_VOICES[:2]], ["F", "F"])
        self.assertEqual(set(cm.AVAILABLE_VOICES), set(cm.VOICE_GENDER))

    def test_old_jarvis_default_moves_to_kore_once(self):
        voice, cfg = self._run({"voice_name": "Charon"})
        self.assertEqual(voice, "Kore")
        self.assertEqual(cfg["voice_name"], "Kore")
        self.assertTrue(cfg["voice_default_migrated"])

    def test_choice_made_after_the_migration_is_respected(self):
        voice, _ = self._run({"voice_name": "Charon", "voice_default_migrated": True})
        self.assertEqual(voice, "Charon")

    def test_another_voice_is_never_touched_by_the_migration(self):
        voice, cfg = self._run({"voice_name": "Puck"})
        self.assertEqual(voice, "Puck")
        self.assertEqual(cfg["voice_name"], "Puck")
        self.assertTrue(cfg["voice_default_migrated"])

    def test_unknown_voice_falls_back_to_the_default(self):
        self.assertEqual(self._run({"voice_name": "Nonexistent", "voice_default_migrated": True})[0], "Kore")

    def test_labels(self):
        self.assertEqual(cm.voice_label("Kore"), "Kore · femminile")
        self.assertEqual(cm.voice_label("Charon"), "Charon · maschile")
        self.assertEqual(cm.voice_label("Other"), "Other")


if __name__ == "__main__":
    unittest.main()
