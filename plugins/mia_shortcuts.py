"""
Plugin — desktop shortcut and remote-control QR code, on request.

"Metti MIA sul desktop" / "crea un collegamento" -> shortcut that starts MIA
directly (no console window). "Fammi un QR code per controllarti dal telefono" ->
the remote-control panel with a QR code, a one-time key and a countdown.

Both actions run on the window's own thread (via the UI's thread-safe requests);
this tool only asks. The QR code carries a temporary link and key that expire.
"""

PLUGIN = {
    "name": "mia_shortcuts",
    "description": (
        "Two things on request. action 'desktop_shortcut': create a shortcut on the user's desktop "
        "that starts MIA directly. action 'remote_qr': show a QR code (with a temporary key) the "
        "user scans with their phone to control MIA remotely. Use for requests like 'put MIA on my "
        "desktop', 'create a shortcut', 'make a QR code for remote control', 'let me control you "
        "from my phone'."
    ),
    "brief": "Create a desktop shortcut for MIA, or show a QR code for remote control from a phone.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "'desktop_shortcut' or 'remote_qr'",
                "enum": ["desktop_shortcut", "remote_qr"],
            },
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = str((parameters or {}).get("action") or "").strip().lower()
    try:
        if player is None:
            return "The window is not available right now."
        if action == "desktop_shortcut":
            player.request_desktop_shortcut()
            return "Done: I created the MIA shortcut on the desktop. Double-click it to start me."
        if action == "remote_qr":
            player.request_remote_qr()
            return ("The QR code for remote control is on screen. Scan it with the phone; "
                    "it expires in ten minutes and a new one can be generated any time.")
        return "Say whether you want the desktop shortcut or the remote-control QR code."
    except Exception as e:
        return f"I could not do that: {e}"
