"""Free-model intent layer: Gemini -> Groq -> OpenRouter free, then the rule parser.

Every provider is optional. A provider without a key in the environment is
skipped instantly, so an unconfigured deployment behaves exactly like the
rule parser alone. Each provider has a daily request cap kept on disk; when a
cap is hit or a call fails or times out, the next provider is tried in the
same request. Whatever comes back must pass strict schema validation before it
is allowed to steer the engine; anything else is thrown away.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

DATA_DIR = os.environ.get("DATA_DIR", "/tmp/ai-trading-analyst")
USAGE_FILE = os.path.join(DATA_DIR, "intent_usage.json")
TIMEOUT = float(os.environ.get("INTENT_TIMEOUT", "12"))

ACTIONS = {"analyze", "compare", "signal", "explain", "show_module", "clear", "hide", "switch"}
FRAMES = {"1m", "5m", "15m", "30m", "1h", "4h", "1d", "1wk"}
MODULES = {"structure", "orderblocks", "fvg", "liquidity", "ranges", "sessions", "sr", "levels", "indicators"}

# daily request caps per provider: free tiers are generous but finite, and a
# cap that is stated is better than a provider error the user cannot read
CAPS = {"gemini": 200, "groq": 500, "openrouter": 50}

SYSTEM = (
    "You turn a trader's Arabic sentence into a JSON order for a chart engine. "
    "Reply with JSON only, no prose, no markdown. Schema: "
    '{"action":"analyze|compare|signal|explain|show_module|clear|hide|switch",'
    '"symbol":"XAUUSD|XAGUSD|BTCUSD|ETHUSD|US30|NAS100|EURUSD|GBPUSD|USDJPY",'
    '"frames":["1m","5m","15m","30m","1h","4h","1d","1wk"],'
    '"modules":["structure","orderblocks","fvg","liquidity","ranges","sessions","sr","levels","indicators"],'
    '"understood_ar":"one short Arabic line saying what you understood"}. '
    "Use only these values. If the user asks to compare timeframes use action compare. "
    "If they ask for a trade plan or whether to buy or sell use signal. "
    "If they ask why something is drawn use explain. "
    "Keep frames and modules empty when the sentence does not mention them. "
    "Map the Arabic names people actually use: الذهب/الدهب/ذهب -> XAUUSD, "
    "الفضة/فضة -> XAGUSD, البتكوين/بيتكوين/بتكوين/العملة الرقمية -> BTCUSD, "
    "الإيثيريوم/ايثريوم/الايثيريوم -> ETHUSD, الداو/داو جونز -> US30, "
    "الناسداك/ناسداك/التكنولوجيا -> NAS100, اليورو -> EURUSD, "
    "الجنيه/الكيبل/الباوند -> GBPUSD, الين/دولار ين -> USDJPY. "
    "If the sentence names no instrument at all, leave symbol empty - never guess one. "
    "understood_ar is one plain Arabic line with no prefix such as فهمت."
)


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _usage() -> Dict[str, Any]:
    try:
        with open(USAGE_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        data = {}
    if data.get("date") != _today():
        data = {"date": _today(), "counts": {}}
    data.setdefault("counts", {})
    return data


def _bump(provider: str) -> None:
    data = _usage()
    data["counts"][provider] = int(data["counts"].get(provider, 0)) + 1
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = USAGE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, USAGE_FILE)
    except Exception:
        pass


def _left(provider: str) -> int:
    return CAPS.get(provider, 0) - int(_usage()["counts"].get(provider, 0))


def status() -> Dict[str, Any]:
    out = {}
    for name in ("gemini", "groq", "openrouter"):
        out[name] = {
            "configured": bool(os.environ.get(_ENV[name])),
            "used_today": int(_usage()["counts"].get(name, 0)),
            "daily_cap": CAPS[name],
        }
    return {"providers": out, "timeout_seconds": TIMEOUT}


_ENV = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY"}


def _post(url: str, payload: Dict[str, Any], headers: Dict[str, str]) -> Dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in headers.items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _ask_gemini(message: str, key: str) -> str:
    # the model name has to come from the API, not from memory: Google retires
    # old ones and answers a retired name with 404 "no longer available"
    model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           + model + ":generateContent?key=" + key)
    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": message}]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": 300,
                             "responseMimeType": "application/json"},
    }
    data = _post(url, payload, {})
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _ask_groq(message: str, key: str) -> str:
    payload = {
        "model": os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
        "temperature": 0,
        "max_tokens": 300,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": message}],
    }
    data = _post("https://api.groq.com/openai/v1/chat/completions", payload,
                 {"Authorization": "Bearer " + key})
    return data["choices"][0]["message"]["content"]


def _ask_openrouter(message: str, key: str) -> str:
    payload = {
        "model": os.environ.get("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free"),
        "temperature": 0,
        "max_tokens": 300,
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": message}],
    }
    data = _post("https://openrouter.ai/api/v1/chat/completions", payload,
                 {"Authorization": "Bearer " + key,
                  "HTTP-Referer": "https://ai-trading-analyst-o8ze.onrender.com",
                  "X-Title": "AI Trading Analyst"})
    return data["choices"][0]["message"]["content"]


_ASK = {"gemini": _ask_gemini, "groq": _ask_groq, "openrouter": _ask_openrouter}


def _clean_json(text: str) -> Optional[Dict[str, Any]]:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        obj = json.loads(text[start:end + 1])
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def validate(obj: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Strict: a value outside the allowed set throws the whole answer away."""
    action = str(obj.get("action") or "").strip().lower()
    if action not in ACTIONS:
        return None
    frames = obj.get("frames") or []
    modules = obj.get("modules") or []
    if not isinstance(frames, list) or not isinstance(modules, list):
        return None
    frames = [f for f in (str(x).strip().lower() for x in frames) if f in FRAMES]
    modules = [m for m in (str(x).strip().lower() for x in modules) if m in MODULES]
    symbol = str(obj.get("symbol") or "").strip().upper()
    understood = str(obj.get("understood_ar") or "").strip()[:160]
    return {"intent": action, "frames": frames, "modules": modules,
            "symbol": symbol or None, "understood_ar": understood or None}


def understand(message: str) -> Dict[str, Any]:
    """Try the free chain. Returns {"intent": ..., "provider": ...} or {"intent": None, ...}."""
    text = (message or "").strip()
    if len(text) < 3:
        return {"intent": None, "provider": None, "note_ar": "الطلب قصير جداً", "tried": []}
    tried: List[str] = []
    for name in ("gemini", "groq", "openrouter"):
        key = os.environ.get(_ENV[name])
        if not key:
            continue
        if _left(name) <= 0:
            tried.append(name + ":cap")
            continue
        tried.append(name)
        try:
            raw = _ASK[name](text, key)
            _bump(name)
        except urllib.error.HTTPError as exc:
            tried.append("%s:http%s" % (name, exc.code))
            continue
        except Exception:
            tried.append(name + ":error")
            continue
        obj = _clean_json(raw)
        if not obj:
            tried.append(name + ":badjson")
            continue
        clean = validate(obj)
        if not clean:
            tried.append(name + ":schema")
            continue
        clean["provider"] = name
        clean["tried"] = tried
        return clean
    return {"intent": None, "provider": None, "tried": tried,
            "note_ar": "مفيش موديل مجاني متاح دلوقتي، هفهم من الكلام بالقواعد"}
