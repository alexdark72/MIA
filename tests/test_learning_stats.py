import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gui.app.mia_dashboard import learning_level
from memory import learning_stats as ls


class LearningStatsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        ls._path_override = Path(self.tmp.name) / "learning.json"
        ls._state = None
        ls._dirty = False
        ls._last_save = 0.0

    def tearDown(self):
        ls._path_override = None
        ls._state = None
        self.tmp.cleanup()

    def test_user_turns_are_counted(self):
        for line in ("You: ciao", "You: accendi la luce", "You:   ", "MIA: eccomi", "SYS: ok"):
            ls.observe_line(line)
        self.assertEqual(ls.snapshot()["dialogs"], 2)

    def test_successful_tools_count_and_abilities_are_distinct(self):
        for line in ("[TOOL COMPLETE] open_app · 0.41s", "[TOOL COMPLETE] open_app · 0.30s",
                     "[TOOL COMPLETE] web_search · connected app"):
            ls.observe_line(line)
        for line in ("[TOOL FAILED] open_app · boom", "[TOOL BLOCKED] x · plan mode", "[TOOL START] y"):
            ls.observe_line(line)
        snap = ls.snapshot()
        self.assertEqual(snap["tools"], 3)
        self.assertEqual(snap["abilities"], 2)

    def test_counts_survive_a_restart(self):
        ls.observe_line("You: ciao")
        ls.bump("memories", 3)
        ls.flush()
        ls._state = None  # as after a restart
        snap = ls.snapshot()
        self.assertEqual((snap["dialogs"], snap["memories"]), (1, 3))

    def test_corrupt_file_starts_clean_instead_of_failing(self):
        ls._path_override.write_text("{not json", encoding="utf-8")
        ls._state = None
        self.assertEqual(ls.snapshot()["dialogs"], 0)
        ls.observe_line("You: ciao")
        self.assertEqual(ls.snapshot()["dialogs"], 1)

    def test_writes_are_throttled_but_flush_forces_one(self):
        ls.observe_line("You: a")           # first write goes out
        ls._path_override.unlink()
        ls.observe_line("You: b")           # within the window: kept in memory only
        self.assertFalse(ls._path_override.exists())
        ls.flush()
        self.assertTrue(ls._path_override.exists())

    def test_never_raises_on_odd_input(self):
        for bad in (None, 5, "", "You:", "[TOOL COMPLETE]", "[TOOL COMPLETE]   "):
            ls.observe_line(bad)
        ls.bump("nonsense", 5)
        ls.bump("dialogs", -2)
        ls.note_ability(None)
        self.assertEqual(ls.snapshot()["dialogs"], 0)


class LevelRisesWithUseTests(unittest.TestCase):
    def test_conversations_alone_raise_the_level(self):
        """The reported bug: talking to MIA must move the level even when no fact is saved."""
        before = learning_level(0, 0, 0)
        after = learning_level(0, 0, 0, dialogs=30, tools=10, abilities=4)
        self.assertEqual(before[0], 1)
        self.assertGreater(after[0], before[0])
        self.assertGreater(after[1], before[1])

    def test_each_kind_of_use_adds_points(self):
        base = learning_level(0, 0, 0)[1]
        self.assertGreater(learning_level(0, 0, 0, dialogs=1)[1], base)
        self.assertGreater(learning_level(0, 0, 0, tools=2)[1], base)
        self.assertGreater(learning_level(0, 0, 0, abilities=1)[1], base)

    def test_old_calls_give_the_same_result(self):
        self.assertEqual(learning_level(2, 1, 4)[1], 7)

    def test_progress_moves_between_levels(self):
        seen = [learning_level(0, 0, 0, dialogs=n)[2] for n in range(0, 5)]
        self.assertEqual(seen, sorted(seen))  # inside a level the ring only fills


class MemoryHookTests(unittest.TestCase):
    def test_saved_facts_are_counted(self):
        from memory import memory_manager as mm

        with mock.patch("memory.semantic.upsert_async"), mock.patch("memory.learning_stats.bump") as bump:
            mm._index_semantic({"notes": {"a": {"value": "1"}, "b": {"value": "2"}, "c": {"value": ""}}})
        bump.assert_called_with("memories", 2)


if __name__ == "__main__":
    unittest.main()
