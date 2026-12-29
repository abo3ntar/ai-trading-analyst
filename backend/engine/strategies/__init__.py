"""Strategy registry: the strategies this app actually knows.

The rulebook lives in `docs/strategies/`. This module is the only place the rest
of the app learns which strategies exist, what they are called in Arabic and
English, and which engine modules each one switches on.

The language model picks a name; this module decides whether that name exists.
An unknown name is answered honestly, with the closest strategy the app does
have, and never quietly swapped for one of ours.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

STRATEGIES: Dict[str, Dict[str, Any]] = {
    "ict": {
        "key": "ict",
        "name_ar": "ICT",
        "name_en": "Inner Circle Trader",
        "aliases": ["ict", "inner circle", "آي سي تي", "اي سي تي", "أي سي تي",
                    "انر سيركل", "inner circle trader"],
        "doc": "docs/strategies/ict.md",
        "modules": ["structure", "orderblocks", "fvg", "liquidity", "ranges", "sessions", "volume"],
    },
    "smc": {
        "key": "smc",
        "name_ar": "SMC",
        "name_en": "Smart Money Concepts",
        "aliases": ["smc", "smart money", "سمارت موني", "سمارت مني", "الموني الذكي",
                    "smart money concepts"],
        "doc": "docs/strategies/smc.md",
        "modules": ["structure", "orderblocks", "liquidity", "ranges", "volume"],
    },
    "crt": {
        "key": "crt",
        "name_ar": "CRT",
        "name_en": "Candle Range Theory",
        "aliases": ["crt", "candle range", "كاندل رينج", "كاندل رانج", "رينج الشمعة",
                    "نظرية الرينج", "candle range theory"],
        "doc": "docs/strategies/crt.md",
        "modules": ["structure", "orderblocks", "liquidity", "ranges", "volume"],
    },
}

# the fourth strategy he named is not spelled clearly enough to build; it stays a
# reserved slot so it can be added without touching anything else
RESERVED_SLOT = {"key": "reserved", "note_ar": "استراتيجية رابعة لسه مش متأكدين من اسمها"}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def detect(message: str) -> Optional[Dict[str, Any]]:
    """Which strategy did he name, if any? Longest alias wins."""
    text = _norm(message)
    best: Optional[Dict[str, Any]] = None
    best_len = 0
    for st in STRATEGIES.values():
        for alias in st["aliases"]:
            a = _norm(alias)
            if a and a in text and len(a) > best_len:
                best, best_len = st, len(a)
    return best


def resolve(name: str) -> Dict[str, Any]:
    """Resolve a name the model returned.

    Returns `{"known": bool, "strategy": <dict|None>, "closest": <dict|None>}`.
    A known name resolves to itself; an unknown one resolves to the closest of
    ours so the reply can offer it without pretending it was understood.
    """
    wanted = _norm(name)
    if not wanted:
        return {"known": False, "strategy": None, "closest": None, "asked": name}
    for st in STRATEGIES.values():
        if wanted == _norm(st["name_ar"]) or wanted == _norm(st["name_en"]) or wanted == st["key"]:
            return {"known": True, "strategy": st, "closest": None, "asked": name}
        if any(wanted == _norm(a) for a in st["aliases"]):
            return {"known": True, "strategy": st, "closest": None, "asked": name}
    # unknown: offer the closest by word overlap, else the default read
    words = set(wanted.split())
    scored: List[tuple] = []
    for st in STRATEGIES.values():
        vocab = set()
        for a in st["aliases"] + [st["name_ar"], st["name_en"]]:
            vocab.update(_norm(a).split())
        scored.append((len(words & vocab), st))
    scored.sort(key=lambda x: x[0], reverse=True)
    closest = scored[0][1] if scored and scored[0][0] > 0 else STRATEGIES["ict"]
    return {"known": False, "strategy": None, "closest": closest, "asked": name}


def unknown_reply(res: Dict[str, Any]) -> str:
    """What he reads when he names a strategy we do not have."""
    asked = res.get("asked") or "الاستراتيجية دي"
    close = (res.get("closest") or STRATEGIES["ict"])
    return ("مش عندي استراتيجية اسمها «%s» — مش هزعم إني فاهمها. اللي عندي دلوقتي: "
            "ICT وSMC وCRT، وأقرب واحدة لطلبك هي %s. تحب أحلل بيها؟"
            % (asked, close["name_ar"]))


def list_names() -> List[str]:
    return [st["name_ar"] for st in STRATEGIES.values()]

def detect_unknown(message: str) -> Optional[str]:
    """A strategy he names that we do not have, read from his own words.

    Two shapes: «استراتيجية <name>» and a standalone Latin acronym of 3 to 6
    letters. A known alias returns None, because that one is handled properly.
    """
    text = message or ""
    known = detect(text)
    m = re.search(r"(?:استراتيجية|استراتيجيه|باستراتيجية)\s+([^\s،,.]+)", text)
    if m and not known:
        return m.group(1).strip()
    for token in re.findall(r"\b[A-Za-z]{3,6}\b", text):
        up = token.upper()
        if up in ("CRT", "SMC", "ICT"):
            continue
        if re.search(r"\b" + re.escape(up) + r"\b", text) and token.isupper():
            if not any(up == a.upper() for st in STRATEGIES.values() for a in st["aliases"]):
                return up
    return None
