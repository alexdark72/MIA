"""MIA's voice: one catalogue over Gemini Live, Edge neural and system voices
(including "Jarvia", the female system voice), and one place that applies a choice."""

from __future__ import annotations

import importlib

from core import voice_fx
from memory import config_manager as cm

_EDGE_FEMALE = ("Elsa", "Isabella", "Aria", "Jenny", "Sonia", "Elvira", "Denise", "Katja",
                "Francisca", "Svetlana", "Emel", "Madina")


def _edge_label(v: str) -> str:
    short = v.split("-")[-1].replace("Neural", "")
    gender = "femminile" if short in _EDGE_FEMALE else "maschile"
    return f"{short} ({v.split('-')[0]}-{v.split('-')[1]}) · {gender} · Edge"


def catalog(include_system: bool = True) -> list[dict]:
    """Every selectable voice: {id, label, engine, voice}."""
    out = [{"id": REGINA_ID, "label": "Regina Rossa · fredda e calma · profilo", "engine": "profile",
            "voice": "regina_rossa"}]
    out += [{"id": f"gemini:{n}", "label": cm.voice_label(n) + " · Gemini Live",
            "engine": "gemini", "voice": n} for n in cm.AVAILABLE_VOICES]
    try:
        edge = importlib.import_module("providers.tts_edge")
        out += [{"id": f"edge:{v}", "label": _edge_label(v), "engine": "tts_edge", "voice": v}
                for v in edge.VOICES]
    except Exception:
        pass
    if include_system:
        try:
            sysmod = importlib.import_module("providers.tts_system")
            out.append({"id": "system:Jarvia", "label": "Jarvia · femminile · voce di sistema",
                        "engine": "tts_system", "voice": sysmod.JARVIA})
            for n in sysmod.list_voices():
                out.append({"id": f"system:{n}", "label": f"{n} · voce di sistema",
                            "engine": "tts_system", "voice": n})
        except Exception:
            pass
    return out


# "Regina Rossa": calm, cold, unhurried. Slow delivery on a clear female
# voice plus a little room reverb. The reverb is applied by the player, so it
# also works on Gemini Live voices.
REGINA_ID = "profile:regina_rossa"
REGINA = {"edge": "it-IT-ElsaNeural", "edge_speed": 0.82, "system": "Jarvia", "system_rate": -3, "reverb": 35}


def current() -> str:
    """Id of the voice MIA uses now."""
    cfg = cm.load_api_keys()
    chosen = str(cfg.get("voice_choice") or "")
    if chosen:
        return chosen
    return f"gemini:{cm.get_voice()}"


def apply(choice_id: str) -> tuple[bool, str]:
    """Persist a choice. Gemini voices change the live voice; the others set the
    pipeline's TTS provider and voice (used in pipeline/offline mode)."""
    kind, _, voice = (choice_id or "").partition(":")
    if choice_id == REGINA_ID:
        for env in ("online", "offline"):
            cm.save_providers(
                pipelines={env: {"tts": "edge_tts"}},
                creds={"edge_tts": {"voice": REGINA["edge"], "speed": str(REGINA["edge_speed"])},
                       "system_tts": {"voice": REGINA["system"], "rate": str(REGINA["system_rate"])}},
                environment=env,
            )
        cm.save_voice("Kore")
        cm._patch_config(voice_choice=choice_id)
        voice_fx.set_percent(REGINA["reverb"])
        return True, ("Profilo Regina Rossa impostato, con riverbero al "
                      f"{REGINA['reverb']}%. Regola il riverbero qui sotto.")
    if kind == "gemini" and voice in cm.AVAILABLE_VOICES:
        cm.save_voice(voice)
        cm._patch_config(voice_choice=choice_id)
        return True, f"Voce {voice} impostata (sessione Gemini Live)."
    pid = {"edge": "edge_tts", "system": "system_tts"}.get(kind)
    if not pid or not voice:
        return False, "Voce sconosciuta."
    for env in ("online", "offline"):
        cm.save_providers(pipelines={env: {"tts": pid}}, creds={pid: {"voice": voice}}, environment=env)
    cm._patch_config(voice_choice=choice_id)
    return True, "Voce impostata. Si sente in modalità pipeline/offline (con Gemini Live resta la voce Gemini)."
