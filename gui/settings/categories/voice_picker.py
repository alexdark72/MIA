"""Voice picker: choose MIA's voice (Gemini Live, Edge, Jarvia / system voices)."""

from collections.abc import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QSlider, QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core import voice_fx, voices
from gui.themes.tokens import C
from gui.themes.typography import TypeScale, ui_font


class VoicePickerPanel(QWidget):
    def __init__(self, on_select: Callable[[str], tuple[bool, str]] | None = None, parent=None,
                 include_system: bool = True):
        super().__init__(parent)
        self._on_select = on_select or voices.apply
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.setObjectName("mia_voice")
        self.combo.setAccessibleName("Voce di MIA")
        self.refresh_button = QPushButton("Aggiorna voci")
        self.refresh_button.setObjectName("mia_voice_refresh")
        self.refresh_button.clicked.connect(self.reload)
        row.addWidget(self.combo, 1)
        row.addWidget(self.refresh_button)
        lay.addLayout(row)
        rv = QHBoxLayout()
        self.reverb_label = QLabel("Riverbero")
        self.reverb = QSlider(Qt.Orientation.Horizontal)
        self.reverb.setObjectName("mia_voice_reverb")
        self.reverb.setRange(0, 100)
        self.reverb.setValue(voice_fx.get_percent())
        self.reverb_value = QLabel(f"{self.reverb.value()}%")
        self.reverb.valueChanged.connect(self._reverb_changed)
        rv.addWidget(self.reverb_label)
        rv.addWidget(self.reverb, 1)
        rv.addWidget(self.reverb_value)
        lay.addLayout(rv)
        self.feedback = QLabel("")
        self.feedback.setWordWrap(True)
        self.feedback.setFont(ui_font(TypeScale.SECONDARY))
        self.feedback.setStyleSheet(f"color:{C.TEXT_MED};")
        lay.addWidget(self.feedback)
        self._include_system = include_system
        self.reload()
        self.combo.activated.connect(self._chosen)

    def reload(self) -> None:
        cur = voices.current()
        self.combo.blockSignals(True)
        self.combo.clear()
        for v in voices.catalog(self._include_system):
            self.combo.addItem(v["label"], v["id"])
        self.combo.setCurrentIndex(max(0, self.combo.findData(cur)))
        self.combo.blockSignals(False)

    def _reverb_changed(self, value: int) -> None:
        self.reverb_value.setText(f"{value}%")
        voice_fx.set_percent(value)

    def _chosen(self, _index: int) -> None:
        ok, note = self._on_select(str(self.combo.currentData() or ""))
        self.reverb.blockSignals(True)
        self.reverb.setValue(voice_fx.get_percent())
        self.reverb_value.setText(f"{self.reverb.value()}%")
        self.reverb.blockSignals(False)
        self.feedback.setText(note)
        self.feedback.setStyleSheet(f"color:{C.GREEN if ok else C.RED};")
