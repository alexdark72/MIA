"""Audio files for the player: finding them and keeping a playlist.

No Qt here, so it can be tested and used from the voice tool's worker thread.
"""

from __future__ import annotations

import os
import random
import re
import unicodedata
from pathlib import Path

AUDIO_EXTS = (".mp3", ".wav", ".flac", ".ogg", ".oga", ".m4a", ".aac", ".opus", ".wma")


def is_audio(path: str | Path) -> bool:
    return str(path).lower().endswith(AUDIO_EXTS)


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def default_roots() -> list[Path]:
    home = Path.home()
    roots = [home / "Music", home / "Musica", home / "Downloads", home / "Desktop"]
    return [r for r in roots if r.is_dir()]


def scan_folder(folder: str | Path, recursive: bool = True, limit: int = 2000) -> list[str]:
    """Audio files in a folder, sorted by path."""
    base = Path(folder).expanduser()
    if base.is_file():
        return [str(base)] if is_audio(base) else []
    found: list[str] = []
    if not base.is_dir():
        return found
    walker = os.walk(base) if recursive else [(str(base), [], os.listdir(base))]
    for dirpath, _dirs, files in walker:
        for f in sorted(files):
            if is_audio(f):
                found.append(os.path.join(dirpath, f))
                if len(found) >= limit:
                    return sorted(found)
    return sorted(found)


def find_tracks(query: str, roots: list[Path] | None = None, limit: int = 50) -> list[str]:
    """Files whose name (or folder) contains every word of the query.

    "Bohemian Rhapsody" finds "Queen - Bohemian Rhapsody.mp3"; accents and
    punctuation are ignored. An empty query returns nothing.
    """
    words = _norm(query).split()
    if not words:
        return []
    hits: list[str] = []
    for root in (roots if roots is not None else default_roots()):
        for path in scan_folder(root, recursive=True, limit=20000):
            hay = _norm(Path(path).stem + " " + Path(path).parent.name)
            if all(w in hay for w in words):
                hits.append(path)
                if len(hits) >= limit:
                    return hits
    return hits


def title_of(path: str) -> str:
    return Path(path).stem.replace("_", " ")


class Playlist:
    def __init__(self, items: list[str] | None = None):
        self.items: list[str] = list(items or [])
        self.index = 0 if self.items else -1
        self.shuffle = False
        self.repeat = "off"  # off | all | one
        self._order: list[int] = []
        self._rebuild()

    def _rebuild(self) -> None:
        self._order = list(range(len(self.items)))
        if self.shuffle:
            current = self.index
            random.shuffle(self._order)
            if current in self._order:  # keep the current track first
                self._order.remove(current)
                self._order.insert(0, current)

    def set_items(self, items: list[str], start: int = 0) -> None:
        self.items = list(items)
        self.index = start if 0 <= start < len(self.items) else (0 if self.items else -1)
        self._rebuild()

    def add(self, items: list[str]) -> None:
        was_empty = not self.items
        self.items += [i for i in items if i not in self.items]
        if was_empty and self.items:
            self.index = 0
        self._rebuild()

    @property
    def current(self) -> str:
        return self.items[self.index] if 0 <= self.index < len(self.items) else ""

    def set_shuffle(self, on: bool) -> None:
        self.shuffle = bool(on)
        self._rebuild()

    def _pos(self) -> int:
        return self._order.index(self.index) if self.index in self._order else 0

    def next(self, auto: bool = False) -> str:
        """The next track ('' at the end of the list). `auto` is a track that
        ended by itself: repeat-one replays it."""
        if not self.items:
            return ""
        if auto and self.repeat == "one":
            return self.current
        pos = self._pos() + 1
        if pos >= len(self._order):
            if self.repeat == "all":
                pos = 0
            else:
                return ""
        self.index = self._order[pos]
        return self.current

    def previous(self) -> str:
        if not self.items:
            return ""
        pos = self._pos() - 1
        if pos < 0:
            pos = len(self._order) - 1 if self.repeat == "all" else 0
        self.index = self._order[pos]
        return self.current

    def select(self, i: int) -> str:
        if 0 <= i < len(self.items):
            self.index = i
        return self.current
