import time
import unittest

from gui.app import mia_dashboard as md


class FormatTests(unittest.TestCase):
    def test_bytes(self):
        self.assertEqual(md.fmt_bytes(0), "0 B")
        self.assertEqual(md.fmt_bytes(1536), "1.5 KB")
        self.assertEqual(md.fmt_bytes(5 * 1024 ** 3), "5.0 GB")

    def test_rate(self):
        self.assertEqual(md.fmt_rate(-5), "0 B/s")
        self.assertEqual(md.fmt_rate(2048), "2 KB/s")
        self.assertEqual(md.fmt_rate(3 * 1024 ** 2), "3.0 MB/s")

    def test_uptime(self):
        self.assertEqual(md.fmt_uptime(27 * 60), "27m")
        self.assertEqual(md.fmt_uptime(14 * 3600 + 27 * 60), "14h 27m")
        self.assertEqual(md.fmt_uptime(3 * 86400 + 14 * 3600 + 27 * 60), "3g 14h 27m")

    def test_italian_date_ignores_system_locale(self):
        t = time.strptime("2026-12-03", "%Y-%m-%d")
        self.assertEqual(md.fmt_date_it(t), "giovedì 3 dicembre 2026")


class LearningTests(unittest.TestCase):
    def test_starts_at_level_one(self):
        level, points, prog = md.learning_level(0, 0, 0)
        self.assertEqual((level, points), (1, 0))
        self.assertEqual(prog, 0.0)

    def test_skills_count_triple_and_index_half(self):
        self.assertEqual(md.learning_level(2, 1, 4)[1], 2 + 3 + 2)

    def test_levels_rise_slower_over_time(self):
        self.assertEqual(md.learning_level(5, 0, 0)[0], 2)
        self.assertEqual(md.learning_level(20, 0, 0)[0], 3)
        self.assertGreater(md.learning_level(1000, 0, 0)[0], 10)

    def test_progress_is_a_fraction_and_survives_bad_input(self):
        for args in ((7, 0, 0), (-5, -1, -9), (10 ** 6, 10 ** 3, 10 ** 6)):
            level, _pts, prog = md.learning_level(*args)
            self.assertGreaterEqual(level, 1)
            self.assertTrue(0.0 <= prog <= 1.0)


class EngineLabelTests(unittest.TestCase):
    def test_live_is_gemini(self):
        self.assertEqual(md.engine_label({}), "Gemini Live")
        self.assertEqual(md.engine_label({"mode": "live"}), "Gemini Live")

    def test_pipeline_names_the_local_engine(self):
        block = {"mode": "pipeline", "pipeline": {"llm": "openai_compat"},
                 "creds_offline": {"openai_compat": {"catalog": "lmstudio"}}}
        self.assertEqual(md.engine_label(block), "LM Studio")

    def test_pipeline_unknown_falls_back_to_the_provider_name(self):
        block = {"mode": "pipeline", "pipeline": {"llm": "mistral"}}
        self.assertEqual(md.engine_label(block), "mistral")
        self.assertEqual(md.engine_label({"mode": "pipeline"}), "Pipeline")


class WeatherGlyphTests(unittest.TestCase):
    def test_codes(self):
        cases = {0: "sun", 2: "partly", 3: "cloud", 45: "fog", 61: "rain", 73: "snow", 95: "storm"}
        for code, glyph in cases.items():
            self.assertEqual(md.weather_glyph(code), glyph)
        self.assertEqual(md.weather_glyph(0, is_day=False), "moon")


if __name__ == "__main__":
    unittest.main()
