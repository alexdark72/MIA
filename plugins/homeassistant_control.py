"""
Plugin — Home Assistant (smart home control).

Control any device Home Assistant already knows: lights, switches, fans,
covers, climate, media players, scenes, scripts, locks. MIA maps what the user
says, in any language, onto `action` / `target`; there is no keyword matching
here. Return lines are English and MIA re-speaks them in the user's language.

SETUP (plugin settings, no code to edit)
    Home Assistant address   e.g. http://homeassistant.local:8123
    Access token             Home Assistant -> your profile (bottom of the page)
                             -> Security -> Long-lived access tokens -> Create.
    Then press CONNECT & TEST.

THE TOKEN IS A KEY TO THE HOUSE, SO
    * it is stored protected (core/secretstore: DPAPI on Windows, AES-GCM with
      the operating system's key elsewhere), not as plain text. The settings
      field is plain when typed and is protected the first time the plugin
      uses it;
    * it is only ever sent to the address entered above, and never logged;
    * locks, alarm panels and garage/door/gate covers need an on-screen CONFIRM
      (core/confirm), a button the model cannot press. Switch that off in the
      settings only if you accept the risk.

DEVICES ARE FOUND BY NAME
    "turn on the living room light" -> the entity whose friendly name matches.
    If two match, MIA gets the candidates and asks which one.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Optional

from memory.config_manager import get_assistant_name, get_plugin_config, save_plugin_config

_NS = "homeassistant"
_TIMEOUT = 8.0

# Domains MIA may switch on/off/toggle.
_SWITCHABLE = {"light", "switch", "fan", "input_boolean", "media_player", "humidifier", "siren"}
# Domains that always need an on-screen confirmation (when the setting is on).
_SENSITIVE_DOMAINS = {"lock", "alarm_control_panel"}
_SENSITIVE_COVER_CLASSES = {"garage", "gate", "door"}

PLUGIN = {
    "name": "homeassistant_control",
    "description": (
        "Control the user's smart home through Home Assistant: turn lights, switches, fans and "
        "media players on or off, set light brightness or colour, open or close covers and blinds, "
        "set a thermostat temperature, run a scene or script, lock or unlock doors, and read the "
        "state of any device or sensor (temperature, is the door open...). Pass the device by the "
        "name the user said in 'target'. Use action 'list' to see which devices exist."
    ),
    "brief": (
        "Smart home (Home Assistant): on/off, brightness, colour, covers, thermostat, scenes, "
        "scripts, locks, and the state of any device."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "'turn_on', 'turn_off', 'toggle', 'brightness' (1-100 in 'value'), "
                    "'color' (colour name in English in 'value'), 'open', 'close', "
                    "'set_temperature' (degrees in 'value'), 'scene' or 'script' (target = its name), "
                    "'lock', 'unlock', 'state' (read a device), 'list' (find devices; optional "
                    "'target' filters by name or domain such as 'light')."
                ),
                "enum": [
                    "turn_on", "turn_off", "toggle", "brightness", "color", "open", "close",
                    "set_temperature", "scene", "script", "lock", "unlock", "state", "list",
                ],
            },
            "target": {
                "type": "STRING",
                "description": "Device name as the user said it (e.g. 'living room light') or an entity_id.",
            },
            "value": {
                "type": "STRING",
                "description": "Brightness 1-100, a colour name, or a temperature, depending on the action.",
            },
        },
        "required": ["action"],
    },
}

PLUGIN_SETTINGS = {
    "namespace": _NS,
    "title": "🏠  HOME ASSISTANT",
    "fields": [
        {"key": "base_url", "label": "Home Assistant address", "type": "text",
         "placeholder": "http://homeassistant.local:8123"},
        {"key": "token", "label": "Long-lived access token", "type": "password",
         "placeholder": "Home Assistant → your profile → Security → Long-lived access tokens"},
        {"key": "verify_tls", "label": "Verify HTTPS certificate (turn off only for a self-signed one)",
         "type": "toggle", "default": True},
        {"key": "confirm_sensitive",
         "label": "Ask for on-screen confirmation for locks, alarms and garage/door covers",
         "type": "toggle", "default": True},
    ],
    "action": {"label": "CONNECT & TEST", "run": lambda values: _test_connection(values or {})},
}


# ── configuration ────────────────────────────────────────────────────────────
class HAError(RuntimeError):
    """A problem with a plain-language message that is safe to read aloud."""


def normalize_url(raw: str) -> str:
    """'homeassistant.local:8123/' -> 'http://homeassistant.local:8123'."""
    url = (raw or "").strip().rstrip("/")
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    if url.endswith("/api"):
        url = url[:-4]
    return url.rstrip("/")


def _truthy(v: Any, default: bool = True) -> bool:
    if v is None or v == "":
        return default
    return str(v).strip().lower() not in ("0", "false", "no", "off")


def _protect(token: str) -> str:
    try:
        from core import secretstore

        return secretstore.protect(token, _NS + ":token")
    except Exception:
        return token  # keep working even when no key store is available


def _reveal(stored: str) -> str:
    try:
        from core import secretstore

        return secretstore.reveal(stored, _NS + ":token")
    except Exception:
        return stored


def _is_protected(stored: str) -> bool:
    return stored.startswith(("dpapi1:", "aead1:"))


def _settings(values: Optional[dict] = None) -> dict:
    """The effective settings. A freshly typed token is protected on the spot."""
    vals = dict(values) if values is not None else get_plugin_config(_NS)
    stored = str(vals.get("token") or "").strip()
    token = stored
    if stored:
        if _is_protected(stored):
            token = _reveal(stored)
        elif values is None:
            protected = _protect(stored)
            if protected != stored:
                try:
                    save_plugin_config(_NS, {"token": protected})
                except Exception:
                    pass
    return {
        "base_url": normalize_url(str(vals.get("base_url") or "")),
        "token": token,
        "token_unreadable": bool(stored) and not token,
        "verify_tls": _truthy(vals.get("verify_tls"), True),
        "confirm_sensitive": _truthy(vals.get("confirm_sensitive"), True),
    }


def _require(cfg: dict) -> None:
    if not cfg["base_url"] or not cfg["token"]:
        if cfg.get("token_unreadable"):
            raise HAError("The saved Home Assistant token cannot be opened on this computer. "
                          "Open the plugin settings and enter it again.")
        raise HAError("Home Assistant isn't set up yet. Open the plugin settings, enter its address "
                      "and a long-lived access token, then press Connect & Test.")


# ── HTTP ─────────────────────────────────────────────────────────────────────
def _call(method: str, path: str, cfg: dict, json_body: Optional[dict] = None):
    """One request to Home Assistant. Raises HAError with a readable message."""
    import httpx

    url = f"{cfg['base_url']}{path}"
    try:
        r = httpx.request(
            method, url,
            headers={"Authorization": f"Bearer {cfg['token']}", "Content-Type": "application/json"},
            json=json_body, timeout=_TIMEOUT, verify=cfg["verify_tls"],
        )
    except httpx.ConnectError:
        raise HAError(f"I can't reach Home Assistant at {cfg['base_url']}. Is it on, and is the address right?")
    except httpx.TimeoutException:
        raise HAError("Home Assistant took too long to answer.")
    except httpx.HTTPError as e:
        raise HAError(f"The connection to Home Assistant failed: {type(e).__name__}.")
    if r.status_code == 401:
        raise HAError("Home Assistant rejected the access token. Create a new long-lived token and enter it again.")
    if r.status_code == 404:
        raise HAError("Home Assistant doesn't know that device or service.")
    if r.status_code >= 400:
        raise HAError(f"Home Assistant returned an error ({r.status_code}).")
    try:
        return r.json()
    except ValueError:
        return None


def _states(cfg: dict) -> list[dict]:
    data = _call("GET", "/api/states", cfg)
    return data if isinstance(data, list) else []


def _service(domain: str, service: str, cfg: dict, data: dict) -> None:
    _call("POST", f"/api/services/{domain}/{service}", cfg, data)


# ── finding a device by what the user called it ──────────────────────────────
def _fold(text: str) -> str:
    """Lowercase, accents removed, punctuation to spaces: 'Luce Salòtto!' -> 'luce salotto'."""
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).casefold()
    return " ".join("".join(c if c.isalnum() else " " for c in t).split())


def _name(state: dict) -> str:
    return str((state.get("attributes") or {}).get("friendly_name") or state.get("entity_id", ""))


def find_entities(states: list[dict], query: str, domains: Optional[set] = None) -> list[dict]:
    """Best matches first. An exact entity_id or exact friendly name wins outright;
    otherwise every word of the query must appear in the name or entity_id."""
    q = (query or "").strip()
    pool = [s for s in states if not domains or s.get("entity_id", "").split(".")[0] in domains]
    for s in pool:
        if s.get("entity_id", "").lower() == q.lower():
            return [s]
    fq = _fold(q)
    if not fq:
        return []
    exact = [s for s in pool if _fold(_name(s)) == fq]
    if exact:
        return exact
    words = fq.split()
    hits = []
    for s in pool:
        hay = _fold(_name(s) + " " + s.get("entity_id", "").replace("_", " ").replace(".", " "))
        if all(w in hay.split() or w in hay for w in words):
            hits.append(s)
    return hits


def _pick(states: list[dict], target: str, domains: Optional[set] = None) -> dict:
    if not (target or "").strip():
        raise HAError("Which device? Tell me its name.")
    hits = find_entities(states, target, domains)
    if not hits:
        raise HAError(f"I couldn't find a device called '{target}' in Home Assistant.")
    if len(hits) > 1:
        names = ", ".join(_name(s) for s in hits[:6])
        raise HAError(f"More than one device matches '{target}': {names}. Which one do you mean?")
    return hits[0]


# ── actions ──────────────────────────────────────────────────────────────────
def _domain(entity_id: str) -> str:
    return entity_id.split(".", 1)[0]


def _is_sensitive(state: dict, action: str) -> bool:
    eid = state["entity_id"]
    dom = _domain(eid)
    if dom in _SENSITIVE_DOMAINS:
        return True
    if dom == "cover" and action in ("open", "turn_on"):
        cls = str((state.get("attributes") or {}).get("device_class") or "").lower()
        return cls in _SENSITIVE_COVER_CLASSES
    return False


def _describe(state: dict) -> str:
    attrs = state.get("attributes") or {}
    unit = attrs.get("unit_of_measurement") or ""
    value = f"{state.get('state')}{(' ' + unit) if unit else ''}"
    extra = ""
    if _domain(state["entity_id"]) == "light" and state.get("state") == "on" and attrs.get("brightness") is not None:
        extra = f" at {round(int(attrs['brightness']) * 100 / 255)}% brightness"
    if _domain(state["entity_id"]) == "climate" and attrs.get("temperature") is not None:
        extra = f", set to {attrs['temperature']}"
    return f"{_name(state)} is {value}{extra}."


def _list(states: list[dict], target: str) -> str:
    t = (target or "").strip()
    if t:
        by_domain = [s for s in states if _domain(s["entity_id"]) == t.lower()]
        found = by_domain or find_entities(states, t)
    else:
        found = [s for s in states if _domain(s["entity_id"]) in (_SWITCHABLE | {"cover", "climate", "scene", "script", "lock"})]
    if not found:
        return "I found no matching devices."
    lines = [f"{_name(s)} ({_domain(s['entity_id'])}): {s.get('state')}" for s in found[:25]]
    more = f" (+{len(found) - 25} more)" if len(found) > 25 else ""
    return "Devices:\n" + "\n".join(lines) + more


def _do(action: str, state: dict, value: str, cfg: dict) -> str:
    eid, dom, name = state["entity_id"], _domain(state["entity_id"]), _name(state)
    if action in ("turn_on", "turn_off", "toggle"):
        if dom == "cover":
            svc = {"turn_on": "open_cover", "turn_off": "close_cover", "toggle": "toggle"}[action]
            _service("cover", svc, cfg, {"entity_id": eid})
        elif dom in _SWITCHABLE or dom in ("scene", "script"):
            svc = {"turn_on": "turn_on", "turn_off": "turn_off", "toggle": "toggle"}[action]
            _service(dom, svc, cfg, {"entity_id": eid})
        else:
            raise HAError(f"I can't switch {name} on or off.")
        return {"turn_on": f"{name} is on.", "turn_off": f"{name} is off.", "toggle": f"{name} toggled."}[action]
    if action == "brightness":
        if dom != "light":
            raise HAError(f"{name} isn't a light, so it has no brightness.")
        try:
            pct = int(float(value))
        except (TypeError, ValueError):
            raise HAError("What brightness would you like, from 1 to 100 percent?")
        pct = max(1, min(100, pct))
        _service("light", "turn_on", cfg, {"entity_id": eid, "brightness_pct": pct})
        return f"{name} is at {pct}%."
    if action == "color":
        if dom != "light":
            raise HAError(f"{name} isn't a light, so it has no colour.")
        if not (value or "").strip():
            raise HAError("Which colour?")
        _service("light", "turn_on", cfg, {"entity_id": eid, "color_name": value.strip().lower()})
        return f"{name} is now {value.strip().lower()}."
    if action in ("open", "close"):
        if dom != "cover":
            raise HAError(f"{name} can't be opened or closed.")
        _service("cover", "open_cover" if action == "open" else "close_cover", cfg, {"entity_id": eid})
        return f"{name} is {'opening' if action == 'open' else 'closing'}."
    if action == "set_temperature":
        if dom != "climate":
            raise HAError(f"{name} isn't a thermostat.")
        try:
            temp = float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            raise HAError("What temperature would you like?")
        _service("climate", "set_temperature", cfg, {"entity_id": eid, "temperature": temp})
        return f"{name} is set to {temp:g}."
    if action in ("scene", "script"):
        if dom != action:
            raise HAError(f"{name} isn't a {action}.")
        _service(dom, "turn_on", cfg, {"entity_id": eid})
        return f"{'Scene' if action == 'scene' else 'Script'} {name} started."
    if action in ("lock", "unlock"):
        if dom != "lock":
            raise HAError(f"{name} isn't a lock.")
        _service("lock", action, cfg, {"entity_id": eid})
        return f"{name} is {'locked' if action == 'lock' else 'unlocked'}."
    raise HAError(f"I don't know the home action '{action}'.")


_DOMAIN_FOR = {
    "brightness": {"light"}, "color": {"light"}, "open": {"cover"}, "close": {"cover"},
    "set_temperature": {"climate"}, "scene": {"scene"}, "script": {"script"},
    "lock": {"lock"}, "unlock": {"lock"},
}


def _confirm(state: dict, action: str, value: str, cfg: dict) -> str:
    """Hand a sensitive action to the on-screen gate. Returns the sentence the
    model should speak: it must ask the user, and nothing has happened yet."""
    from core import confirm

    name = _name(state)
    return confirm.request(
        key=f"ha:{action}:{state['entity_id']}",
        title=f"{action.replace('_', ' ')} {name}",
        detail=f"Home Assistant: {action} {state['entity_id']}",
        run=lambda: _safe_do(action, state, value, cfg),
    )


def _safe_do(action: str, state: dict, value: str, cfg: dict) -> str:
    try:
        return _do(action, state, value, cfg)
    except HAError as e:
        return str(e)
    except Exception as e:
        return f"The home command failed: {type(e).__name__}."


# ── test button ──────────────────────────────────────────────────────────────
def _test_connection(values: dict):
    """Called by CONNECT & TEST with what is currently typed in the fields."""
    cfg = _settings(values)
    try:
        _require(cfg)
        info = _call("GET", "/api/config", cfg) or {}
        count = len(_states(cfg))
    except HAError as e:
        return False, str(e)
    place = info.get("location_name") or "Home Assistant"
    version = info.get("version") or "?"
    # Protect the token as soon as it is known to work.
    raw = str((values or {}).get("token") or "").strip()
    if raw and not _is_protected(raw):
        try:
            save_plugin_config(_NS, {"token": _protect(raw)})
        except Exception:
            pass
    return True, f"Connected to {place} (version {version}), {count} entities."


# ── entry point ──────────────────────────────────────────────────────────────
def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "").strip().lower()
    target = str(parameters.get("target") or "").strip()
    value = str(parameters.get("value") or "").strip()
    if not action:
        return "What should I do in the house?"
    try:
        cfg = _settings()
        _require(cfg)
        states = _states(cfg)
        if action == "list":
            result = _list(states, target)
        else:
            state = _pick(states, target, _DOMAIN_FOR.get(action))
            if action == "state":
                result = _describe(state)
            elif cfg["confirm_sensitive"] and _is_sensitive(state, action):
                return _confirm(state, action, value, cfg)
            else:
                result = _do(action, state, value, cfg)
    except HAError as e:
        return str(e)
    except Exception as e:
        return f"Sorry, I couldn't reach the house: {type(e).__name__}."

    if player:
        try:
            player.write_log(f"{get_assistant_name()}: {result}")
        except Exception:
            pass
    return result
