"""Avatar picker: choose the picture shown in the centre of MIA, or add your own."""

from collections.abc import Callable

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
                             QVBoxLayout, QWidget)

from core import avatars
from gui.themes.tokens import C, Space
from gui.themes.typography import TypeScale, ui_font

_THUMB = 88


def _round_icon(path: str) -> QIcon:
    src = QPixmap(path)
    out = QPixmap(_THUMB, _THUMB)
    out.fill(Qt.GlobalColor.transparent)
    if src.isNull():
        return QIcon(out)
    side = min(src.width(), src.height())
    sq = src.copy((src.width() - side) // 2, 0, side, side).scaled(
        _THUMB, _THUMB, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addEllipse(2, 2, _THUMB - 4, _THUMB - 4)
    p.setClipPath(clip)
    p.drawPixmap(0, 0, sq)
    p.end()
    return QIcon(out)


class AvatarPickerPanel(QWidget):
    """A grid of avatars. Clicking one applies it at once; "Add image…" imports a picture."""

    def __init__(self, current: str, on_select: Callable[[str], None], parent=None):
        super().__init__(parent)
        self._on_select = on_select
        self._current = current
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(Space.MD if hasattr(Space, "MD") else 8)

        self.list = QListWidget()
        self.list.setObjectName("avatar_list")
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(_THUMB, _THUMB))
        self.list.setGridSize(QSize(_THUMB + 28, _THUMB + 34))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.list.setMinimumHeight(_THUMB + 56)
        self.list.setWordWrap(True)
        self.list.setStyleSheet(
            f"QListWidget{{background:transparent;border:none;color:{C.TEXT};}}"
            f"QListWidget::item{{border:1px solid transparent;border-radius:8px;padding:4px;}}"
            f"QListWidget::item:selected{{border:1px solid {C.PRI};background:{C.PRI_GHO};color:{C.TEXT};}}")
        self.list.itemClicked.connect(self._clicked)
        lay.addWidget(self.list)

        row = QHBoxLayout()
        self.add_button = QPushButton("Add image…")
        self.add_button.setObjectName("avatar_add")
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.clicked.connect(self._add)
        self.remove_button = QPushButton("Remove selected image")
        self.remove_button.setObjectName("avatar_remove")
        self.remove_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_button.clicked.connect(self._remove)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        row.addStretch(1)
        lay.addLayout(row)

        self.feedback = QLabel("")
        self.feedback.setWordWrap(True)
        self.feedback.setFont(ui_font(TypeScale.SECONDARY))
        self.feedback.setStyleSheet(f"color:{C.TEXT_MED};")
        lay.addWidget(self.feedback)
        self.reload()

    # -- data
    def reload(self) -> None:
        self.list.clear()
        for a in avatars.list_avatars():
            it = QListWidgetItem(_round_icon(a["path"]), a["label"])
            it.setData(Qt.ItemDataRole.UserRole, a["id"])
            it.setData(Qt.ItemDataRole.UserRole + 1, bool(a["builtin"]))
            it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.list.addItem(it)
            if a["id"] == self._current:
                self.list.setCurrentItem(it)
        self._sync_buttons()

    def _selected_id(self) -> str:
        it = self.list.currentItem()
        return str(it.data(Qt.ItemDataRole.UserRole)) if it else ""

    def _sync_buttons(self) -> None:
        it = self.list.currentItem()
        self.remove_button.setEnabled(bool(it) and not it.data(Qt.ItemDataRole.UserRole + 1))

    def _say(self, text: str, ok: bool = True) -> None:
        self.feedback.setText(text)
        self.feedback.setStyleSheet(f"color:{C.GREEN if ok else C.RED};")

    # -- actions
    def _clicked(self, item: QListWidgetItem) -> None:
        aid = str(item.data(Qt.ItemDataRole.UserRole))
        self._current = aid
        self._sync_buttons()
        try:
            self._on_select(aid)
            self._say("Avatar applied.")
        except Exception as exc:  # noqa: BLE001
            self._say(f"Could not apply the avatar: {exc}", ok=False)

    def add_image(self, path: str, label: str = "") -> bool:
        aid, note = avatars.add_custom(path, label)
        if not aid:
            self._say(note, ok=False)
            return False
        self._current = aid
        self.reload()
        try:
            self._on_select(aid)
        except Exception:
            pass
        self._say(f"Image added and applied: {note}.")
        return True

    def _add(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose an image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            self.add_image(path)

    def _remove(self) -> None:
        aid = self._selected_id()
        if aid and avatars.remove_custom(aid):
            if self._current == aid:
                self._current = avatars.DEFAULT_ID
                try:
                    self._on_select(self._current)
                except Exception:
                    pass
            self.reload()
            self._say("Image removed.")
