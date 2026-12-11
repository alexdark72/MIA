"""
Semantic memory for MIA: embeddings + a small local vector store.

WHAT IT ADDS
    memory_manager.search_memory() matches words. "Quanto costa la mia
    assicurazione?" would not find a stored fact written as "polizza auto:
    420 euro l'anno". This module embeds every stored fact and the question,
    and ranks by meaning (cosine similarity), so those two meet.

WHERE THE EMBEDDINGS COME FROM
    Any OpenAI-compatible `/v1/embeddings` endpoint. The default is LM Studio on
    this computer (http://127.0.0.1:1234/v1), so nothing leaves the machine.
    The model is detected on its own: the first loaded model whose id contains
    "embed" (for example nomic-embed-text). Both can be overridden in the
    config file: `embeddings_base_url`, `embeddings_model`.

IT CAN NEVER MAKE THINGS WORSE
    Every public function returns None / False when LM Studio is off, no
    embedding model is loaded, or anything else goes wrong, and the caller then
    uses the old word search unchanged. There is no exception path to the user.

STORAGE
    <data>/memory/semantic.db (SQLite). One row per fact: its text, a hash of
    the text, the embedding model and the vector (float32 bytes). A fact is
    re-embedded only when its text or the model changes. Brute-force cosine in
    numpy is instant for the few thousand facts a person accumulates.
"""

from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable, Iterable, Optional

DEFAULT_BASE_URL = "http://127.0.0.1:1234/v1"  # 127.0.0.1, not localhost: IPv4 loopback
MIN_SCORE = 0.30  # below this cosine similarity a hit is noise
_TIMEOUT = 6.0
_lock = threading.RLock()

# Injectable for tests: (texts, base_url, model) -> (vectors, model_used) or None.
_embed_override: Optional[Callable] = None


# ── configuration ────────────────────────────────────────────────────────────
def _cfg(key: str, default):
    try:
        from memory.config_manager import load_api_keys

        v = load_api_keys().get(key, default)
        return default if v in (None, "") else v
    except Exception:
        return default


def enabled() -> bool:
    return bool(_cfg("semantic_memory_enabled", True))


def base_url() -> str:
    url = str(_cfg("embeddings_base_url", DEFAULT_BASE_URL)).strip().rstrip("/")
    return url.replace("localhost", "127.0.0.1")


def db_path() -> Path:
    try:
        from core.paths import data

        folder = data("memory")
    except Exception:
        folder = Path("memory")
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "semantic.db"


# ── embeddings client ────────────────────────────────────────────────────────
def detect_model(url: str) -> str:
    """The configured model, else the first one on the server that looks like an
    embedding model. '' when none is available."""
    configured = str(_cfg("embeddings_model", "")).strip()
    if configured:
        return configured
    import httpx

    r = httpx.get(f"{url}/models", timeout=_TIMEOUT)
    r.raise_for_status()
    ids = [m.get("id", "") for m in r.json().get("data", [])]
    for mid in ids:
        if "embed" in mid.lower():
            return mid
    return ""


def embed(texts: list[str]) -> Optional[tuple[list[list[float]], str]]:
    """-> (vectors, model) or None. Never raises."""
    if not texts:
        return [], ""
    try:
        url = base_url()
        if _embed_override is not None:
            return _embed_override(texts, url, str(_cfg("embeddings_model", "")))
        import httpx

        model = detect_model(url)
        if not model:
            return None
        r = httpx.post(
            f"{url}/embeddings",
            json={"model": model, "input": texts},
            timeout=_TIMEOUT * 4,
        )
        r.raise_for_status()
        rows = sorted(r.json()["data"], key=lambda d: d.get("index", 0))
        vecs = [list(map(float, d["embedding"])) for d in rows]
        if len(vecs) != len(texts):
            return None
        return vecs, model
    except Exception:
        return None


def status() -> dict:
    """For a settings/diagnostics view: is semantic memory usable right now?"""
    if not enabled():
        return {"enabled": False, "ready": False, "detail": "disabled"}
    res = embed(["test"])
    if res is None:
        return {"enabled": True, "ready": False,
                "detail": f"no embedding model reachable at {base_url()} (start LM Studio and load an embedding model)"}
    return {"enabled": True, "ready": True, "model": res[1], "detail": f"{res[1]} via {base_url()}",
            "indexed": count()}


