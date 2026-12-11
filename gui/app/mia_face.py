"""
MIA's face: facial movement for the portrait in the central core.

The portrait (assets/images/mia.png) is a still picture. This module gives it
the movements a face has, without a 3D model and without extra assets:

  * MOUTH   the lower face is pulled down by a smooth warp while MIA speaks, and
            a dark opening appears between the lips. The amount follows the same
            viseme/level signal that drives the audio waveform, so it is in step
            with the voice.
  * BLINK   an eyelid of skin colour closes over each eye for ~0.2 s every few
            seconds.
  * SWAY    a very small drift and a parallax toward the mouse pointer.

HOW HONEST THIS IS
    It is a 2D warp of one picture, not a lip-synced 3D face. It reads as a
    living portrait, and it is deliberately subtle: large mouth movements on a
    flat image tear it apart.

Everything here is pure drawing (QPainter on QPixmap); the HUD owns the timing.
Landmarks are fractions of the crop, so a larger or sharper portrait dropped in
as mia.png works unchanged as long as pose and framing are the same.
"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap, QRadialGradient

# Landmarks of the shipped portrait INSIDE the bust crop, as fractions of the
# crop side (measured on a grid over the rendered crop). A different portrait in
# the same pose and framing only needs these six numbers changed.
EYES_CROP = ((0.401, 0.464), (0.607, 0.462))
MOUTH_CROP = (0.508, 0.655)
EYE_RX = 0.056  # eyelid half-width, fraction of the crop side
EYE_RY = 0.027  # eyelid half-height

# How the square bust is cut out of the portrait (fractions of source width/height).
CROP_SIDE = 0.92
CROP_TOP = 0.03


def bust_crop(src: QPixmap, spec: dict | None = None) -> tuple[QPixmap, dict]:
    """The square head-and-shoulders crop and the landmarks inside it
    (fractions of the crop side). `spec` (see core/avatars.py) describes another
    portrait; without it the shipped MIA portrait's measurements are used."""
    w, h = src.width(), src.height()
    if spec:
        short = min(w, h)
        side = max(16, int(short * float(spec["crop"][2])))
        x0 = int(min(max(0, spec["crop"][0] * w - side / 2), max(0, w - side)))
        y0 = int(min(max(0, spec["crop"][1] * h - side / 2), max(0, h - side)))
        crop = src.copy(x0, y0, side, side)

        def to_crop(pt):
            return ((pt[0] * w - x0) / side, (pt[1] * h - y0) / side)

        eyes = [to_crop(e) for e in spec["eyes"]] if spec.get("eyes") else None
        mouth = to_crop(spec["mouth"]) if spec.get("mouth") else None
        rx, ry = spec.get("eye_r") or (EYE_RX, EYE_RY)
        return crop, {"eyes": eyes, "mouth": mouth, "eye_r": (rx, ry)}
    side = int(min(w * CROP_SIDE, h))
    x0 = (w - side) // 2
    y0 = min(int(h * CROP_TOP), max(0, h - side))
    crop = src.copy(x0, y0, side, side)
    return crop, {"eyes": EYES_CROP, "mouth": MOUTH_CROP}


def _smooth(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def animate(base: QPixmap, marks: dict, mouth: float, blink: float) -> QPixmap:
    """`base` (square) with the mouth opened by `mouth` and the eyes closed by
    `blink`, both 0..1. Returns `base` itself when nothing moves."""
    mouth = max(0.0, min(1.0, mouth))
    blink = max(0.0, min(1.0, blink))
    if marks.get("mouth") is None:
        mouth = 0.0  # a portrait whose mouth is covered or unknown does not talk with it
    if not marks.get("eyes"):
        blink = 0.0
    if mouth < 0.012 and blink < 0.02:
        return base

    S = base.width()
    out = QPixmap(base.size())
    out.fill(Qt.GlobalColor.transparent)
    q = QPainter(out)
    q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    if marks.get("mouth") is not None:
        mx, my = marks["mouth"]
    else:
        mx, my = 0.5, 0.5
    mx, my = mx * S, my * S
    band_h = 0.10 * S
    top = my - band_h * 0.5
    bottom = top + band_h
    delta = mouth * 0.040 * S

    if marks.get("mouth") is None:
        q.drawPixmap(0, 0, base)  # nothing moves except (maybe) the eyelids below
    else:
        # above the mouth: untouched
        q.drawPixmap(QRectF(0, 0, S, top), base, QRectF(0, 0, S, top))
        # the band: each strip pulled down a little more than the one above it
        n = 24
        for i in range(n):
            s0 = top + band_h * i / n
            s1 = top + band_h * (i + 1) / n
            d0 = delta * _smooth(i / n)
            d1 = delta * _smooth((i + 1) / n)
            q.drawPixmap(QRectF(0, s0 + d0, S, (s1 - s0) + (d1 - d0)), base, QRectF(0, s0, S, s1 - s0))
        # below: the jaw and chest, moved down as one piece
        rest = S - bottom - delta
        if rest > 0:
            q.drawPixmap(QRectF(0, bottom + delta, S, rest), base, QRectF(0, bottom, S, rest))

    # the opening between the lips
    if mouth > 0.06 and marks.get("mouth") is not None:
        ow = 0.052 * S * (0.75 + 0.25 * mouth)
        oh = max(1.0, delta * 0.95)
        cy = my + delta * 0.45
        g = QRadialGradient(QPointF(mx, cy), max(ow, oh))
        g.setColorAt(0.0, QColor(6, 10, 34, int(235 * min(1.0, mouth * 1.6))))
        g.setColorAt(0.65, QColor(8, 16, 52, int(200 * min(1.0, mouth * 1.6))))
        g.setColorAt(1.0, QColor(8, 16, 52, 0))
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(g)
        q.save()
        q.translate(mx, cy)
        q.scale(1.0, oh / ow)
        q.drawEllipse(QPointF(0, 0), ow, ow)
        q.restore()

    # eyelids: skin tone sampled from the cheek under each eye, soft edges
    if blink >= 0.02:
        img = base.toImage()
        er = marks.get("eye_r") or (EYE_RX, EYE_RY)
        rx, ry = er[0] * S, er[1] * S
        lash = QColor(4, 20, 60, int(140 * blink))
        for ex_f, ey_f in marks["eyes"]:
            cx, cy = ex_f * S, ey_f * S
            sx = int(max(0, min(S - 1, cx)))
            sy = int(max(0, min(S - 1, cy + 3.2 * ry)))
            skin = img.pixelColor(sx, sy)
            edge = QColor(skin)
            skin.setAlpha(int(240 * min(1.0, blink * 1.4)))
            edge.setAlpha(0)
            g = QRadialGradient(QPointF(0, 0), rx)
            g.setColorAt(0.0, skin)
            g.setColorAt(0.72, skin)
            g.setColorAt(1.0, edge)
            q.save()
            q.setClipRect(QRectF(cx - rx - 1, cy - ry - 1, 2 * rx + 2, (2 * ry + 2) * blink))
            q.translate(cx, cy)
            q.scale(1.0, ry / rx)
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(g)
            q.drawEllipse(QPointF(0, 0), rx, rx)
            q.restore()
            if blink > 0.4:
                q.setPen(lash)
                y = cy - ry + 2 * ry * blink * 0.9
                q.drawLine(QPointF(cx - rx * 0.7, y), QPointF(cx + rx * 0.7, y))
    q.end()
    return out
