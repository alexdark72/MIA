"""
Who is in front of MIA: several people, each with a name and a greeting.

The lock screen (plugins/face_activation) knows ONE owner. This module keeps a small
set of named profiles so MIA can greet whoever sits down and speak to them as that
person. It uses the same models (YuNet + SFace) and the same protection for the stored
face data (core/secretstore).

PRIVACY
    Face data stays on this computer, protected like the lock's profile. A person is
    added only when someone asks MIA to learn them, and `forget` deletes the profile.
    This is a convenience (greeting, personalisation), NOT a security check: a photo can
    fool it. Do not use it to unlock anything that matters.

PURE PART / CAMERA PART
    `match()`, `save`, `load_all`, `forget`, `greeting()` need no camera and are tested
    with synthetic features. `look()` and `enroll_from_camera()` use the camera.
"""

from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Optional

import numpy as np

MODEL_ID = "sface_2021dec_int8"
MATCH_AT = 0.42          # cosine similarity to the closest enrolled view
AMBIGUOUS_GAP = 0.04     # best must beat the runner-up by this much
_NAME_RE = re.compile(r"^[\w .'-]{1,40}$", re.UNICODE)


def folder() -> Path:
    try:
        from core.paths import data_dir

        base = Path(data_dir())
    except Exception:
        base = Path("data")
    d = base / "face_profiles"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return s or "persona"


def _protect(blob: str, slug: str) -> str:
    from core import secretstore

    return secretstore.protect(blob, f"face_profile.{slug}")


def _reveal(stored: str, slug: str) -> Optional[str]:
    from core import secretstore

    return secretstore.reveal(stored, f"face_profile.{slug}")


def save(name: str, features: np.ndarray, greeting: str = "") -> bool:
    name = (name or "").strip()
    if not _NAME_RE.match(name):
        return False
    feats = np.asarray(features, dtype=np.float32).reshape(-1, 128)
    if not len(feats):
        return False
    slug = _slug(name)
    doc = {"v": 1, "model": MODEL_ID, "name": name, "greeting": (greeting or "").strip()[:160],
           "views": int(len(feats)), "made": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "features": _protect(base64.b64encode(feats.tobytes()).decode("ascii"), slug)}
    path = folder() / f"{slug}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc), encoding="utf-8")
    tmp.replace(path)
    return True


def load_all() -> dict[str, dict]:
    """{name: {'features': n x 128, 'greeting': str}} for every usable profile."""
    out: dict[str, dict] = {}
    for f in sorted(folder().glob("*.json")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
            if doc.get("model") != MODEL_ID:
                continue
            blob = _reveal(str(doc.get("features") or ""), f.stem)
            if not blob:
                continue
            feats = np.frombuffer(base64.b64decode(blob), dtype=np.float32).reshape(-1, 128).copy()
            out[str(doc["name"])] = {"features": feats, "greeting": str(doc.get("greeting") or "")}
        except Exception:
            continue
    return out


def names() -> list[str]:
    out = []
    for f in sorted(folder().glob("*.json")):
        try:
            out.append(str(json.loads(f.read_text(encoding="utf-8")).get("name") or f.stem))
        except Exception:
            continue
    return out


def forget(name: str) -> bool:
    p = folder() / f"{_slug(name)}.json"
    if p.is_file():
        p.unlink()
        return True
    return False


def _similarity(feature: np.ndarray, views: np.ndarray) -> float:
    p = views / np.maximum(np.linalg.norm(views, axis=1, keepdims=True), 1e-9)
    f = feature / max(float(np.linalg.norm(feature)), 1e-9)
    return float(np.max(p @ f))


def match(feature: np.ndarray, profiles: Optional[dict] = None) -> Optional[str]:
    """The name of the enrolled person this face belongs to, or None (stranger or unsure)."""
    profiles = load_all() if profiles is None else profiles
    scored = sorted(((_similarity(feature, p["features"]), n) for n, p in profiles.items()), reverse=True)
    if not scored or scored[0][0] < MATCH_AT:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < AMBIGUOUS_GAP:
        return None  # two people look alike to the model: do not guess
    return scored[0][1]


def greeting(name: str, hour: Optional[int] = None, custom: str = "") -> str:
    if custom:
        return custom.replace("{name}", name)
    h = time.localtime().tm_hour if hour is None else hour
    part = "Buongiorno" if 5 <= h < 13 else "Buon pomeriggio" if 13 <= h < 18 else "Buonasera"
    return f"{part} {name}!"


# ── camera part ──────────────────────────────────────────────────────────────
def available() -> tuple[bool, str]:
    try:
        from plugins import _face_lock_core as core
    except Exception as e:  # noqa: BLE001
        return False, f"face recognition is not available: {e}"
    if not core.models_present():
        return False, "the face models are not installed yet (they download from the lock screen settings)"
    return True, ""


def enroll_from_camera(name: str, greeting_text: str = "", views: int = 6, seconds: float = 12.0) -> tuple[bool, str]:
    """Collect several views of the person in front of the camera and save them."""
    ok, why = available()
    if not ok:
        return False, why
    from plugins import _face_lock_core as core

    eyes, cam = core.Eyes(), core.Camera(0)
    feats: list[np.ndarray] = []
    end = time.time() + seconds
    try:
        while time.time() < end and len(feats) < views:
            frame = cam.read()
            if frame is None:
                time.sleep(0.1)
                continue
            faces = eyes.faces(frame)
            if len(faces) == 1 and core.big_enough(faces[0], frame):
                feats.append(eyes.feature(frame, faces[0]))
                time.sleep(0.5)  # spread the views a little
    finally:
        try:
            cam.close()
        except Exception:
            pass
    if len(feats) < 3:
        return False, "I could not see one face clearly enough; look at the camera, alone, with good light"
    if not core.same_person(feats):
        return False, "the faces I saw do not look like the same person; try again alone"
    return (True, f"{len(feats)} views saved") if save(name, np.stack(feats), greeting_text) else (False, "could not save the profile")


def look(seconds: float = 4.0) -> tuple[Optional[str], str]:
    """Who is in front of the camera now? -> (name or None, note)."""
    ok, why = available()
    if not ok:
        return None, why
    profiles = load_all()
    if not profiles:
        return None, "nobody is enrolled yet"
    from plugins import _face_lock_core as core

    eyes, cam = core.Eyes(), core.Camera(0)
    end, seen = time.time() + seconds, False
    try:
        while time.time() < end:
            frame = cam.read()
            if frame is None:
                time.sleep(0.1)
                continue
            faces = eyes.faces(frame)
            if faces and core.big_enough(faces[0], frame):
                seen = True
                who = match(eyes.feature(frame, faces[0]), profiles)
                if who:
                    return who, "recognised"
            time.sleep(0.2)
    finally:
        try:
            cam.close()
        except Exception:
            pass
    return None, "a face I do not know" if seen else "I could not see a face"
