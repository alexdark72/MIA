import json

import pytest

from core import self_patch as sp


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    base = tmp_path / "app"
    (base / "core").mkdir(parents=True)
    (base / "tests").mkdir()
    (base / "core" / "greet.py").write_text('def hi():\n    return "hello"\n', encoding="utf-8")
    (base / "tests" / "test_greet.py").write_text(
        'from core import greet\n\n\ndef test_hi():\n    assert greet.hi()\n', encoding="utf-8")
    (base / "core" / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(sp, "root", lambda: base)
    st = tmp_path / "store"
    for sub in ("pending", "backups", "work"):
        (st / sub).mkdir(parents=True)
    monkeypatch.setattr(sp, "store", lambda: st)
    return base


def _writer(old, new, file="core/greet.py"):
    return lambda prompt: json.dumps([{"file": file, "edits": [{"find": old, "replace": new}]}])


def test_protected_and_unsafe_paths_are_refused():
    for bad in ("core/self_patch.py", "core/confirm.py", "../x.py", "/etc/passwd", "C:/x.py", "core/skill_forge.py", "a.exe"):
        assert sp.safe_rel(bad) is None
    assert sp.safe_rel("core/greet.py") == "core/greet.py"


def test_edit_must_match_exactly_once():
    assert sp.apply_edits("a a", [{"find": "a", "replace": "b"}])[0] is None
    assert sp.apply_edits("a b", [{"find": "a", "replace": "c"}])[0] == "c b"
    assert sp.apply_edits("x", [{"find": "", "replace": "c"}])[0] is None


def test_propose_tries_on_a_copy_and_does_not_touch_the_real_files(proj):
    res = sp.propose("greet in Italian", ["core/greet.py"], writer=_writer('"hello"', '"ciao"'))
    assert res["ok"], res
    assert "ciao" not in (proj / "core" / "greet.py").read_text()
    assert res["trial"]["tests"] == ["tests/test_greet.py"]
    assert [m["id"] for m in sp.list_pending()] == [res["id"]]


def test_failing_tests_block_the_proposal(proj):
    res = sp.propose("break it", ["core/greet.py"], writer=_writer('return "hello"', 'return ""'))
    assert not res["ok"] and res["stage"] == "tests"
    assert sp.list_pending() == []


def test_syntax_errors_and_bad_edits_are_caught(proj):
    assert sp.propose("x", ["core/greet.py"], writer=_writer("def hi():", "def hi(:"))["stage"] == "compile"
    assert sp.propose("x", ["core/greet.py"], writer=_writer("NOT THERE", "y"))["stage"] == "edits"
    assert sp.propose("x", ["core/confirm.py"], writer=_writer("a", "b"))["stage"] == "files"


def test_apply_backs_up_and_rollback_restores(proj):
    res = sp.propose("greet in Italian", ["core/greet.py"], writer=_writer('"hello"', '"ciao"'))
    assert "greet.py" in sp.summary_for_approval(res["id"])
    assert "applied" in sp.apply_now(res["id"])
    assert '"ciao"' in (proj / "core" / "greet.py").read_text()
    assert sp.list_applied()[0]["id"] == res["id"] and sp.list_pending() == []
    assert "undone" in sp.rollback_now(res["id"])
    assert '"hello"' in (proj / "core" / "greet.py").read_text()
    assert "already" in sp.rollback_now(res["id"])


def test_apply_refuses_when_file_changed_meanwhile(proj):
    res = sp.propose("g", ["core/greet.py"], writer=_writer('"hello"', '"ciao"'))
    (proj / "core" / "greet.py").write_text('def hi():\n    return "other"\n')
    assert "changed since" in sp.apply_now(res["id"])


def test_new_file_proposal_can_add_a_test(proj):
    plan = json.dumps([{"file": "tests/test_new.py", "content": "def test_ok():\n    assert True\n"}])
    res = sp.propose("add test", ["core/greet.py"], writer=lambda p: plan)
    assert res["ok"]
    sp.apply_now(res["id"])
    assert (proj / "tests" / "test_new.py").is_file()
    sp.rollback_now(res["id"])
    assert not (proj / "tests" / "test_new.py").exists()


def test_plugin_apply_needs_the_on_screen_gate(proj):
    import time

    from core import confirm
    from plugins import self_programmer as plug

    res = sp.propose("g", ["core/greet.py"], writer=_writer('"hello"', '"ciao"'))
    shown = []
    confirm.bind(lambda t, d: shown.append(t), lambda: None)
    try:
        assert "CONFIRMATION_PENDING" in plug.run({"action": "apply", "id": res["id"]})
        assert '"hello"' in (proj / "core" / "greet.py").read_text()  # not applied by the model
        confirm.resolve(True, key=f"selfpatch:apply:{res['id']}")
        for _ in range(50):
            if '"ciao"' in (proj / "core" / "greet.py").read_text():
                break
            time.sleep(0.1)
        assert '"ciao"' in (proj / "core" / "greet.py").read_text()
    finally:
        confirm.bind(None, None)
