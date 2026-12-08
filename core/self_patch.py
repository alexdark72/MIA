"""
MIA changes her own code: propose -> try on a copy -> approve on screen -> apply, with backup.

THE FLOW
    1. propose   the model reads the files it needs and answers with exact
                 search/replace edits (never a whole-file rewrite);
    2. try       the edits are applied to a COPY of the program, never the real one.
                 Every changed file must compile and the related tests must pass,
                 run in a separate process with a time limit;
    3. pending   the diff waits in <data>/self_patch/pending;
    4. apply     only after the user presses CONFIRM on the HUD (a button the model
                 cannot press). The original files are saved first;
    5. rollback  any applied change can be undone from its backup.
    The new code is used at the next start.

WHAT SHE MAY NOT TOUCH
    The pieces that keep the person in control cannot be edited by her: this file,
    the confirmation gate, the skill forge, the secret store and the tools that drive
    them. Those changes are made by a person, in the repository.

HONEST LIMITS
    Passing tests means the code compiles and what the tests cover still works. It does
    not prove the change is good. Read the summary and the diff before confirming.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

PROTECTED = {
    "core/self_patch.py", "core/confirm.py", "core/skill_forge.py", "core/secretstore.py",
    "plugins/self_programmer.py", "plugins/skill_builder.py", "plugins/teach_rule.py",
}
PROTECTED_PREFIXES = (".git/", "tests/test_self_patch", "tests/test_skill_forge")
_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "cache", "node_modules", "dist", "build", ".venv", "venv"}
_MAX_FILE_BYTES = 120_000
_TEST_TIMEOUT = 300


# ── folders ──────────────────────────────────────────────────────────────────
def root() -> Path:
    try:
        from core.runtime_paths import PATHS

        return Path(PATHS.resource_root)
    except Exception:
        return Path(__file__).resolve().parents[1]


def store() -> Path:
    try:
        from core.paths import data

        d = data("self_patch")
    except Exception:
        d = Path("self_patch")
    for sub in ("pending", "backups", "work"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d


def writable() -> bool:
    """A packaged (frozen) install cannot be edited; a source checkout can."""
    return not getattr(sys, "frozen", False) and os.access(root(), os.W_OK)


# ── paths and edits ──────────────────────────────────────────────────────────
def safe_rel(rel: str) -> Optional[str]:
    """Normalised project-relative path, or None when it is unsafe or protected."""
    rel = (rel or "").replace("\\", "/").strip()
    while rel.startswith("./"):
        rel = rel[2:]
    if not rel or rel.startswith("/") or ".." in rel.split("/") or ":" in rel:
        return None
    if rel in PROTECTED or any(rel.startswith(p) for p in PROTECTED_PREFIXES):
        return None
    if Path(rel).suffix not in {".py", ".md", ".json", ".txt"}:
        return None
    return rel


def list_source_files() -> list[str]:
    out = []
    base = root()
    for dirpath, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for f in files:
            if f.endswith(".py"):
                out.append(str(Path(dirpath, f).relative_to(base)).replace("\\", "/"))
    return sorted(out)


def apply_edits(text: str, edits: list[dict]) -> tuple[Optional[str], str]:
    """Apply exact find/replace edits in order. -> (new_text, '') or (None, reason)."""
    for i, e in enumerate(edits):
        find, rep = e.get("find", ""), e.get("replace", "")
        if not isinstance(find, str) or not find:
            return None, f"edit {i + 1}: empty 'find'"
        n = text.count(find)
        if n != 1:
            return None, f"edit {i + 1}: the text to replace appears {n} times (must be exactly once)"
        text = text.replace(find, rep if isinstance(rep, str) else "")
    return text, ""


def build_changes(plan: list[dict], base: Optional[Path] = None) -> tuple[dict, str]:
    """plan = [{'file', 'edits': [{'find','replace'}]}] -> ({rel: (old, new)}, error)."""
    base = base or root()
    changes: dict[str, tuple[str, str]] = {}
    for item in plan or []:
        rel = safe_rel(str(item.get("file", "")))
        if rel is None:
            return {}, f"file not allowed: {item.get('file')}"
        path = base / rel
        if path.is_file():
            old = path.read_text(encoding="utf-8")
            new, err = apply_edits(old, item.get("edits", []))
        elif isinstance(item.get("content"), str):  # a NEW file
            old, new, err = "", item["content"], ""
        else:
            return {}, f"file does not exist: {rel}"
        if new is None:
            return {}, f"{rel}: {err}"
        if len(new.encode("utf-8")) > _MAX_FILE_BYTES:
            return {}, f"{rel}: file too large"
        if new != old:
            changes[rel] = (old, new)
    if not changes:
        return {}, "the proposal changes nothing"
    return changes, ""


def make_diff(changes: dict) -> str:
    parts = []
    for rel, (old, new) in changes.items():
        parts.extend(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                          f"a/{rel}", f"b/{rel}"))
    return "".join(parts)


# ── trial on a copy ──────────────────────────────────────────────────────────
def _copy_tree(dst: Path) -> None:
    base = root()
    for dirpath, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith("assets")]
        rel = Path(dirpath).relative_to(base)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in files:
            if f.endswith((".py", ".json", ".txt", ".md", ".toml", ".ini", ".cfg")):
                try:
                    shutil.copy2(Path(dirpath, f), dst / rel / f)
                except OSError:
                    pass


def related_tests(changed: list[str], base: Path) -> list[str]:
    """Test files that mention a changed module by name, else a small smoke set."""
    tests = sorted((base / "tests").glob("test_*.py")) if (base / "tests").is_dir() else []
    stems = {Path(c).stem for c in changed if c.endswith(".py")}
    hit = []
    for t in tests:
        try:
            body = t.read_text(encoding="utf-8")
        except Exception:
            continue
        if t.stem[5:] in stems or any(re.search(rf"\b{re.escape(s)}\b", body) for s in stems):
            hit.append(f"tests/{t.name}")
    return hit[:12]


def trial(changes: dict, runner: Optional[Callable] = None) -> dict:
    """Apply the changes to a copy and check them. Never touches the real program."""
    runner = runner or _run_pytest
    work = Path(tempfile.mkdtemp(prefix="trial_", dir=str(store() / "work")))
    try:
        _copy_tree(work)
        for rel, (_old, new) in changes.items():
            p = work / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(new, encoding="utf-8")
        for rel in changes:
            if rel.endswith(".py"):
                try:
                    compile(changes[rel][1], rel, "exec")
                except SyntaxError as e:
                    return {"ok": False, "stage": "compile", "error": f"{rel}: {e.msg} (line {e.lineno})"}
        tests = related_tests(list(changes), work)
        if not tests:
            return {"ok": True, "tests": [], "note": "no related tests were found; only compilation was checked"}
        res = runner(work, tests)
        res["tests"] = tests
        return res
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _run_pytest(work: Path, tests: list[str]) -> dict:
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "SYSTEMROOT", "LANG", "QT_QPA_PLATFORM"}}
    env.update(HOME=str(work), USERPROFILE=str(work), QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1")
    try:
        proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *tests],
                              cwd=work, env=env, capture_output=True, text=True, timeout=_TEST_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"ok": False, "stage": "tests", "error": f"tests timed out after {_TEST_TIMEOUT}s"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "stage": "tests", "error": str(e)[:300]}
    tail = (proc.stdout or proc.stderr).strip().splitlines()[-1:] or [""]
    if proc.returncode != 0:
        return {"ok": False, "stage": "tests", "error": tail[0][:300]}
    return {"ok": True, "summary": tail[0]}


# ── proposals ────────────────────────────────────────────────────────────────
def _ask_model(prompt: str) -> str:
    from core import gemini

    return gemini.text(prompt, tier=gemini.SMART, timeout_ms=120_000)


def _json_from(text: str):
    m = re.search(r"```(?:json)?\s*\n(.*?)```", text or "", re.S)
    raw = (m.group(1) if m else text or "").strip()
    start = min([i for i in (raw.find("["), raw.find("{")) if i >= 0] or [0])
    return json.loads(raw[start:])


_EDIT_PROMPT = '''You are editing the source code of the assistant MIA (Python). Goal: {goal}

Files (path, then content):
{files}

Reply with JSON only: a list like
[{{"file": "path/in/project.py", "edits": [{{"find": "exact text that occurs ONCE", "replace": "new text"}}]}}]
Rules: smallest possible change; "find" must match the file exactly and appear exactly once;
do not rewrite whole files; do not touch security/approval code; keep existing style; you may
add a test file by giving {{"file": "tests/test_x.py", "content": "..."}} for a NEW file.
{feedback}'''


def propose(goal: str, files: Optional[list[str]] = None,
            writer: Optional[Callable[[str], str]] = None, runner: Optional[Callable] = None) -> dict:
    """Ask the model for a change, try it on a copy and leave it pending."""
    if not writable():
        return {"ok": False, "stage": "install", "error": "this installation is read-only; self-editing needs a source checkout"}
    ask = writer or _ask_model
    if not files:
        listing = "\n".join(list_source_files()[:500])
        try:
            files = _json_from(ask(f"Goal: {goal}\nWhich of these project files must be read to do it? "
                                   f"Reply with a JSON list of at most 4 paths.\n{listing}"))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "stage": "files", "error": f"could not choose files: {e}"}
    chosen = []
    for f in (files or [])[:4]:
        rel = safe_rel(str(f))
        if rel and (root() / rel).is_file():
            chosen.append(rel)
    if not chosen:
        return {"ok": False, "stage": "files", "error": "no editable file selected"}
    blob = "\n\n".join(f"--- {rel}\n{(root() / rel).read_text(encoding='utf-8')[:60000]}" for rel in chosen)
    feedback, last = "", {"ok": False, "stage": "write", "error": "no valid change produced"}
    for _attempt in range(2):
        try:
            plan = _json_from(ask(_EDIT_PROMPT.format(goal=goal, files=blob, feedback=feedback)))
            if isinstance(plan, dict):
                plan = [plan]
            changes, err = build_changes(plan)
        except Exception as e:  # noqa: BLE001
            changes, err = {}, f"unreadable proposal: {e}"
        if err:
            feedback, last = f"Your previous answer was rejected: {err}. Try again.", {"ok": False, "stage": "edits", "error": err}
            continue
        res = trial(changes, runner)
        if not res.get("ok"):
            feedback = f"The trial failed ({res.get('stage')}): {res.get('error')}. Fix it."
            last = {"ok": False, "stage": res.get("stage", "trial"), "error": res.get("error", "")}
            continue
        pid = time.strftime("%Y%m%d-%H%M%S")
        meta = {"id": pid, "goal": goal, "files": sorted(changes), "diff": make_diff(changes),
                "trial": res, "created": time.time(),
                "changes": {k: [o, n] for k, (o, n) in changes.items()}}
        (store() / "pending" / f"{pid}.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        return {"ok": True, "id": pid, "goal": goal, "files": meta["files"], "trial": res}
    return last


def list_pending() -> list[dict]:
    out = []
    for f in sorted((store() / "pending").glob("*.json")):
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
            out.append({"id": m["id"], "goal": m["goal"], "files": m["files"]})
        except Exception:
            continue
    return out


def summary_for_approval(pid: str) -> str:
    p = store() / "pending" / f"{pid}.json"
    if not p.is_file():
        return ""
    m = json.loads(p.read_text(encoding="utf-8"))
    added = sum(1 for l in m["diff"].splitlines() if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in m["diff"].splitlines() if l.startswith("-") and not l.startswith("---"))
    t = m["trial"]
    chk = t.get("summary") or t.get("note") or "ok"
    return f"{m['goal']} — {', '.join(m['files'])} (+{added}/-{removed}); test: {chk}"


def apply_now(pid: str) -> str:
    """Apply a pending change to the real program (call only after confirmation)."""
    p = store() / "pending" / f"{pid}.json"
    if not p.is_file():
        return f"No pending change {pid}."
    m = json.loads(p.read_text(encoding="utf-8"))
    base = root()
    backup = store() / "backups" / pid
    backup.mkdir(parents=True, exist_ok=True)
    manifest = {"id": pid, "goal": m["goal"], "files": {}, "applied": time.time()}
    for rel, (old, new) in m["changes"].items():
        if safe_rel(rel) is None:
            return f"Refused: {rel} is protected."
        target = base / rel
        current = target.read_text(encoding="utf-8") if target.is_file() else None
        if current is not None and current != old:
            return f"{rel} changed since the proposal was made; ask again."
    for rel, (old, new) in m["changes"].items():
        target = base / rel
        existed = target.is_file()
        if existed:
            (backup / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup / rel)
        manifest["files"][rel] = existed
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(new, encoding="utf-8")
    (backup / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    p.unlink(missing_ok=True)
    return f"Change {pid} applied. It takes effect the next time MIA starts. It can be undone (rollback {pid})."


def list_applied() -> list[dict]:
    out = []
    for f in sorted((store() / "backups").glob("*/manifest.json")):
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
            if not m.get("rolled_back"):
                out.append({"id": m["id"], "goal": m["goal"], "files": list(m["files"])})
        except Exception:
            continue
    return out


def rollback_now(pid: str) -> str:
    """Restore the files saved before a change (call only after confirmation)."""
    bdir = store() / "backups" / pid
    mf = bdir / "manifest.json"
    if not mf.is_file():
        return f"No applied change {pid}."
    m = json.loads(mf.read_text(encoding="utf-8"))
    if m.get("rolled_back"):
        return f"Change {pid} was already undone."
    base = root()
    for rel, existed in m["files"].items():
        if safe_rel(rel) is None:
            continue
        target = base / rel
        if existed and (bdir / rel).is_file():
            shutil.copy2(bdir / rel, target)
        elif not existed:
            target.unlink(missing_ok=True)
    m["rolled_back"] = time.time()
    mf.write_text(json.dumps(m), encoding="utf-8")
    return f"Change {pid} undone. It takes effect at the next start."


def discard(pid: str) -> str:
    p = store() / "pending" / f"{pid}.json"
    if p.is_file():
        p.unlink()
        return f"Change {pid} discarded."
    return f"No pending change {pid}."
