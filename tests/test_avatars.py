import json

import pytest
from PIL import Image

from core import avatars as av


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(av, "custom_dir", lambda: tmp_path)
    monkeypatch.setattr(av, "detect_spec", lambda p: None)


def _img(path, size=(300, 400), color=(20, 120, 200)):
    Image.new("RGB", size, color).save(path)
    return path


def test_builtin_avatars_are_listed_and_readable():
    items = {a["id"]: a for a in av.list_avatars()}
    assert {"mia", "rossa", "ciber"} <= set(items)
    for a in items.values():
        assert Image.open(a["path"]).size[0] > 100
    assert items["mia"]["spec"] is None and items["rossa"]["spec"]["mouth"] is None


def test_unknown_avatar_falls_back_to_mia():
    assert av.resolve("does_not_exist")["id"] == "mia"
    assert av.resolve("")["id"] == "mia"


def test_add_custom_converts_saves_and_lists(tmp_path):
    src = _img(tmp_path / "mia di prova.jpg")
    aid, note = av.add_custom(src, "La mia immagine")
    assert aid == "la_mia_immagine" and "without" in note
    item = av.resolve(aid)
    assert item["label"] == "La mia immagine" and not item["builtin"]
    assert item["spec"]["mouth"] is None and item["spec"]["eyes"] is None  # no face model here: nothing guessed
    assert av.add_custom(src, "La mia immagine")[0] == "la_mia_immagine_2"  # no overwrite


def test_add_custom_rejects_bad_files(tmp_path):
    (tmp_path / "x.png").write_text("not an image")
    assert av.add_custom(tmp_path / "x.png")[0] is None
    assert av.add_custom(tmp_path / "missing.png")[0] is None
    assert av.add_custom(_img(tmp_path / "tiny.png", (20, 20)))[0] is None


def test_large_images_are_shrunk(tmp_path):
    aid, _ = av.add_custom(_img(tmp_path / "big.png", (3000, 2000)))
    assert max(Image.open(av.resolve(aid)["path"]).size) <= av.MAX_SIDE


def test_remove_only_custom(tmp_path):
    aid, _ = av.add_custom(_img(tmp_path / "a.png"))
    assert av.remove_custom(aid) and av.resolve(aid)["id"] == "mia"
    assert not av.remove_custom("mia") and not av.remove_custom("../x")


def test_spec_from_face_stays_inside_the_picture():
    s = av.spec_from_face(400, 600, [(150, 200), (250, 200)], (200, 280), (120, 130, 160, 200))
    cx, cy, side = s["crop"]
    assert 0 < side <= 1 and 0 <= cx - side * 400 / 800 and cx + side * 400 / 800 <= 1.0001
    assert s["mouth"] == [0.5, 0.4667] and len(s["eyes"]) == 2


def test_config_avatar_roundtrip(tmp_path, monkeypatch):
    from memory import config_manager as cm

    store = {}
    monkeypatch.setattr(cm, "load_api_keys", lambda: store)
    monkeypatch.setattr(cm, "_patch_config", lambda **kw: store.update(kw))
    assert cm.get_avatar() == "mia"
    cm.save_avatar("Rossa")
    assert cm.get_avatar() == "rossa"
