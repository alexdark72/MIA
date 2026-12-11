"""MIA audio player: a small window that plays music files and folders.

Qt only lives here; the playlist and file search are in core/audio_library.
Everything is called on the GUI thread (the voice tool goes through
JarvisUI.audio_player_command).
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
                             QSlider, QVBoxLayout, QWidget)

from core import audio_library as lib
from gui.themes.tokens import C

# Read from other threads (the voice tool) to answer "what is playing?".
STATE = {"title": "", "playing": False, "count": 0, "pos": 0, "dur": 0}

_STYLE = (
    f"QWidget{{background:{C.BG};color:{C.TEXT};}}"
    f"QPushButton{{background:transparent;border:1px solid {C.TEXT_DIM};border-radius:6px;padding:6px 10px;color:{C.TEXT};}}"
    f"QPushButton:hover{{border-color:{C.PRI};}}QPushButton:checked{{border-color:{C.PRI};color:{C.PRI};}}"
    f"QListWidget{{border:1px solid {C.TEXT_DIM};}}QListWidget::item:selected{{background:{C.TEXT_DIM};color:{C.TEXT};}}"
)


def _fmt(ms: int) -> str:
    s = max(0, int(ms / 1000))
    return f"{s // 60}:{s % 60:02d}"


class AudioPlayerWindow(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MIA · Player audio")
        self.setMinimumSize(420, 460)
        self.setStyleSheet(_STYLE)
        self.setAcceptDrops(True)
        self.playlist = lib.Playlist()

        self.media = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.media.setAudioOutput(self.audio)
        self.audio.setVolume(self._saved_volume() / 100.0)
        self.media.positionChanged.connect(self._on_position)
        self.media.durationChanged.connect(self._on_duration)
        self.media.playbackStateChanged.connect(self._on_state)
        self.media.mediaStatusChanged.connect(self._on_status)
        self.media.errorOccurred.connect(self._on_error)

        lay = QVBoxLayout(self)
        self.title = QLabel("Nessun brano")
        self.title.setObjectName("audio_title")
        self.title.setWordWrap(True)
        self.title.setStyleSheet(f"font-size:15px;font-weight:600;color:{C.PRI};")
        lay.addWidget(self.title)

        row = QHBoxLayout()
        self.pos_label = QLabel("0:00")
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setObjectName("audio_seek")
        self.seek.sliderMoved.connect(self.media.setPosition)
        self.len_label = QLabel("0:00")
        row.addWidget(self.pos_label)
        row.addWidget(self.seek, 1)
        row.addWidget(self.len_label)
        lay.addLayout(row)

        ctrl = QHBoxLayout()
        self.btn_prev = self._btn("⏮", self.previous, "audio_prev")
        self.btn_play = self._btn("▶", self.toggle, "audio_play")
        self.btn_stop = self._btn("⏹", self.stop, "audio_stop")
        self.btn_next = self._btn("⏭", self.next, "audio_next")
        self.btn_shuffle = self._btn("🔀", self._toggle_shuffle, "audio_shuffle")
        self.btn_shuffle.setCheckable(True)
        self.btn_repeat = self._btn("🔁", self._cycle_repeat, "audio_repeat")
        self.btn_repeat.setCheckable(True)
        for b in (self.btn_prev, self.btn_play, self.btn_stop, self.btn_next, self.btn_shuffle, self.btn_repeat):
            ctrl.addWidget(b)
        lay.addLayout(ctrl)

        vol = QHBoxLayout()
        vol.addWidget(QLabel("Volume"))
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setObjectName("audio_volume")
        self.volume.setRange(0, 100)
        self.volume.setValue(self._saved_volume())
        self.volume.valueChanged.connect(self.set_volume)
        vol.addWidget(self.volume, 1)
        lay.addLayout(vol)

        self.list = QListWidget()
        self.list.setObjectName("audio_list")
        self.list.itemDoubleClicked.connect(lambda it: self.play_index(self.list.row(it)))
        lay.addWidget(self.list, 1)

        files = QHBoxLayout()
        self.btn_open_files = self._btn("Apri file…", self._choose_files, "audio_open_files")
        self.btn_open_folder = self._btn("Apri cartella…", self._choose_folder, "audio_open_folder")
        files.addWidget(self.btn_open_files)
        files.addWidget(self.btn_open_folder)
        lay.addLayout(files)

        self.note = QLabel("")
        self.note.setStyleSheet(f"color:{C.TEXT_MED};")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)

    # -- helpers
    def _btn(self, text, slot, name):
        b = QPushButton(text)
        b.setObjectName(name)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(slot)
        return b

    @staticmethod
    def _saved_volume() -> int:
        try:
            from memory.config_manager import load_api_keys
            return max(0, min(100, int(load_api_keys().get("audio_player_volume", 60))))
        except Exception:
            return 60

    def _refresh_list(self) -> None:
        self.list.clear()
        for i, p in enumerate(self.playlist.items):
            self.list.addItem(QListWidgetItem(lib.title_of(p)))
        if self.playlist.index >= 0:
            self.list.setCurrentRow(self.playlist.index)
        STATE["count"] = len(self.playlist.items)

    def _publish(self) -> None:
        cur = self.playlist.current
        STATE["title"] = lib.title_of(cur) if cur else ""
        STATE["playing"] = self.media.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    # -- public commands (GUI thread)
    def load(self, paths: list[str], play: bool = True, append: bool = False) -> int:
        paths = [p for p in paths if lib.is_audio(p) and Path(p).is_file()]
        if not paths:
            self.note.setText("Nessun file audio trovato.")
            return 0
        if append:
            self.playlist.add(paths)
        else:
            self.playlist.set_items(paths)
        self._refresh_list()
        if play and not append:
            self.play_index(0)
        self.show()
        self.raise_()
        return len(paths)

    def play_index(self, i: int) -> None:
        path = self.playlist.select(i)
        if not path:
            return
        self.note.setText("")
        self.title.setText(lib.title_of(path))
        self.list.setCurrentRow(self.playlist.index)
        self.media.setSource(QUrl.fromLocalFile(path))
        self.media.play()
        self._publish()

    def toggle(self) -> None:
        if self.media.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.media.pause()
        elif self.playlist.current:
            if self.media.source().isEmpty():
                self.play_index(self.playlist.index)
            else:
                self.media.play()

    def pause(self) -> None:
        self.media.pause()

    def resume(self) -> None:
        if self.playlist.current and self.media.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            self.toggle()

    def stop(self) -> None:
        self.media.stop()
        self._publish()

    def next(self, auto: bool = False) -> None:
        path = self.playlist.next(auto=auto)
        if path:
            self.play_index(self.playlist.index)
        elif auto:
            self.stop()

    def previous(self) -> None:
        # Past the first seconds, "previous" restarts the track like any player.
        if self.media.position() > 3000:
            self.media.setPosition(0)
            return
        if self.playlist.previous():
            self.play_index(self.playlist.index)

    def set_volume(self, percent: int) -> None:
        percent = max(0, min(100, int(percent)))
        self.audio.setVolume(percent / 100.0)
        if self.volume.value() != percent:
            self.volume.blockSignals(True)
            self.volume.setValue(percent)
            self.volume.blockSignals(False)
        try:
            from memory.config_manager import _patch_config
            _patch_config(audio_player_volume=percent)
        except Exception:
            pass

    def _toggle_shuffle(self) -> None:
        self.playlist.set_shuffle(self.btn_shuffle.isChecked())

    def set_shuffle(self, on: bool) -> None:
        self.btn_shuffle.setChecked(on)
        self.playlist.set_shuffle(on)

    def _cycle_repeat(self) -> None:
        order = ["off", "all", "one"]
        self.playlist.repeat = order[(order.index(self.playlist.repeat) + 1) % 3]
        self.btn_repeat.setChecked(self.playlist.repeat != "off")
        self.btn_repeat.setText({"off": "🔁", "all": "🔁", "one": "🔂"}[self.playlist.repeat])

    # -- Qt callbacks
    def _on_position(self, ms: int) -> None:
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
        self.pos_label.setText(_fmt(ms))
        STATE["pos"] = ms

    def _on_duration(self, ms: int) -> None:
        self.seek.setRange(0, ms)
        self.len_label.setText(_fmt(ms))
        STATE["dur"] = ms

    def _on_state(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.btn_play.setText("⏸" if playing else "▶")
        self._publish()

    def _on_status(self, status) -> None:
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.next(auto=True)

    def _on_error(self, _error, text: str = "") -> None:
        self.note.setText(f"Non riesco a riprodurre questo file: {text}" if text else "Errore di riproduzione.")

    # -- choosing files
    def _choose_files(self) -> None:
        start = str(Path.home() / "Music")
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Scegli i brani", start, "Audio (" + " ".join("*" + e for e in lib.AUDIO_EXTS) + ")")
        if paths:
            self.load(paths)

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Scegli una cartella", str(Path.home() / "Music"))
        if folder:
            self.load(lib.scan_folder(folder))

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        paths: list[str] = []
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            paths += lib.scan_folder(p) if Path(p).is_dir() else [p]
        self.load(paths)

    def closeEvent(self, e):  # noqa: N802
        self.media.stop()
        self._publish()
        super().closeEvent(e)
