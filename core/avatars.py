"""
Avatars: the picture in the centre of MIA, chosen in Settings.

A BUILT-IN avatar ships with the program (assets/images/avatars, plus MIA herself); a
CUSTOM one is an image the person adds, copied into <data>/avatars as PNG. Each avatar
carries a small `spec` that tells the face animation where things are:

    crop   [cx, cy, side]  centre of the square head-and-shoulders crop, as fractions of
                           the picture's width/height, and its side as a fraction of the
                           shorter side;
    eyes   [[x, y], [x, y]] centres of the eyes, fractions of the picture (None = no blink);
    mouth  [x, y]          centre of the mouth (None = the mouth does not move: right for a
                           hand over the lips, a mask, or a face we could not find);
    eye_r  [rx, ry]        eyelid size, fractions of the crop.

A custom picture is analysed with the same face model as the lock screen (YuNet) when it is
installed, which gives eyes and mouth. When it is not, the picture is shown without mouth or
blink movement (sway and breathing still work) rather than guessing wrong and tearing the face.

This module has no Qt, so it is testable on its own.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Optional

DEFAULT_ID = "mia"
MAX_SIDE = 1400
_ID_RE = re.compile(r"^[a-z0-9_\-]{1,40}$")

# eyes/mouth read off a grid over each picture.
BUILTIN: dict[str, dict] = {
    DEFAULT_ID: {"label": "MIA", "file": "assets/images/mia.png", "spec": None},
    "rossa": {
        "label": "Rossa",
        "file": "assets/images/avatars/rossa.png",
        "spec": {"crop": [0.47, 0.52, 0.98], "eyes": [[0.405, 0.465], [0.56, 0.475]],
                 "mouth": None, "eye_r": [0.05, 0.022]},
    },
    "ciber": {
        "label": "Cyber",
        "file": "assets/images/avatars/ciber.png",
        "spec": {"crop": [0.5, 0.36, 1.0], "eyes": [[0.39, 0.35], [0.63, 0.35]],
                 "mouth": [0.5, 0.485], "eye_r": [0.07, 0.03]},
    },
}


# ── folders ──────────────────────────────────────────────────────────────────
def _root() -> Path:
    try:
        from core.runtime_paths import PATHS

        return Path(PATHS.resource_root)
    except Exception:
        return Path(__file__).resolve().parents[1]


def custom_dir() -> Path:
    try:
        from core.paths import data

        d = data("avatars")
    except Exception:
        d = Path("avatars")
    d.mkdir(parents=True, exist_ok=True)
    return d


# ── library ──────────────────────────────────────────────────────────────────
def list_avatars() -> list[dict]:
    """[{id, label, path, builtin, spec}] — built-ins first, then the person's own."""
    out = []
    for aid, meta in BUILTIN.items():
        p = _root() / meta["file"]
        if p.is_file():
            out.append({"id": aid, "label": meta["label"], "path": str(p), "builtin": True,
                        "spec": meta["spec"]})
    for f in sorted(custom_dir().glob("*.json")):
        try:
            meta = json.loads(f.read_text(encoding="utf-8"))
            png = f.with_suffix(".png")
            if png.is_file() and _ID_RE.match(f.stem):
                out.append({"id": f.stem, "label": str(meta.get("label") or f.stem), "path": str(png),
                            "builtin": False, "spec": meta.get("spec")})
        except Exception:
            continue
    return out


def resolve(avatar_id: str) -> dict:
    """The avatar with this id, or MIA herself when it is missing or unreadable."""
    items = {a["id"]: a for a in list_avatars()}
    if avatar_id in items:
        return items[avatar_id]
    return items.get(DEFAULT_ID) or {"id": DEFAULT_ID, "label": "MIA", "path": str(_root() / BUILTIN[DEFAULT_ID]["file"]),
                                     "builtin": True, "spec": None}


def _new_id(label: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:28] or "avatar"
    taken = {a["id"] for a in list_avatars()}
    cand, n = base, 2
    while cand in taken:
        cand, n = f"{base}_{n}", n + 1
    return cand


