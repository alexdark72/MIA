"""
Plugin — MIA saves a standing rule or correction the person gave her.

Use when the person corrects MIA or states a lasting preference ("no, rispondimi più breve",
"preferisco che mi chiami Alex", "never use emojis") and the automatic detector might not
have caught it. Rules are shown in every later conversation.
"""

from memory import feedback

PLUGIN = {
    "name": "teach_rule",
    "description": (
        "Save a lasting rule, preference or correction from the user so MIA follows it in all future "
        "conversations. action 'add' with 'rule' (one short sentence in the user's words, e.g. 'Answer "
        "briefly', 'Call me Alex'), 'list' to read the saved rules, 'forget' with 'rule' (a word from the "
        "rule) to remove one. Use when the user corrects you or says how they want you to behave from now on."
    ),
    "brief": "Save lasting rules and corrections taught by the user.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["add", "list", "forget"]},
            "rule": {"type": "STRING", "description": "the rule, or a word from the rule to forget"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "").strip().lower()
    rule = str(p.get("rule") or "").strip()
    try:
        if action == "add":
            stored = feedback.learn(rule)
            if not stored:
                return "That rule is too short or too long to save."
            if player:
                try:
                    player.write_log(f"SYS: Ho imparato: {stored}")
                except Exception:
                    pass
            return f"Saved. From now on: {stored}"
        if action == "list":
            r = feedback.rules()
            return "Rules: " + "; ".join(r) if r else "No rules saved yet."
        if action == "forget":
            from memory import memory_manager as mm

            needle = rule.lower()
            for key, entry in (mm.load_memory().get(feedback.CATEGORY, {}) or {}).items():
                if needle and needle in mm._entry_value(entry).lower():
                    mm.forget(key, feedback.CATEGORY)
                    return f"Forgotten: {mm._entry_value(entry)}"
            return "I found no saved rule like that."
        return "Say whether to add, list or forget a rule."
    except Exception as e:  # noqa: BLE001
        return f"I could not do that: {e}"
