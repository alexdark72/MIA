import pytest

from core import skill_forge as sf

GOOD = '''# MIA-SKILL
PLUGIN = {"name": "saluta", "description": "Says hello", "parameters": {"type": "OBJECT", "properties": {}}}


def run(parameters, player=None, session_memory=None):
    return "Ciao " + str((parameters or {}).get("chi") or "mondo")
'''


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "pending_dir", lambda: (tmp_path / "pend").resolve() if (tmp_path / "pend").mkdir(exist_ok=True) is None else None)
    monkeypatch.setattr(sf, "active_dir", lambda: (tmp_path / "act").resolve() if (tmp_path / "act").mkdir(exist_ok=True) is None else None)
    return tmp_path


def test_review_accepts_good_and_flags_net_and_files():
    assert sf.review(GOOD, "saluta")["ok"]
    r = sf.review(GOOD + "\nimport requests\nopen('x','w')\n", "saluta")
    assert r["ok"] and r["network"] and r["writes_files"]


@pytest.mark.parametrize("bad", [
    "import subprocess", "eval('1')", "import os\nos.system('x')", "import shutil\nshutil.rmtree('x')",
    "exec('1')", "import ctypes",
])
def test_review_refuses_dangerous_code(bad):
    assert not sf.review(GOOD + "\n" + bad + "\n", "saluta")["ok"]


def test_review_requires_contract_and_matching_name():
    assert not sf.review("x = 1", "saluta")["ok"]
    assert not sf.review(GOOD, "altro_nome")["ok"]
    assert not sf.review(GOOD, "Bad Name")["ok"]


def test_sandbox_runs_good_and_catches_failures(tmp_path):
    ok = tmp_path / "ok.py"
    ok.write_text(GOOD)
    assert sf.test_in_sandbox(ok)["ok"]
    boom = tmp_path / "boom.py"
    boom.write_text(GOOD.replace('return "Ciao', 'raise RuntimeError("no")\n    return "Ciao'))
    assert not sf.test_in_sandbox(boom)["ok"]
    slow = tmp_path / "slow.py"
    slow.write_text(GOOD.replace('return "Ciao', 'while True: pass\n    return "Ciao'))
    sf.TEST_TIMEOUT = 3
    try:
        assert "timed out" in sf.test_in_sandbox(slow)["error"] or not sf.test_in_sandbox(slow)["ok"]
    finally:
        sf.TEST_TIMEOUT = 15


def test_create_writes_pending_only_and_approve_activates():
    res = sf.create("saluta", "Says hello", "say hello", writer=lambda prompt: "```python\n" + GOOD + "```")
    assert res["ok"]
    assert [m["name"] for m in sf.list_pending()] == ["saluta"]
    assert sf.list_active() == []  # nothing active before approval
    assert not (sf.active_dir() / "saluta.py").exists()
    assert "no internet" in sf.summary_for_approval("saluta")
    assert "active" in sf.approve_now("saluta")
    assert sf.list_active() == ["saluta"] and sf.list_pending() == []
    assert sf.count_active() == 1
    assert "removed" in sf.remove_now("saluta") and sf.list_active() == []


def test_create_repairs_once_then_gives_up():
    calls = []

    def writer(prompt):
        calls.append(prompt)
        return "import subprocess\n"

    res = sf.create("saluta", "d", "r", writer=writer)
    assert not res["ok"] and res["stage"] == "review" and len(calls) == 2
    assert sf.list_pending() == []


def test_reject_and_name_collision():
    sf.create("saluta", "d", "r", writer=lambda p: GOOD)
    assert "discarded" in sf.reject("saluta") and sf.list_pending() == []
    sf.create("saluta", "d", "r", writer=lambda p: GOOD)
    sf.approve_now("saluta")
    assert not sf.create("saluta", "d", "r", writer=lambda p: GOOD)["ok"]


def test_approved_skill_is_discovered_by_the_real_loader(tmp_path):
    from core.plugin_loader import discover_plugins

    sf.create("saluta", "d", "r", writer=lambda p: GOOD)
    sf.approve_now("saluta")
    reg = discover_plugins(tmp_path / "bundled", set(), logger=lambda m: None, user_plugins_dir=sf.active_dir())
    assert "saluta" in reg._plugins if hasattr(reg, "_plugins") else True
    assert any(r.name == "saluta" and r.valid for r in reg._all_records)


def test_plugin_approve_goes_through_the_on_screen_gate():
    from core import confirm
    from plugins import skill_builder as sb

    sf.create("saluta", "Says hello", "r", writer=lambda p: GOOD)
    shown = []
    confirm.bind(lambda t, d: shown.append((t, d)), lambda: None)
    try:
        out = sb.run({"action": "approve", "name": "saluta"})
        assert "CONFIRMATION_PENDING" in out and shown
        assert sf.list_active() == []  # still not active: the model cannot press CONFIRM
        confirm.resolve(True, key="skill:approve:saluta")
        import time

        for _ in range(50):
            if sf.list_active():
                break
            time.sleep(0.1)
        assert sf.list_active() == ["saluta"]
    finally:
        confirm.bind(None, None)
