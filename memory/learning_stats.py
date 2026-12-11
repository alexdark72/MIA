"""
How much MIA has learned from being used — the numbers behind the LEARNING
panel of the dashboard.

WHY THIS EXISTS
    The panel used to count only the facts in the memory file and skills on
    disk. A person who talks to MIA all day while she saves no new fact saw the
    level stand still, which reads as "she is not learning". Learning is also
    conversations had and abilities exercised, so those are counted here and
    persisted across restarts.

WHAT IS COUNTED
    dialogs    turns the user spoke or typed ("You: ..." lines of the chat log)
    tools      actions that finished successfully ("[TOOL COMPLETE] name")
    abilities  how many DIFFERENT actions have worked at least once
    memories   facts saved to memory

THE SOURCE OF TRUTH IS THE LOG
    `observe_line()` is fed from the one place every line passes through (the
    main window's log sink), so voice, typed text, Gemini Live and local
    pipeline engines are all counted the same way, once.

COST
    A counter increment is a dict update. The file is rewritten at most every
    few seconds and once more on exit, so a crash loses seconds, not history.
    Any failure here is swallowed: counting must never affect the assistant.
"""

from __future__ import annotations

import atexit
import json
import threading
import time
from pathlib import Path
from typing import Optional

_SAVE_EVERY = 5.0  # seconds
_lock = threading.RLock()
_state: Optional[dict] = None
_last_save = 0.0
_dirty = False
_path_override: Optional[Path] = None


def _path() -> Path:
    if _path_override is not None:
        return _path_override
    try:
        from core.paths import data

        folder = data("memory")
    except Exception:
        folder = Path("memory")
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "learning.json"


def _empty() -> dict:
    return {"dialogs": 0, "tools": 0, "memories": 0, "abilities": [], "since": time.time()}


def _load() -> dict:
    global _state
    if _state is None:
        try:
            raw = json.loads(_path().read_text(encoding="utf-8"))
            base = _empty()
            for k in ("dialogs", "tools", "memories"):
                base[k] = max(0, int(raw.get(k, 0)))
            base["abilities"] = sorted({str(a) for a in raw.get("abilities", []) if a})
            base["since"] = float(raw.get("since", base["since"]))
            _state = base
        except Exception:
            _state = _empty()
    return _state


def _save(force: bool = False) -> None:
    global _last_save, _dirty
    if not _dirty:
        return
    now = time.monotonic()
    if not force and now - _last_save < _SAVE_EVERY:
        return
    try:
        path = _path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(_load(), ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        _last_save = now
        _dirty = False
    except Exception:
        pass


def flush() -> None:
    with _lock:
        _save(force=True)


atexit.register(flush)


def bump(key: str, n: int = 1) -> None:
    """Add `n` to a counter ('dialogs', 'tools' or 'memories'). Never raises."""
    global _dirty
    try:
        if n <= 0:
            return
        with _lock:
            st = _load()
            if key in ("dialogs", "tools", "memories"):
                st[key] += int(n)
                _dirty = True
                _save()
    except Exception:
        pass


def note_ability(name: str) -> None:
    """Remember that this action has worked at least once."""
    global _dirty
    try:
        name = (name or "").strip()
        if not name:
            return
        with _lock:
            st = _load()
            if name not in st["abilities"]:
                st["abilities"] = sorted(set(st["abilities"]) | {name})
                _dirty = True
                _save()
    except Exception:
        pass


def observe_line(text: str) -> None:
    """Feed one line of the chat/activity log. Cheap for lines that do not matter."""
    try:
        line = (text or "").lstrip()
        if line.startswith("You:"):
            if line[4:].strip():
                bump("dialogs")
        elif line.startswith("[TOOL COMPLETE]"):
            rest = line[len("[TOOL COMPLETE]"):].strip()
            name = rest.split(" ", 1)[0] if rest else ""
            if name:
                bump("tools")
                note_ability(name)
    except Exception:
        pass


def snapshot() -> dict:
    """{'dialogs', 'tools', 'memories', 'abilities': int, 'since': epoch}."""
    try:
        with _lock:
            st = _load()
            return {"dialogs": st["dialogs"], "tools": st["tools"], "memories": st["memories"],
                    "abilities": len(st["abilities"]), "since": st["since"]}
    except Exception:
        return {"dialogs": 0, "tools": 0, "memories": 0, "abilities": 0, "since": time.time()}
