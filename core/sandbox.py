"""
A safer place to run the programs MIA writes (dev_agent).

WHAT IT DOES
    * its own virtual environment per project (`<project>/.venv`): packages MIA installs
      for a project never touch MIA's own Python;
    * only package NAMES from the model are installed (no URLs, paths or pip options, which
      is how an install request becomes arbitrary code);
    * the program runs with a scrubbed environment: no API keys, tokens or other secrets
      from MIA's process, a home folder inside the project, and a time limit;
    * on timeout the whole process group is stopped, so a server it started does not linger;
    * output is capped; on Linux/macOS CPU time, memory (Python only) and file size are limited;
    * a small list of destructive commands is refused (rm, del, format, shutdown, sudo, ...).

WHAT IT DOES NOT DO
    It is not a container. The program still runs as the same user and can reach the
    network and the files that user can reach. It removes the accidents and the easy
    abuses (leaked keys, global installs, runaway processes); for code you do not trust at
    all, use a virtual machine.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import Optional

OUTPUT_CAP = 20_000
DENIED = {"rm", "rmdir", "del", "rd", "erase", "format", "shutdown", "reboot", "halt", "poweroff", "mkfs",
          "dd", "sudo", "su", "chmod", "chown", "reg", "regedit", "diskpart", "powershell", "pwsh", "cmd",
          "bash", "sh", "wmic", "taskkill", "kill", "killall", "curl", "wget"}
_DEP_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*(\[[A-Za-z0-9_,\-]+\])?([<>=!~]=?[A-Za-z0-9_.*+\-]+(,[<>=!~]=?[A-Za-z0-9_.*+\-]+)*)?$")
_KEEP_ENV = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL", "TZ", "DISPLAY",
             "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "QT_QPA_PLATFORM"}


# ── checks ───────────────────────────────────────────────────────────────────
def valid_dependency(dep: str) -> bool:
    """A plain package name with an optional version/extras, nothing else."""
    dep = (dep or "").strip()
    return bool(dep) and len(dep) <= 80 and bool(_DEP_OK.match(dep))


def check_command(argv: list[str]) -> Optional[str]:
    """None when the command may run, else the reason it is refused."""
    if not argv:
        return "empty command"
    exe = argv[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    for ext in (".exe", ".bat", ".cmd", ".com"):
        if exe.endswith(ext):
            exe = exe[: -len(ext)]
    if exe in DENIED:
        return f"'{exe}' is not allowed in the sandbox"
    return None


def clean_env(project_dir: Path, extra: Optional[dict] = None) -> dict:
    env = {k: v for k, v in os.environ.items() if k.upper() in _KEEP_ENV}
    home = Path(project_dir) / ".sandbox_home"
    home.mkdir(parents=True, exist_ok=True)
    env.update(HOME=str(home), USERPROFILE=str(home), TEMP=str(home), TMP=str(home), TMPDIR=str(home),
               PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    venv = venv_dir(project_dir)
    if venv.is_dir():
        bindir = venv / ("Scripts" if os.name == "nt" else "bin")
        env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
        env["VIRTUAL_ENV"] = str(venv)
    env.update(extra or {})
    return env


# ── environment ──────────────────────────────────────────────────────────────
def venv_dir(project_dir: Path) -> Path:
    return Path(project_dir) / ".venv"


def _base_python() -> str:
    if not getattr(sys, "frozen", False):
        return sys.executable
    return shutil.which("python3") or shutil.which("python") or sys.executable


def venv_python(project_dir: Path) -> str:
    v = venv_dir(project_dir)
    exe = v / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(exe) if exe.is_file() else _base_python()


def ensure_venv(project_dir: Path) -> tuple[bool, str]:
    project_dir = Path(project_dir)
    if venv_python(project_dir) != _base_python():
        return True, "ready"
    try:
        proc = subprocess.run([_base_python(), "-m", "venv", str(venv_dir(project_dir))],
                              capture_output=True, text=True, timeout=120)
    except Exception as e:  # noqa: BLE001
        return False, f"could not create the project environment: {e}"
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or "venv failed").strip()[-200:]
    return True, "created"


# ── running ──────────────────────────────────────────────────────────────────
def _limits(timeout: int, python: bool):
    if os.name == "nt":
        return None

    def apply():
        try:
            import resource

            resource.setrlimit(resource.RLIMIT_CPU, (int(timeout) + 5, int(timeout) + 5))
            resource.setrlimit(resource.RLIMIT_FSIZE, (200 << 20, 200 << 20))
            if python:
                resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
        except Exception:
            pass

    return apply


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=10)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def run(argv: list[str], project_dir: Path, timeout: int = 30) -> dict:
    """Run a command in the sandbox -> {'ok','code','stdout','stderr','timed_out','error'}. Never raises."""
    project_dir = Path(project_dir)
    why = check_command(argv)
    if why:
        return {"ok": False, "code": None, "stdout": "", "stderr": "", "timed_out": False, "error": why}
    argv = list(argv)
    is_python = Path(argv[0]).name.lower().startswith("python")
    if argv[0].lower() in ("python", "python3", "python.exe"):
        argv[0] = venv_python(project_dir)
    kwargs = {"preexec_fn": _limits(timeout, is_python)} if os.name != "nt" else {"creationflags": 0x00000200}
    if os.name != "nt":
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(argv, cwd=str(project_dir), env=clean_env(project_dir), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", **kwargs)
    except FileNotFoundError as e:
        return {"ok": False, "code": None, "stdout": "", "stderr": "", "timed_out": False, "error": f"command not found: {e}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "code": None, "stdout": "", "stderr": "", "timed_out": False, "error": str(e)}
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tree(proc)
        try:
            out, err = proc.communicate(timeout=5)
        except Exception:
            out, err = "", ""
    return {"ok": proc.returncode == 0 and not timed_out, "code": proc.returncode, "timed_out": timed_out,
            "stdout": (out or "")[-OUTPUT_CAP:], "stderr": (err or "")[-OUTPUT_CAP:], "error": ""}


def install(deps: list[str], project_dir: Path, timeout: int = 180) -> str:
    """pip install into the PROJECT's environment. Returns a short status sentence."""
    good = [d.strip() for d in deps or [] if valid_dependency(d)]
    bad = [d for d in deps or [] if not valid_dependency(d)]
    if not good:
        return "No valid dependencies to install." + (f" Refused: {', '.join(bad)}" if bad else "")
    ok, note = ensure_venv(project_dir)
    if not ok:
        return note
    res = run([venv_python(project_dir), "-m", "pip", "install", *good], project_dir, timeout=timeout)
    refused = f" Refused (not a plain package name): {', '.join(bad)}." if bad else ""
    if res["ok"]:
        return f"Installed in the project environment: {', '.join(good)}.{refused}"
    tail = (res["stderr"] or res["error"] or "").strip()[-200:]
    return f"Install warning (non-fatal): {tail}{refused}"


def format_result(res: dict, timeout: int) -> str:
    """The text dev_agent has always returned from a run."""
    if res.get("error"):
        return f"Command not found: {res['error']}" if "not found" in res["error"] else f"Run error: {res['error']}"
    if res.get("timed_out"):
        return f"Timed out after {timeout}s — long-running app (server/GUI) is likely working."
    parts = []
    if res["stdout"].strip():
        parts.append(f"STDOUT:\n{res['stdout'].strip()}")
    if res["stderr"].strip():
        parts.append(f"STDERR:\n{res['stderr'].strip()}")
    return "\n\n".join(parts) if parts else "Ran with no output."
