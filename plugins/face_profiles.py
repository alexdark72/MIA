"""
Plugin — who is there? Named face profiles and a personal greeting.

"Impara il mio volto, sono Marco" / "chi sono?" / "salutami" / "dimentica Marco".
Face data stays on this computer (core/face_profiles). It is a convenience, not a lock.
"""

from core import face_profiles as fp

PLUGIN = {
    "name": "face_profiles",
    "description": (
        "Recognise people by their face through the camera and greet them by name. action 'enroll' with "
        "'name' (and optional 'greeting'): learn the person in front of the camera (only when they ask, "
        "and only one person in view). 'who': say who is in front of the camera. 'greet': look and greet "
        "that person by name. 'list': names learned. 'forget' with 'name': delete that person's face data. "
        "This is NOT a security check."
    ),
    "brief": "Learn faces, say who is there and greet people by name (local, not a lock).",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["enroll", "who", "greet", "list", "forget"]},
            "name": {"type": "STRING", "description": "the person's name"},
            "greeting": {"type": "STRING", "description": "optional custom greeting; {name} is replaced"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "").strip().lower()
    name = str(p.get("name") or "").strip()
    try:
        if action == "enroll":
            if not name:
                return "Tell me the name of the person to learn."
            ok, note = fp.enroll_from_camera(name, str(p.get("greeting") or ""))
            return f"Done: I learned {name} ({note})." if ok else f"I could not learn {name}: {note}."
        if action in ("who", "greet"):
            who, note = fp.look()
            if not who:
                return f"I do not know who this is: {note}."
            if action == "who":
                return f"This is {who}."
            custom = fp.load_all().get(who, {}).get("greeting", "")
            return f"Greet them now, in their language, like this: {fp.greeting(who, custom=custom)}"
        if action == "list":
            n = fp.names()
            return "People I know: " + ", ".join(n) if n else "I do not know anyone yet."
        if action == "forget":
            return f"Deleted the face data of {name}." if fp.forget(name) else f"I do not know a person called {name}."
        return "Say whether to enroll, who, greet, list or forget."
    except Exception as e:  # noqa: BLE001
        return f"Face profiles failed: {e}"
