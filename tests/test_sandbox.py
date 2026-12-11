import os
import sys
import time

import pytest

from core import sandbox as sb


def test_dependency_names_only():
    for ok in ("requests", "numpy>=1.2", "uvicorn[standard]", "Flask==3.0.1", "a-b_c.d"):
        assert sb.valid_dependency(ok), ok
    for bad in ("--index-url=http://x", "https://evil/x.whl", "./local", "git+https://x", "a b", "", "x;rm", "-e ."):
        assert not sb.valid_dependency(bad), bad


def test_destructive_commands_refused():
    for cmd in (["rm", "-rf", "x"], ["powershell", "-c", "x"], ["SUDO", "ls"], ["C:\\Windows\\cmd.exe"], ["curl", "x"]):
        assert sb.check_command(cmd)
    assert sb.check_command(["python", "app.py"]) is None and sb.check_command(["node", "a.js"]) is None


def test_runs_and_captures_output(tmp_path):
    r = sb.run([sys.executable, "-c", "print('ciao')"], tmp_path)
    assert r["ok"] and r["stdout"].strip() == "ciao"
    assert "ciao" in sb.format_result(r, 5)
    assert "Command not found" in sb.format_result(sb.run(["no_such_program_xyz"], tmp_path), 5)
    assert "not allowed" in sb.format_result(sb.run(["rm", "x"], tmp_path), 5)


def test_secrets_are_not_visible_to_the_program(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret")
    monkeypatch.setenv("MY_TOKEN", "t0k")
    r = sb.run([sys.executable, "-c", "import os;print(sorted(k for k in os.environ if 'KEY' in k or 'TOKEN' in k))"], tmp_path)
    assert r["stdout"].strip() == "[]"
    h = sb.run([sys.executable, "-c", "import os;print(os.environ['HOME'])"], tmp_path)
    assert str(tmp_path) in h["stdout"]


def test_timeout_kills_the_whole_tree(tmp_path):
    code = "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);time.sleep(60)"
    t0 = time.time()
    r = sb.run([sys.executable, "-c", code], tmp_path, timeout=2)
    assert r["timed_out"] and time.time() - t0 < 15
    assert "Timed out" in sb.format_result(r, 2)


def test_output_is_capped(tmp_path):
    r = sb.run([sys.executable, "-c", "print('x'*100000)"], tmp_path)
    assert len(r["stdout"]) <= sb.OUTPUT_CAP


def test_project_venv_is_separate_and_used(tmp_path):
    ok, _ = sb.ensure_venv(tmp_path)
    assert ok and (tmp_path / ".venv").is_dir()
    r = sb.run(["python", "-c", "import sys;print(sys.prefix)"], tmp_path)
    assert str(tmp_path / ".venv") in r["stdout"]
    assert "Refused" in sb.install(["--index-url=x"], tmp_path) or "No valid" in sb.install(["--index-url=x"], tmp_path)


def test_dev_agent_uses_the_sandbox(tmp_path):
    from actions import dev_agent as da

    out = da._run_project(f"{sys.executable} -c print(1+1)", tmp_path, 10)
    assert "2" in out
    assert "No external" in da._install_dependencies([], tmp_path)
    assert da._try_auto_install("nothing here", tmp_path) is False
