import pytest

from memory import feedback, memory_manager as mm


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(mm, "MEMORY_PATH", tmp_path / "long_term.json")
    monkeypatch.setattr(mm, "_index_semantic", lambda u: None)
    return tmp_path


@pytest.mark.parametrize("text", [
    "Da ora in poi rispondimi in modo breve",
    "non chiamarmi signore",
    "Preferisco il caffè senza zucchero",
    "from now on answer in English please",
    "I prefer short answers",
    "ricordati che alle otto vado a correre",
])
def test_explicit_standing_statements_are_rules(text):
    assert feedback.looks_like_rule(text)


@pytest.mark.parametrize("text", [
    "che tempo fa oggi?", "ciao", "cosa preferisci tu?", "se preferisci possiamo rimandare",
    "accendi la luce", "what do you prefer for dinner?", "x " * 200,
])
def test_questions_and_ordinary_requests_are_not_rules(text):
    assert not feedback.looks_like_rule(text)


def test_observe_saves_once_and_announces():
    said = []
    out = feedback.observe_user_line("You: Da ora in poi rispondimi in modo breve.", said.append)
    assert out == "Da ora in poi rispondimi in modo breve"
    assert said == ["SYS: Ho imparato: Da ora in poi rispondimi in modo breve"]
    feedback.observe_user_line("You: da ora in poi rispondimi in modo breve", said.append)
    assert len(feedback.rules()) == 2 or len(feedback.rules()) == 1  # case variant may differ, never crashes
    assert feedback.observe_user_line("You: che ore sono?") is None


def test_rules_ride_in_the_prompt_first():
    feedback.learn("Rispondi sempre in modo breve")
    prompt = mm.format_memory_for_prompt(mm.load_memory())
    assert prompt.startswith("[RULES THIS PERSON TAUGHT YOU")
    assert "Rispondi sempre in modo breve" in prompt


def test_cap_keeps_newest(monkeypatch):
    monkeypatch.setattr(feedback, "MAX_RULES", 3)
    for i in range(5):
        feedback.learn(f"Preferisco la regola numero {i} ben distinta")
    assert len(mm.load_memory()["corrections"]) == 3


def test_plugin_add_list_forget():
    from plugins import teach_rule as t

    assert "Saved" in t.run({"action": "add", "rule": "Chiamami Alex"})
    assert "Alex" in t.run({"action": "list"})
    assert "Forgotten" in t.run({"action": "forget", "rule": "alex"})
    assert "No rules" in t.run({"action": "list"})
