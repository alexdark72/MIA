import numpy as np
import pytest

from core import face_profiles as fp


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(fp, "folder", lambda: tmp_path)
    monkeypatch.setattr(fp, "_protect", lambda blob, slug: blob)
    monkeypatch.setattr(fp, "_reveal", lambda stored, slug: stored)


def _person(seed, views=4):
    rng = np.random.default_rng(seed)
    base = rng.normal(size=128)
    return np.stack([base + rng.normal(scale=0.05, size=128) for _ in range(views)]).astype(np.float32)


def test_save_match_and_forget():
    a, b = _person(1), _person(2)
    assert fp.save("Marco", a, "Ciao {name}!") and fp.save("Giulia", b)
    assert fp.names() == ["Giulia", "Marco"]
    prof = fp.load_all()
    assert fp.match(a[0] + 0.02, prof) == "Marco"
    assert fp.match(b[1], prof) == "Giulia"
    assert fp.match(_person(99)[0], prof) is None  # stranger
    assert fp.forget("Marco") and fp.names() == ["Giulia"] and not fp.forget("Marco")


def test_look_alikes_are_not_guessed():
    a = _person(1)
    twin = a + np.random.default_rng(5).normal(scale=0.02, size=a.shape).astype(np.float32)
    fp.save("Marco", a)
    fp.save("Fratello", twin)
    assert fp.match(a[0], fp.load_all()) is None


def test_invalid_names_and_empty_features_refused():
    assert not fp.save("", _person(1))
    assert not fp.save("x/../y", _person(1))
    assert not fp.save("Marco", np.zeros((0, 128), np.float32))


def test_greeting_by_time_and_custom():
    assert fp.greeting("Marco", hour=9) == "Buongiorno Marco!"
    assert fp.greeting("Marco", hour=15) == "Buon pomeriggio Marco!"
    assert fp.greeting("Marco", hour=22) == "Buonasera Marco!"
    assert fp.greeting("Marco", custom="Ehi {name}, bentornato") == "Ehi Marco, bentornato"


def test_plugin_paths_without_camera(monkeypatch):
    from plugins import face_profiles as plug

    monkeypatch.setattr(fp, "available", lambda: (False, "no camera in tests"))
    assert "no camera" in plug.run({"action": "enroll", "name": "Marco"})
    assert "nobody" in plug.run({"action": "who"}) or "no camera" in plug.run({"action": "who"})
    assert "do not know anyone" in plug.run({"action": "list"})
