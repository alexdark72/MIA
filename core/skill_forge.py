"""
Skills written by MIA: she writes a new plugin, tests it in isolation, and it only
becomes active after the user approves it on screen.

THE FLOW
    1. create   the model writes a plugin from a plain request;
    2. check    static review of the source (forbidden calls are refused);
    3. test     the plugin is imported and run once in a separate Python process,
                with a time limit, an empty temporary folder as home, no secrets
                in its environment and (on Linux/macOS) CPU and memory limits;
    4. pending  it waits in <data>/skills_pending, NOT loaded by MIA;
    5. approve  the user presses CONFIRM on the HUD (a button the model cannot
                press) after seeing a summary; only then the file is copied to
                the plugins folder. MIA loads it at the next start.

HONEST LIMITS
    The static review and the test run reduce risk, they are not a security
    boundary: a determined piece of code could still do harm. That is why the
    last word is always the person's, and why the summary lists what the code
    touches (network, files). Read it before confirming.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

MARKER = "# MIA-SKILL"
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,40}$")
TEST_TIMEOUT = 15

_BANNED_CALLS = {"eval", "exec", "compile", "__import__"}
_BANNED_MODULES = {"subprocess", "ctypes", "pickle", "marshal", "pty", "winreg", "multiprocessing"}
_BANNED_ATTRS = {
    ("os", "system"), ("os", "popen"), ("os", "remove"), ("os", "unlink"), ("os", "rmdir"),
    ("os", "removedirs"), ("os", "execv"), ("os", "execl"), ("os", "kill"), ("os", "spawnl"),
    ("shutil", "rmtree"),
}
_NET_MODULES = {"requests", "httpx", "urllib", "urllib3", "http", "socket", "aiohttp", "websockets"}


# ── folders ──────────────────────────────────────────────────────────────────
def pending_dir() -> Path:
    try:
        from core.paths import data

        d = data("skills_pending")
    except Exception:
        d = Path("skills_pending")
    d.mkdir(parents=True, exist_ok=True)
    return d


def active_dir() -> Path:
    try:
        from core.runtime_paths import PATHS

        d = PATHS.plugins_dir
    except Exception:
        d = Path("plugins_user")
    d.mkdir(parents=True, exist_ok=True)
    return d


# ── static review ────────────────────────────────────────────────────────────
def review(source: str, name: str) -> dict:
    """{'ok': bool, 'problems': [...], 'network': bool, 'writes_files': bool}"""
    problems: list[str] = []
    network = writes = False
    if not NAME_RE.match(name or ""):
        problems.append("name must be snake_case, 3-41 characters")
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return {"ok": False, "problems": [f"syntax error: {e}"], "network": False, "writes_files": False}

    has_run = has_plugin = False
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "run":
            has_run = True
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PLUGIN" for t in node.targets):
            has_plugin = True
            try:
                d = ast.literal_eval(node.value)
                if not isinstance(d, dict) or d.get("name") != name:
                    problems.append(f"PLUGIN['name'] must be exactly '{name}'")
                if not d.get("description"):
                    problems.append("PLUGIN needs a description")
            except Exception:
                problems.append("PLUGIN must be a plain literal dict")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for m in mods:
                top = m.split(".")[0]
                if top in _BANNED_MODULES:
                    problems.append(f"forbidden module: {top}")
                if top in _NET_MODULES:
                    network = True
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name) and f.id in _BANNED_CALLS:
                problems.append(f"forbidden call: {f.id}()")
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and (f.value.id, f.attr) in _BANNED_ATTRS:
                problems.append(f"forbidden call: {f.value.id}.{f.attr}()")
            if isinstance(f, ast.Name) and f.id == "open":
                mode = ""
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                    mode = str(node.args[1].value)
                for kw in node.keywords:
                    if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                        mode = str(kw.value.value)
                if any(c in mode for c in "wax+"):
                    writes = True
            if isinstance(f, ast.Attribute) and f.attr in {"write_text", "write_bytes", "mkdir", "unlink", "rename"}:
                writes = True
    if not has_plugin:
        problems.append("missing PLUGIN dict")
    if not has_run:
        problems.append("missing run() function")
    return {"ok": not problems, "problems": problems, "network": network, "writes_files": writes}


# ── isolated test run ────────────────────────────────────────────────────────
_HARNESS = r'''
import importlib.util, json, sys
path, params = sys.argv[1], json.loads(sys.argv[2])
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
except Exception:
    pass
spec = importlib.util.spec_from_file_location("skill_under_test", path)
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
plugin = getattr(mod, "PLUGIN", None)
assert isinstance(plugin, dict) and plugin.get("name") and plugin.get("description"), "bad PLUGIN"
assert callable(getattr(mod, "run", None)), "no run()"
out = mod.run(params, None, None)
assert isinstance(out, str) and out.strip(), "run() must return a non-empty string"
print(json.dumps({"ok": True, "output": out[:400]}))
'''


def test_in_sandbox(path: Path, params: Optional[dict] = None) -> dict:
    """Import and run the skill once in a separate process. Never raises."""
    try:
        with tempfile.TemporaryDirectory(prefix="mia_skill_") as home:
            env = {"PATH": os.environ.get("PATH", ""), "HOME": home, "USERPROFILE": home,
                   "TEMP": home, "TMP": home, "PYTHONIOENCODING": "utf-8"}
            if os.name == "nt":
                env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
            proc = subprocess.run(
                [sys.executable, "-I", "-c", _HARNESS, str(path), json.dumps(params or {})],
                cwd=home, env=env, capture_output=True, text=True, timeout=TEST_TIMEOUT,
            )
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or ["failed"]
            return {"ok": False, "error": tail[0][:300]}
        line = (proc.stdout.strip().splitlines() or ["{}"])[-1]
        res = json.loads(line)
        return {"ok": bool(res.get("ok")), "output": res.get("output", "")}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"timed out after {TEST_TIMEOUT}s"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:300]}


# ── writing a skill ──────────────────────────────────────────────────────────
_PROMPT = '''Write ONE Python plugin file for the assistant MIA. Reply with the code only.

Contract:
- A module-level literal dict PLUGIN = {{"name": "{name}", "description": "...when to call it...",
  "parameters": {{"type": "OBJECT", "properties": {{...}}, "required": []}}}}
- def run(parameters: dict, player=None, session_memory=None) -> str   (never raises; returns a short sentence)
- Only the standard library (plus requests/httpx if it truly needs the web). No subprocess, ctypes, eval, exec,
  os.system, deleting files. Do not read or write outside the system temp folder. Be short and simple.
- The tool must work when called with an empty parameters dict by returning a helpful message.

What the skill must do: {request}
Short description for the model: {description}
{feedback}'''


def _extract_code(text: str) -> str:
    m = re.search(r"```(?:python)?\s*\n(.*?)```", text or "", re.S)
    return (m.group(1) if m else (text or "")).strip() + "\n"


def _ask_model(prompt: str) -> str:
    from core import gemini

    return gemini.text(prompt, tier=gemini.SMART, timeout_ms=90_000)


def create(name: str, description: str, request: str,
           writer: Optional[Callable[[str], str]] = None) -> dict:
    """Write, review and test a skill; leave it pending. Returns a result dict."""
    name = (name or "").strip().lower().replace("-", "_").replace(" ", "_")
    ask = writer or _ask_model
    if not NAME_RE.match(name):
        return {"ok": False, "stage": "name", "error": "invalid skill name"}
    if (active_dir() / f"{name}.py").exists():
        return {"ok": False, "stage": "name", "error": f"a skill called {name} already exists"}
    feedback, last = "", {}
    for attempt in range(2):
        try:
            code = _extract_code(ask(_PROMPT.format(name=name, request=request, description=description, feedback=feedback)))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "stage": "write", "error": str(e)[:200]}
        if MARKER not in code:
            code = f"{MARKER}\n" + code
        rev = review(code, name)
        if not rev["ok"]:
            feedback = "Fix these problems: " + "; ".join(rev["problems"])
            last = {"ok": False, "stage": "review", "error": "; ".join(rev["problems"])}
            continue
        path = pending_dir() / f"{name}.py"
        path.write_text(code, encoding="utf-8")
        test = test_in_sandbox(path)
        if not test["ok"]:
            feedback = f"The test run failed with: {test.get('error')}. Fix it."
            last = {"ok": False, "stage": "test", "error": test.get("error", "")}
            path.unlink(missing_ok=True)
            continue
        meta = {"name": name, "request": request, "description": description, "created": time.time(),
                "network": rev["network"], "writes_files": rev["writes_files"], "test_output": test.get("output", "")}
        (pending_dir() / f"{name}.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        return {"ok": True, **meta}
    return last or {"ok": False, "stage": "write", "error": "no valid code produced"}


# ── pending / active management ──────────────────────────────────────────────
def list_pending() -> list[dict]:
    out = []
    for f in sorted(pending_dir().glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            continue
    return out


def list_active() -> list[str]:
    names = []
    for f in sorted(active_dir().glob("*.py")):
        try:
            if MARKER in f.read_text(encoding="utf-8")[:200]:
                names.append(f.stem)
        except Exception:
            continue
    return names


def count_active() -> int:
    return len(list_active())


def summary_for_approval(name: str) -> str:
    meta = next((m for m in list_pending() if m.get("name") == name), None)
    if not meta:
        return ""
    bits = [meta.get("description") or meta.get("request", "")]
    bits.append("uses the internet" if meta.get("network") else "no internet")
    bits.append("writes files" if meta.get("writes_files") else "writes no files")
    return f"{name}: " + "; ".join(b for b in bits if b)


def approve_now(name: str) -> str:
    """Copy a pending skill to the plugins folder (call only after confirmation)."""
    src = pending_dir() / f"{name}.py"
    if not src.is_file():
        return f"No pending skill called {name}."
    review_now = review(src.read_text(encoding="utf-8"), name)
    if not review_now["ok"]:
        return "The skill no longer passes the safety review: " + "; ".join(review_now["problems"])
    dest = active_dir() / f"{name}.py"
    if dest.exists():
        return f"A skill called {name} is already active."
    dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    src.unlink(missing_ok=True)
    (pending_dir() / f"{name}.json").unlink(missing_ok=True)
    try:
        from memory import learning_stats

        learning_stats.note_ability(f"skill:{name}")
    except Exception:
        pass
    return f"Skill {name} is active. It will be available the next time MIA starts."


def reject(name: str) -> str:
    found = False
    for ext in (".py", ".json"):
        p = pending_dir() / f"{name}{ext}"
        if p.exists():
            p.unlink()
            found = True
    return f"Skill {name} discarded." if found else f"No pending skill called {name}."


def remove_now(name: str) -> str:
    """Delete an ACTIVE skill that MIA wrote (call only after confirmation)."""
    p = active_dir() / f"{name}.py"
    if name not in list_active():
        return f"{name} is not one of the skills MIA wrote."
    p.unlink(missing_ok=True)
    return f"Skill {name} removed. It disappears at the next start."
