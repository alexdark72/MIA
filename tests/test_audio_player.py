import os
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from actions import audio_player as ap
from core import audio_library as lib


def make_wav(path: Path, seconds: float = 0.2):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(struct.pack("<h", 0) * int(8000 * seconds))


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "Queen").mkdir()
        make_wav(self.root / "Queen" / "Bohemian_Rhapsody.wav")
        make_wav(self.root / "Queen" / "Another One Bites the Dust.wav")
        (self.root / "note.txt").write_text("x")

    def tearDown(self):
        self.td.cleanup()

    def test_scan_and_find(self):
        self.assertEqual(len(lib.scan_folder(self.root)), 2)
        hits = lib.find_tracks("bohemian rhapsody", [self.root])
        self.assertEqual([Path(h).name for h in hits], ["Bohemian_Rhapsody.wav"])
        self.assertEqual(len(lib.find_tracks("queen", [self.root])), 2)  # folder name counts
        self.assertEqual(lib.find_tracks("", [self.root]), [])

    def test_playlist_navigation(self):
        pl = lib.Playlist(["a.mp3", "b.mp3", "c.mp3"])
        self.assertEqual(pl.next(), "b.mp3")
        self.assertEqual(pl.next(), "c.mp3")
        self.assertEqual(pl.next(), "")  # end, repeat off
        pl.repeat = "all"
        self.assertEqual(pl.next(), "a.mp3")
        pl.repeat = "one"
        self.assertEqual(pl.next(auto=True), "a.mp3")
        pl.repeat = "off"
        self.assertEqual(pl.previous(), "a.mp3")

    def test_shuffle_keeps_current_first_and_visits_all(self):
        pl = lib.Playlist([f"{i}.mp3" for i in range(6)])
        pl.index = 3
        pl.set_shuffle(True)
        seen = {pl.current}
        while pl.next():
            seen.add(pl.current)
        self.assertEqual(len(seen), 6)


class ToolTest(unittest.TestCase):
    def test_play_search_and_commands(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "Song.wav"
            make_wav(f)
            ui = mock.Mock()
            out = ap.audio_player({"action": "play", "source": str(f)}, player=ui)
            self.assertIn("Song", out)
            ui.audio_player_command.assert_called_with("load", {"files": [str(f)], "append": False, "shuffle": False})
            self.assertIn("no audio files", ap.audio_player({"action": "play", "source": "zzzqqq-nonexistent"}, player=mock.Mock()))
            ui2 = mock.Mock()
            self.assertEqual(ap.audio_player({"action": "volume", "volume": 140}, player=ui2), "Music volume set to 100%.")
            ui2.audio_player_command.assert_called_with("volume", {"percent": 140})
            self.assertEqual(ap.audio_player({"action": "next"}, player=ui2), "Next track.")

    def test_no_ui(self):
        self.assertIn("not available", ap.audio_player({"action": "pause"}, player=None))


class WindowTest(unittest.TestCase):
    def test_window_loads_and_controls(self):
        from PyQt6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        from gui.app.audio_player import STATE, AudioPlayerWindow
        with tempfile.TemporaryDirectory() as td:
            a, b = Path(td) / "a.wav", Path(td) / "b.wav"
            make_wav(a)
            make_wav(b)
            with mock.patch("memory.config_manager._patch_config"):
                w = AudioPlayerWindow()
                self.assertEqual(w.load([str(a), str(b), "x.txt"], play=False), 2)
                self.assertEqual(w.list.count(), 2)
                w.set_volume(35)
                self.assertEqual(w.volume.value(), 35)
                w.set_shuffle(True)
                self.assertTrue(w.playlist.shuffle)
                w._cycle_repeat()
                self.assertEqual(w.playlist.repeat, "all")
            self.assertEqual(STATE["count"], 2)
            w.close()


if __name__ == "__main__":
    unittest.main()


class MiniPlayerTest(unittest.TestCase):
    def test_panel_sits_between_voice_and_face_and_drives_player(self):
        from PyQt6.QtWidgets import QApplication, QWidget
        self.app = QApplication.instance() or QApplication([])
        from gui.app.mia_dashboard import MiaDashboard
        dash = MiaDashboard(QWidget())
        lay = dash.bottom.layout()
        order = [lay.itemAt(i).widget() for i in range(lay.count())]
        self.assertEqual(order, [dash.voice, dash.player, dash.face])
        win = mock.Mock()
        win.playlist.items = ["a.mp3"]
        dash.player.provider = lambda: win
        dash.player._do("play")
        win.toggle.assert_called_once()
        dash.player._do("next")
        win.next.assert_called_once()
        win.playlist.items = []
        dash.player._do("play")
        win.show.assert_called()  # nothing loaded: open the full player to choose
