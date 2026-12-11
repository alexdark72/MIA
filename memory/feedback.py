"""
MIA learns what the person asks of her: standing preferences and corrections.

"Da ora in poi rispondimi in modo breve", "non chiamarmi signore", "preferisco il
caffè senza zucchero", "from now on ...": sentences like these are saved as RULES
in the `corrections` memory category. Rules ride in every system prompt (see
memory_manager.format_memory_for_prompt), so she follows them in later sessions.

No model weights are touched. What changes is what MIA is told about the person.

DETECTION IS DELIBERATELY CAUTIOUS
    Only explicit, standing statements are saved automatically (a closed list of
    Italian and English patterns). A wrong guess would put a wrong rule into every
    prompt, so anything ambiguous is left to the model, which can call the
    `teach_rule` tool when it is sure. Every learned rule is shown in the log and in
    the Memory panel, and can be forgotten.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Optional

CATEGORY = "corrections"
MAX_RULES = 30
_MIN_WORDS, _MAX_CHARS = 3, 200

# (pattern, kind). The captured group 0 is the whole sentence, kept as the rule.
_PATTERNS = [
    r"\b(?:da ora in poi|d'ora in poi|dora in poi|da adesso in poi|in futuro)\b",
    r"\bricordati (?:che|di|sempre)\b",
    r"\b(?:non|mai) (?:farlo|farlo|dirlo|dirmelo|chiamarmi|chiamarmi|usare|usarlo|scrivere)\b",
    r"\bnon (?:chiamarmi|rispondermi|parlarmi|ripeterti|ripetermi)\b",
    r"\bsmetti di\b",
    r"\bchiamami\b",
    r"\b(?:preferisco|mi piace di più|odio|detesto)\b",
    r"\bfrom now on\b",
    r"\bremember (?:that|to) (?:always|never)\b",
    r"\b(?:always|never) (?:call|answer|reply|speak|use|say|write)\b",
    r"\bstop (?:calling|saying|using|doing)\b",
    r"\bi (?:prefer|hate|dislike)\b",
    r"\bdon'?t (?:call me|ever|use|say)\b",
]
_RX = [re.compile(p, re.I) for p in _PATTERNS]
# Questions and conditionals are not standing rules.
_NOT_RULE = re.compile(r"(\?|\bse\b|\bif\b|\bsecondo te\b|\bcosa preferisci\b|\bwhat do you prefer\b)", re.I)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def looks_like_rule(text: str) -> bool:
    t = _norm(text)
    if not t or len(t) > _MAX_CHARS or len(t.split()) < _MIN_WORDS:
        return False
    if _NOT_RULE.search(t):
        return False
    return any(rx.search(t) for rx in _RX)


def _key(rule: str) -> str:
    base = unicodedata.normalize("NFKD", rule.lower()).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", base)[:5]
    return "_".join(words)[:40] + "_" + hashlib.sha1(base.encode()).hexdigest()[:6]


def learn(rule: str) -> Optional[str]:
    """Save one rule; returns the stored text, or None when it was not saved."""
    rule = _norm(rule).rstrip(".")
    if len(rule) < 8 or len(rule) > _MAX_CHARS:
        return None
    from memory import memory_manager as mm

    memory = mm.load_memory()
    existing = memory.get(CATEGORY, {}) or {}
    key = _key(rule)
    if key in existing:
        return rule  # already known; nothing to add
    if len(existing) >= MAX_RULES:  # drop the oldest rules
        by_age = sorted(existing.items(), key=lambda kv: (kv[1].get("updated", "") if isinstance(kv[1], dict) else ""))
        for old_key, _ in by_age[: len(existing) - MAX_RULES + 1]:
            mm.forget(old_key, CATEGORY)
    mm.update_memory({CATEGORY: {key: {"value": rule}}})
    return rule


def observe_user_line(text: str, say=None) -> Optional[str]:
    """Called for every sentence the person says or types. Cheap when nothing matches."""
    try:
        line = (text or "").strip()
        if line.lower().startswith("you:"):
            line = line[4:].strip()
        if not looks_like_rule(line):
            return None
        stored = learn(line)
        if stored and say:
            say(f"SYS: Ho imparato: {stored}")
        return stored
    except Exception:
        return None


def rules() -> list[str]:
    from memory import memory_manager as mm

    return mm._taught_rules(mm.load_memory())