# ── vector store ─────────────────────────────────────────────────────────────
def _connect() -> sqlite3.Connection:
    con = sqlite3.connect(str(db_path()), timeout=10)
    con.execute(
        "CREATE TABLE IF NOT EXISTS items ("
        " id TEXT PRIMARY KEY, cat TEXT, key TEXT, text TEXT, hash TEXT,"
        " model TEXT, dim INTEGER, vec BLOB, updated REAL)"
    )
    return con


def count() -> int:
    try:
        with _lock, _connect() as con:
            return int(con.execute("SELECT COUNT(*) FROM items").fetchone()[0])
    except Exception:
        return 0


def _text_of(cat: str, key: str, value: str) -> str:
    pretty = str(key).replace("_", " ").strip()
    return f"{pretty}: {value}".strip()


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def upsert_many(entries: Iterable[tuple[str, str, str]]) -> int:
    """Embed and store (category, key, value) facts that are new or changed.
    Returns how many were written; 0 when embeddings are unavailable."""
    if not enabled():
        return 0
    try:
        import numpy as np

        items = [(c, k, _text_of(c, k, v)) for c, k, v in entries if str(v).strip()]
        if not items:
            return 0
        with _lock, _connect() as con:
            known = {r[0]: (r[1], r[2]) for r in con.execute("SELECT id, hash, model FROM items")}
            todo = [(c, k, t) for c, k, t in items if known.get(f"{c}/{k}", ("", ""))[0] != _hash(t)]
            if not todo:
                return 0
            res = embed([t for _c, _k, t in todo])
            if res is None:
                return 0
            vecs, model = res
            now = time.time()
            for (c, k, t), v in zip(todo, vecs):
                arr = np.asarray(v, dtype=np.float32)
                con.execute(
                    "INSERT OR REPLACE INTO items VALUES (?,?,?,?,?,?,?,?,?)",
                    (f"{c}/{k}", c, k, t, _hash(t), model, int(arr.size), arr.tobytes(), now),
                )
            return len(todo)
    except Exception:
        return 0


def delete(cat: str, key: str) -> None:
    try:
        with _lock, _connect() as con:
            con.execute("DELETE FROM items WHERE id = ?", (f"{cat}/{key}",))
    except Exception:
        pass


def upsert_async(cat: str, key: str, value: str) -> None:
    """Index one fact in the background so saving a memory is never slowed."""
    if not enabled():
        return
    threading.Thread(target=upsert_many, args=([(cat, key, value)],), daemon=True,
                     name="semantic-upsert").start()


def sync(memory: dict, limit: int = 64) -> int:
    """Index facts that are not indexed yet (at most `limit` per call). Used the
    first time semantic search runs, and after the embedding model changes."""
    pending: list[tuple[str, str, str]] = []
    for cat, items in (memory or {}).items():
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            val = entry.get("value") if isinstance(entry, dict) else entry
            if val:
                pending.append((cat, key, str(val)))
    return upsert_many(pending[:limit]) if pending else 0


def search(query: str, limit: int = 8, min_score: float = MIN_SCORE) -> Optional[list[dict]]:
    """Facts ranked by meaning: [{cat, key, text, score}], best first.
    None when semantic search is unavailable (the caller falls back)."""
    if not enabled() or not (query or "").strip():
        return None
    try:
        import numpy as np

        res = embed([query])
        if res is None:
            return None
        q = np.asarray(res[0][0], dtype=np.float32)
        qn = np.linalg.norm(q)
        if qn == 0:
            return None
        q = q / qn
        with _lock, _connect() as con:
            rows = con.execute(
                "SELECT cat, key, text, dim, vec FROM items WHERE model = ?", (res[1],)
            ).fetchall()
        out = []
        for cat, key, text, dim, blob in rows:
            v = np.frombuffer(blob, dtype=np.float32)
            if v.size != q.size:
                continue
            n = np.linalg.norm(v)
            score = float(np.dot(q, v / n)) if n else 0.0
            if score >= min_score:
                out.append({"cat": cat, "key": key, "text": text, "score": score})
        out.sort(key=lambda r: -r["score"])
        return out[: max(1, limit)]
    except Exception:
        return None
