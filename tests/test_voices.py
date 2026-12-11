import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class VoicesTest(unittest.TestCase):
    def test_jarvia_resolves_to_female(self):
        from providers.tts_system import resolve_voice
        self.assertEqual(resolve_voice("Jarvia", ["Microsoft David Desktop", "Microsoft Zira Desktop"]),
                         "Microsoft Zira Desktop")
        self.assertEqual(resolve_voice("Jarvia", []), "")
        self.assertEqual(resolve_voice("Altro", ["x"]), "Altro")

    def test_catalog_and_apply(self):
        from core import voices
        from memory import config_manager as cm
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(cm, "API_FILE", os.path.join(td, "k.json"), create=True):
                ids = [v["id"] for v in voices.catalog(include_system=False)]
                self.assertIn("gemini:Kore", ids)
                self.assertIn("edge:it-IT-ElsaNeural", ids)
                with mock.patch.object(cm, "_update_config", side_effect=lambda f: None) as upd, \
                     mock.patch.object(cm, "save_providers") as sp:
                    ok, _ = voices.apply("system:Jarvia")
                    self.assertTrue(ok)
                    self.assertEqual(sp.call_args.kwargs["creds"], {"system_tts": {"voice": "Jarvia"}})
                    self.assertFalse(voices.apply("boh:x")[0])

    def test_panel(self):
        from PyQt6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        from gui.settings.categories.voice_picker import VoicePickerPanel
        got = []
        p = VoicePickerPanel(lambda i: (got.append(i) or (True, "ok")), include_system=False)
        p.combo.setCurrentIndex(1)
        p._chosen(1)
        self.assertEqual(got, [p.combo.itemData(1)])


if __name__ == "__main__":
    unittest.main()


class ReverbTest(unittest.TestCase):
    def test_reverb_keeps_length_and_adds_tail(self):
        import numpy as np
        from core.voice_fx import Reverb
        x = (np.sin(np.arange(4800) / 10) * 8000).astype(np.int16).tobytes()
        r = Reverb(0.5)
        self.assertEqual(len(r.process(x)), len(x))
        self.assertGreater(len(r.flush()), 0)
        off = Reverb(0.0)
        self.assertEqual(off.process(x), x)
        self.assertEqual(off.flush(), b"")

    def test_regina_profile(self):
        from core import voices
        from memory import config_manager as cm
        with mock.patch.object(cm, "save_providers") as sp, mock.patch.object(cm, "save_voice"), \
             mock.patch.object(cm, "_patch_config"), mock.patch("core.voice_fx.set_percent") as sr:
            ok, _ = voices.apply(voices.REGINA_ID)
            self.assertTrue(ok)
            sr.assert_called_with(35)
            self.assertEqual(sp.call_args.kwargs["pipelines"], {"offline": {"tts": "edge_tts"}})
        self.assertIn(voices.REGINA_ID, [v["id"] for v in voices.catalog(include_system=False)])
