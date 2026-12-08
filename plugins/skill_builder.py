"""
Plugin — MIA writes her own skills.

"Impara a ..." / "crea una skill che ..." -> MIA writes a plugin, reviews and tests it
in isolation (core/skill_forge.py) and leaves it PENDING. Nothing becomes active
until the user presses CONFIRM on the HUD. Active skills load at the next start.
"""

from core import skill_forge

PLUGIN = {
    "name": "skill_builder",
    "description": (
        "Let MIA create new abilities for herself. action 'create': write a new skill from a plain "
        "request (give 'name' in snake_case, 'description' of when to use it, and 'request' with what "
        "it must do). action 'list': show pending and active skills. action 'approve': ask the user to "
        "confirm activating a pending skill (needs 'name'). action 'reject': discard a pending skill. "
        "action 'remove': ask the user to confirm deleting an active skill. Use when the user asks MIA "
        "to learn, build or add a new skill, tool or ability. A skill is NEVER active before the user "
        "confirms on screen."
    ),
    "brief": "MIA writes, tests and (after the user confirms) activates new skills for herself.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["create", "list", "approve", "reject", "remove"]},
            "name": {"type": "STRING", "description": "snake_case skill name"},
            "description": {"type": "STRING", "description": "when the skill should be used"},
            "request": {"type": "STRING", "description": "what the skill must do"},
        },
        "required": ["action"],
    },
}


def _log(player, text):
    if player:
        try:
            player.write_log(text)
        except Exception:
            pass


def run(parameters: dict, player=None, session_memory=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "").strip().lower()
    name = str(p.get("name") or "").strip().lower().replace("-", "_").replace(" ", "_")
    try:
        if action == "create":
            if not (p.get("request") or "").strip():
                return "Tell me what the new skill should do."
            res = skill_forge.create(name or "new_skill", str(p.get("description") or p.get("request")), str(p["request"]))
            if not res.get("ok"):
                return f"I could not build that skill ({res.get('stage')}): {res.get('error')}."
            _log(player, f"SYS: Skill '{res['name']}' scritta e provata. In attesa della tua approvazione.")
            return (f"I wrote and tested the skill {res['name']}. It is waiting for approval and is not active. "
                    f"Ask the user if they want to activate it.")
        if action == "list":
            pend = [m["name"] for m in skill_forge.list_pending()]
            act = skill_forge.list_active()
            return f"Pending: {', '.join(pend) or 'none'}. Active: {', '.join(act) or 'none'}."
        if action in ("approve", "remove"):
            from core import confirm

            if action == "approve":
                summary = skill_forge.summary_for_approval(name)
                if not summary:
                    return f"There is no pending skill called {name}."
                return confirm.request(key=f"skill:approve:{name}", title=f"Attiva la skill {name}",
                                       detail=summary, run=lambda: skill_forge.approve_now(name))
            return confirm.request(key=f"skill:remove:{name}", title=f"Elimina la skill {name}",
                                   detail="Rimuove una skill creata da MIA.", run=lambda: skill_forge.remove_now(name))
        if action == "reject":
            return skill_forge.reject(name)
        return "Say whether to create, list, approve, reject or remove a skill."
    except Exception as e:  # noqa: BLE001
        return f"Skill builder failed: {e}"
