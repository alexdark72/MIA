import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
import numpy as np
from PyQt6.QtGui import QGuiApplication, QImage, QPixmap

from gui.app import mia_face

_app = QGuiApplication.instance() or QGuiApplication([])
SRC = QPixmap("assets/images/mia.png")


def _base(size=300):
    crop, marks = mia_face.bust_crop(SRC)
    base = crop.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return base, marks


def _arr(pm: QPixmap):
    """Pixels as an array. Formats differ (the source is opaque RGB32, the result
    premultiplied ARGB32), so compare values, not QImage objects."""
    im = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    bits = im.constBits()
    bits.setsize(im.sizeInBytes())
    return np.frombuffer(bits, dtype=np.uint8).reshape(im.height(), im.width(), 4).astype(int)


def _changed_rows(a: QPixmap, b: QPixmap, tol: int = 6):
    d = np.abs(_arr(a) - _arr(b)).max(axis=2).max(axis=1)
    return np.where(d > tol)[0]


def _differs(a: QPixmap, b: QPixmap) -> bool:
    return len(_changed_rows(a, b)) > 0


class MiaFaceTests(unittest.TestCase):
    def test_portrait_asset_present(self):
        self.assertFalse(SRC.isNull())

    def test_crop_is_square_and_landmarks_are_inside_it(self):
        crop, marks = mia_face.bust_crop(SRC)
        self.assertEqual(crop.width(), crop.height())
        for x, y in (*marks["eyes"], marks["mouth"]):
            self.assertTrue(0.0 < x < 1.0 and 0.0 < y < 1.0)
        self.assertLess(marks["eyes"][0][1], marks["mouth"][1])  # eyes above mouth

    def test_nothing_moving_returns_the_same_picture(self):
        base, marks = _base()
        self.assertIs(mia_face.animate(base, marks, 0.0, 0.0), base)

    def test_mouth_changes_the_picture_and_keeps_the_size(self):
        base, marks = _base()
        out = mia_face.animate(base, marks, 1.0, 0.0)
        self.assertEqual(out.size(), base.size())
        self.assertTrue(_differs(out, base))

    def test_mouth_motion_is_confined_to_the_lower_face(self):
        base, marks = _base()
        rows = _changed_rows(base, mia_face.animate(base, marks, 1.0, 0.0))
        self.assertGreater(len(rows), 0)
        eyes_y = max(y for _x, y in marks["eyes"]) * base.height()
        self.assertGreater(rows.min(), eyes_y + 0.05 * base.height(),
                           "the eyes and forehead must not move when MIA speaks")

    def test_blink_changes_only_the_eye_area(self):
        base, marks = _base()
        rows = _changed_rows(base, mia_face.animate(base, marks, 0.0, 1.0))
        self.assertGreater(len(rows), 0)
        self.assertLess(rows.max(), marks["mouth"][1] * base.height(), "a blink must not touch the mouth")

    def test_out_of_range_values_are_clamped(self):
        base, marks = _base()
        mia_face.animate(base, marks, 5.0, -3.0)  # must not raise


if __name__ == "__main__":
    unittest.main()


def test_spec_portraits_crop_and_never_move_a_missing_mouth():
    import numpy as np
    from PyQt6.QtGui import QColor, QImage, QPixmap

    from gui.app import mia_face

    src = QPixmap(200, 300)
    src.fill(QColor(30, 90, 160))
    spec = {"crop": [0.5, 0.4, 1.0], "eyes": [[0.4, 0.35], [0.6, 0.35]], "mouth": None, "eye_r": [0.06, 0.03]}
    crop, marks = mia_face.bust_crop(src, spec)
    assert crop.width() == crop.height() == 200
    assert marks["mouth"] is None and len(marks["eyes"]) == 2
    out = mia_face.animate(crop, marks, 1.0, 0.0)  # mouth wide open, but there is no mouth to move
    assert out is crop
    blinked = mia_face.animate(crop, marks, 0.0, 1.0)
    assert blinked is not crop
    no_eyes = dict(marks, eyes=None)
    assert mia_face.animate(crop, no_eyes, 0.0, 1.0) is crop