# ── analysing a picture ──────────────────────────────────────────────────────
def spec_from_face(width: int, height: int, eyes, mouth, face_box) -> dict:
    """Build a spec from detected landmarks (pixels). face_box = (x, y, w, h)."""
    fx, fy, fw, fh = face_box
    short = float(min(width, height))
    side = min(1.0, max(0.35, fw * 2.5 / short))
    cx = min(max(fx + fw / 2.0, side * short / 2.0), width - side * short / 2.0) / width
    cy = min(max(fy + fh * 0.75, side * short / 2.0), height - side * short / 2.0) / height
    return {
        "crop": [round(cx, 4), round(cy, 4), round(side, 4)],
        "eyes": [[round(e[0] / width, 4), round(e[1] / height, 4)] for e in eyes],
        "mouth": [round(mouth[0] / width, 4), round(mouth[1] / height, 4)] if mouth else None,
        "eye_r": [round(min(0.09, fw * 0.17 / (side * short)), 4), round(min(0.04, fw * 0.075 / (side * short)), 4)],
    }


def detect_spec(path: Path) -> Optional[dict]:
    """Eyes and mouth via the lock screen's face model; None when it is not available
    or no single clear face is found."""
    try:
        import cv2
        import numpy as np

        from plugins import _face_lock_core as core

        if not core.models_present():
            return None
        img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return None
        det = cv2.FaceDetectorYN.create(str(core._model(core.DETECTOR_FILE)), "", (img.shape[1], img.shape[0]), 0.7, 0.3, 5)
        _, rows = det.detect(img)
        if rows is None or not len(rows):
            return None
        r = max(rows, key=lambda r: r[2] * r[3])
        pts = r[4:14].reshape(5, 2)  # right eye, left eye, nose, right mouth corner, left mouth corner
        eyes = sorted([tuple(pts[0]), tuple(pts[1])])
        mouth = ((pts[3][0] + pts[4][0]) / 2.0, (pts[3][1] + pts[4][1]) / 2.0)
        return spec_from_face(img.shape[1], img.shape[0], eyes, mouth, tuple(r[:4]))
    except Exception:
        return None


def default_spec() -> dict:
    """Framing when no face could be found: centred, no mouth or blink movement."""
    return {"crop": [0.5, 0.45, 1.0], "eyes": None, "mouth": None, "eye_r": [0.05, 0.022]}


# ── adding / removing ────────────────────────────────────────────────────────
def add_custom(src: str | Path, label: str = "") -> tuple[Optional[str], str]:
    """Copy a picture into the library. -> (id, note) or (None, reason). Never raises."""
    try:
        from PIL import Image

        src = Path(src)
        if not src.is_file():
            return None, "file not found"
        if src.stat().st_size > 25 * 1024 * 1024:
            return None, "the image is too large (25 MB max)"
        im = Image.open(src)
        im.load()
        im = im.convert("RGB")
        if min(im.size) < 64:
            return None, "the image is too small"
        if max(im.size) > MAX_SIDE:
            im.thumbnail((MAX_SIDE, MAX_SIDE))
        label = (label or src.stem).strip()[:40] or "Avatar"
        aid = _new_id(label)
        png = custom_dir() / f"{aid}.png"
        im.save(png, format="PNG")
        spec = detect_spec(png)
        note = "face found: eyes and mouth will move" if spec else "shown without mouth/blink movement (face model not available or no clear face)"
        (custom_dir() / f"{aid}.json").write_text(
            json.dumps({"label": label, "spec": spec or default_spec(), "added": time.time()}, ensure_ascii=False),
            encoding="utf-8")
        return aid, note
    except Exception as e:  # noqa: BLE001
        return None, f"could not add the image: {str(e)[:120]}"


def remove_custom(avatar_id: str) -> bool:
    if avatar_id in BUILTIN or not _ID_RE.match(avatar_id or ""):
        return False
    found = False
    for ext in (".png", ".json"):
        p = custom_dir() / f"{avatar_id}{ext}"
        if p.is_file():
            p.unlink()
            found = True
    return found
