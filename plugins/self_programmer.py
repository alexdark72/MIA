"""
Plugin — MIA reprograms herself (her own source code), safely.

Proposals are tried on a copy with the tests, shown to the user and applied only after
CONFIRM on the HUD; the old files are backed up and any change can be undone.
See core/self_patch.py for the rules and the files she can never edit.
"""

from core import self_patch as sp

PLUGIN = {
    "name": "self_programmer",
    "description": (
        "Let MIA improve or fix her OWN program code. action 'propose' with 'goal' (what to change, in "
        "plain words; optional 'files' = project paths): she writes the change, tries it on a copy with the "
        "tests and keeps it pending. 'list' shows pending and applied changes. 'apply' with 'id' asks the "
        "user to confirm applying it. 'rollback' with 'id' asks the user to confirm undoing an applied "
        "change. 'discard' with 'id' drops a pending one. Use when the user asks MIA to change how she "
        "works, fix a bug in herself or add a feature to herself. Nothing changes without the user's "
        "on-screen confirmation. For a brand-new standalone tool use skill_builder instead."
    ),
    "brief": "MIA proposes, tests and (after confirmation) applies changes to her own code, with undo.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["propose", "list", "apply", "rollback", "discard"]},
            "goal": {"type": "STRING", "description": "what to change"},
            "files": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "project files to edit (optional)"},
            "id": {"type": "STRING", "description": "change id"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "").strip().lower()
    pid = str(p.get("id") or "").strip()
    try:
        if action == "propose":
            goal = str(p.get("goal") or "").strip()
            if not goal:
                return "Tell me what I should change in myself."
            res = sp.propose(goal, list(p.get("files") or []) or None)
            if not res.get("ok"):
                return f"I could not make a safe change ({res.get('stage')}): {res.get('error')}."
            if player:
                try:
                    player.write_log(f"SYS: Modifica {res['id']} pronta e provata su una copia. In attesa della tua approvazione.")
                except Exception:
                    pass
            return (f"I prepared change {res['id']} for: {res['goal']}. It touches {', '.join(res['files'])} and passed "
                    f"its checks on a copy. It is NOT applied. Ask the user if they want to apply it.")
        if action == "list":
            pend = [f"{m['id']} ({m['goal']})" for m in sp.list_pending()]
            done = [f"{m['id']} ({m['goal']})" for m in sp.list_applied()]
            return f"Pending: {'; '.join(pend) or 'none'}. Applied: {'; '.join(done) or 'none'}."
        if action in ("apply", "rollback"):
            from core import confirm

            if action == "apply":
                summary = sp.summary_for_approval(pid)
                if not summary:
                    return f"There is no pending change {pid}."
                return confirm.request(key=f"selfpatch:apply:{pid}", title=f"Modifica il codice di MIA ({pid})",
                                       detail=summary, run=lambda: sp.apply_now(pid))
            return confirm.request(key=f"selfpatch:undo:{pid}", title=f"Annulla la modifica {pid}",
                                   detail="Ripristina i file com'erano prima.", run=lambda: sp.rollback_now(pid))
        if action == "discard":
            return sp.discard(pid)
        return "Say whether to propose, list, apply, rollback or discard."
    except Exception as e:  # noqa: BLE001
        return f"Self-programming failed: {e}"
