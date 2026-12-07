"""Italian interface: complete dictionary, intact placeholders, safe fallbacks."""

import re

from memory import translations as tr
from memory.translations_it_extra import EXTRA, translate_dynamic, translate_log

_PH = re.compile(r"\{\w+\}")


def test_italian_covers_every_key_of_other_languages():
    assert set(tr._TRANSLATIONS["it"]) == set(tr._TRANSLATIONS["ru"])


def test_placeholders_are_preserved():
    for key, value in {**tr._TRANSLATIONS["it"], **EXTRA}.items():
        assert sorted(_PH.findall(key)) == sorted(_PH.findall(value)), key


def test_italian_is_listed_and_translates():
    assert tr.LANGUAGES["it"] == "Italiano"
    assert tr.translate("Settings", "it") == "Impostazioni"
    assert tr.translate("Step {current} of {total}", "it", current=2, total=5) == "Passo 2 di 5"


def test_unknown_text_is_untouched():
    assert translate_dynamic("Some unknown sentence") == "Some unknown sentence"
    assert translate_dynamic("tools are available") == "tools are available"  # no digits: untouched
    assert translate_log("You: ciao") == "You: ciao"


def test_dynamic_fragments_and_log():
    assert translate_dynamic("Updated 10:00:01") == "Aggiornato 10:00:01"
    assert translate_dynamic("Mon 07 Dec 2026") == "Lun 07 dic 2026"
    assert translate_log("SYS: Microphone muted.") == "SYS: Microfono disattivato."
    assert translate_log("SYS: Voice set — Kore") == "SYS: Voce impostata — Kore"


def test_default_language_is_italian(monkeypatch):
    from memory import config_manager as cm

    monkeypatch.setattr(cm, "load_api_keys", lambda: {})
    assert cm.get_ui_language() == "it"
    monkeypatch.setattr(cm, "load_api_keys", lambda: {"ui_language": "xx"})
    assert cm.get_ui_language() == "it"
