"""Play music files on the computer through MIA's audio player window."""

from __future__ import annotations

from pathlib import Path

from core import audio_library as lib


def _paths_for(source: str) -> tuple[list[str], str]:
    """(files, label) for a file path, a folder, or words to search for."""
    raw = (source or "").strip().strip('"')
    if not raw:
        return [], ""
    p = Path(raw).expanduser()
    if p.is_file():
        return ([str(p)] if lib.is_audio(p) else []), p.name
    if p.is_dir():
        return lib.scan_folder(p), p.name
    # a shortcut name used by people: "musica", "music"
    if raw.lower() in ("musica", "music", "la musica", "my music"):
        music = Path.home() / "Music"
        if music.is_dir():
            return lib.scan_folder(music), "Music"
    return lib.find_tracks(raw), raw


def audio_player(parameters: dict = None, response=None, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = (params.get("action") or "play").strip().lower()
    source = (params.get("source") or "").strip()

    if player is None or not hasattr(player, "audio_player_command"):
        return "The audio player is not available right now."

    if action == "status":
        from gui.app.audio_player import STATE
        if STATE["title"]:
            return f"{'Playing' if STATE['playing'] else 'Paused'}: {STATE['title']} ({STATE['count']} tracks)"
        return "Nothing is loaded in the audio player."

    if action in ("play", "open", "add"):
        if not source:
            if action == "open":
                player.audio_player_command("show", None)
                return "Audio player opened."
            player.audio_player_command("resume", None)
            return "Resumed."
        files, label = _paths_for(source)
        if not files:
            return f"I found no audio files for '{source}'. Give a file, a folder, or part of a song name."
        player.audio_player_command("load", {"files": files, "append": action == "add",
                                             "shuffle": bool(params.get("shuffle"))})
        more = f" and {len(files) - 1} more" if len(files) > 1 else ""
        return f"Playing {lib.title_of(files[0])}{more}." if action != "add" else f"Added {len(files)} track(s)."

    simple = {"pause": "pause", "resume": "resume", "stop": "stop", "next": "next",
              "previous": "previous", "prev": "previous", "close": "close", "show": "show"}
    if action in simple:
        player.audio_player_command(simple[action], None)
        return {"pause": "Paused.", "resume": "Resumed.", "stop": "Stopped.", "next": "Next track.",
                "previous": "Previous track.", "prev": "Previous track.", "close": "Player closed.",
                "show": "Audio player opened."}[action]

    if action == "volume":
        try:
            level = int(params.get("volume"))
        except (TypeError, ValueError):
            return "Tell me the volume as a number from 0 to 100."
        player.audio_player_command("volume", {"percent": level})
        return f"Music volume set to {max(0, min(100, level))}%."

    if action == "shuffle":
        player.audio_player_command("shuffle", {"on": params.get("shuffle", True) not in (False, "false", "off")})
        return "Shuffle updated."

    return f"Unknown audio_player action: '{action}'."


TOOL = {
    "name": "audio_player",
    "description": (
        "Plays MUSIC / AUDIO FILES stored on the computer in MIA's own player window: 'metti un po' di "
        "musica', 'riproduci Bohemian Rhapsody', 'suona la cartella Musica', 'pausa', 'prossima canzone', "
        "'canzone precedente', 'alza il volume della musica', 'riproduci casualmente'. source = a file "
        "path, a folder, or words from the song/artist name (searched in Music, Downloads and Desktop). "
        "Not for videos (video_player) and not for YouTube."
    ),
    "brief": "Plays local audio files: play/pause/next/previous/volume/shuffle.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "play (default) | pause | resume | stop | next | previous | volume | shuffle | add | open | close | status",
                "enum": ["play", "pause", "resume", "stop", "next", "previous", "volume", "shuffle",
                         "add", "open", "close", "status"],
            },
            "source": {"type": "STRING", "description": "File, folder, or words from the song/artist name."},
            "volume": {"type": "INTEGER", "description": "0-100, for action=volume"},
            "shuffle": {"type": "BOOLEAN", "description": "Play in random order"},
        },
        "required": ["action"],
    },
    "handler": audio_player,
}
