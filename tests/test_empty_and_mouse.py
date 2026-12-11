import tempfile
import unittest
from pathlib import Path
from unittest import mock

from actions import computer_control as cc
from actions import file_controller as fc


class FakeGui:
    def __init__(self):
        self.pos = (100, 100)
        self.moves = []

    def size(self):
        return (1920, 1080)

    def position(self):
        return self.pos

    def moveTo(self, x, y, duration=0):
        self.moves.append((x, y))


class MouseMoveTest(unittest.TestCase):
    def run_move(self, params):
        gui = FakeGui()
        with mock.patch.object(cc, "pyautogui", gui), mock.patch.object(cc, "_PYAUTOGUI", True):
            return cc._move_from_params(params), gui.moves

    def test_absolute_is_clamped(self):
        _, m = self.run_move({"x": 5000, "y": -4})
        self.assertEqual(m, [(1919, 0)])

    def test_center_and_relative(self):
        self.assertEqual(self.run_move({"position": "center"})[1], [(960, 540)])
        self.assertEqual(self.run_move({"direction": "right", "amount": 50})[1], [(150, 100)])
        self.assertEqual(self.run_move({"dx": -30, "dy": 10})[1], [(70, 110)])

    def test_no_target_is_explained_not_sent_to_corner(self):
        msg, moves = self.run_move({})
        self.assertEqual(moves, [])
        self.assertIn("1920x1080", msg)


class EmptyFolderTest(unittest.TestCase):
    def test_empty_folder_moves_items_to_trash(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as td:
            d = Path(td)
            (d / "a.txt").write_text("a")
            (d / "sub").mkdir()
            sent = []
            with mock.patch.object(fc, "_safe_trash", side_effect=lambda t: sent.append(t.name) or f"Moved to Trash: {t.name}"):
                out = fc.file_controller({"action": "empty_folder", "path": td})
            self.assertEqual(sorted(sent), ["a.txt", "sub"])
            self.assertIn("2 item", out)

    def test_never_empties_home(self):
        self.assertIn("home", fc.empty_folder(str(Path.home())))

    def test_empty_trash_dispatch(self):
        with mock.patch.object(fc, "empty_trash", return_value="ok") as e:
            self.assertEqual(fc.file_controller({"action": "empty_trash"}), "ok")
            e.assert_called_once()


if __name__ == "__main__":
    unittest.main()
