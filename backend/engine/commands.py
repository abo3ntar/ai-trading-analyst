"""Arabic (and English) command understanding for the assistant panel.

Deterministic keyword grammar, not a black box: every command maps to one
intent plus parameters, and the reply says what it understood. The chat endpoint
runs the intent, so a message can change the symbol, change the timeframe, draw
or clear layers, and explain, all from the same box.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

SYMBOL_ALIASES = [
    ("XAUUSD", ["الذهب", "الدهب", "دهب", "ذهب", "gold", "xauusd", "xau"]),
    ("EURUSD", ["يورو", "اليورو", "eurusd", "eur/usd", "euro"]),
    ("GBPUSD", ["باوند", "الباوند", "استرليني", "الإسترليني", "gbpusd", "cable"]),
    ("USDJPY", ["دولار ين", "الين", "ين", "usdjpy", "jpy"]),
    ("AUDUSD", ["استرالي", "الأسترالي", "audusd", "aud"]),
    ("USDCAD", ["كندي", "الكندي", "usdcad", "cad"]),
    ("US100", ["ناسداك", "الناسداك", "nasdaq", "us100", "ndx", "nas100"]),
    ("US30", ["داو", "الداو", "داو جونز", "us30", "dow", "dj30"]),
    ("SPX500", ["سب", "اس اند بي", "s&p", "spx", "sp500", "spx500", "us500"]),
]

TF_ALIASES = [
    ("1m", ["دقيقة واحدة", "دقيقه", "دقيقة", "1m", "m1"]),
    ("5m", ["خمس دقايق", "5 دقايق", "٥ دقايق", "5m", "m5"]),
    ("15m", ["ربع ساعة", "ربع ساعه", "15 دقيقة", "15m", "m15"]),
    ("30m", ["نص ساعة", "نص ساعه", "30 دقيقة", "30m", "m30"]),
    ("1h", ["الساعة", "ساعة", "فريم الساعة", "1h", "h1"]),
    ("4h", ["اربع ساعات", "أربع ساعات", "4 ساعات", "4h", "h4"]),
    ("1d", ["يومي", "اليومي", "1d", "d1"]),
    ("1wk", ["اسبوعي", "الأسبوعي", "1wk", "w1"]),
]

MODULE_ALIASES = [
    ("orderblocks", ["order block", "order blocks", "بلوكات", "بلوك", "الأوردر", "ob"]),
    ("fvg", ["fvg", "فجوة", "فجوات", "الفجوات", "ifvg"]),
    ("liquidity", ["سيولة", "السيولة", "liquidity", "bsl", "ssl"]),
    ("structure", ["هيكل", "الهيكل", "bos", "choch", "structure"]),
    ("ranges", ["بريميوم", "ديسكاونت", "premium", "discount", "ote"]),
    ("sessions", ["جلسات", "الجلسات", "sessions", "pdh", "pdl", "لندن", "نيويورك"]),
    ("sr", ["دعم", "مقاومة", "support", "resistance", "ترند", "trendline"]),
    ("indicators", ["مؤشرات", "المؤشرات", "rsi", "macd", "moving average", "متوسط"]),
]


def _norm(text: str) -> str:
    t = text.strip().lower()
    t = re.sub(r"[إأآا]", "ا", t)
    t = re.sub(r"ى", "ي", t)
    t = re.sub(r"ة", "ه", t)
    t = re.sub(r"[\u064B-\u0652]", "", t)  # tashkeel
    return t


def _norm_aliases(table):
    """Normalise the alias side too, so «السيولة» matches a message typed «السيوله»."""
    return [(key, [_norm(a) for a in aliases]) for key, aliases in table]


_SYMBOLS = _norm_aliases(SYMBOL_ALIASES)
_TFS = _norm_aliases(TF_ALIASES)
_MODULES = _norm_aliases(MODULE_ALIASES)


def parse(message: str, current_symbol: str, current_tf: str) -> Dict[str, Any]:
    raw = message.strip()
    t = _norm(raw)
    intent: Dict[str, Any] = {"intent": "analyze", "symbol": current_symbol, "tf": current_tf,
                              "module": None, "drawing_id": None, "raw": raw}

    if not t:
        intent["intent"] = "empty"
        return intent

    # symbol
    for sym, aliases in _SYMBOLS:
        if any(a in t for a in aliases):
            intent["symbol"] = sym
            intent["symbol_changed"] = True
            break

    # timeframe
    for tf, aliases in _TFS:
        if any(a in t for a in aliases):
            intent["tf"] = tf
            intent["tf_changed"] = True
            break

    # module focus
    for mod, aliases in _MODULES:
        if any(a in t for a in aliases):
            intent["module"] = mod
            break

    if any(k in t for k in ["خطة", "خطه", "صفقة", "صفقه", "signal", "توصية", "توصيه", "أشتري", "اشتري", "أبيع", "ابيع", "أدخل", "ادخل"]):
        intent["intent"] = "signal"
    elif any(k in t for k in ["امسح", "شيل الرسومات", "مسح", "clear", "نضف الشارت"]):
        intent["intent"] = "clear"
    elif any(k in t for k in ["قارن", "مقارنة", "compare", "كل الفريمات", "جميع الفريمات", "الفريمات"]):
        intent["intent"] = "compare"
    elif any(k in t for k in ["اشرح", "ليه", "سبب", "explain", "why", "برر"]):
        intent["intent"] = "explain"
        m = re.search(r"(?:رقم|id)\s*([a-z0-9\-]+)", t)
        if m:
            intent["drawing_id"] = m.group(1)
    elif any(k in t for k in ["اعرض", "اظهر", "وريني", "show", "ارسم"]) and intent["module"]:
        intent["intent"] = "show_module"
    elif any(k in t for k in ["امسح الرسومات", "اخفي", "خفي", "hide"]):
        intent["intent"] = "hide"
    elif intent.get("symbol_changed") and not any(k in t for k in ["حلل", "تحليل", "analyze", "رأيك", "رايك"]):
        intent["intent"] = "switch"
    else:
        intent["intent"] = "analyze"

    intent["reply_ar"] = _ack(intent)
    return intent


def _ack(intent: Dict[str, Any]) -> str:
    sym = intent.get("symbol")
    tf = intent.get("tf")
    if intent["intent"] == "signal":
        return "بجهزلك خطة صفقة من التحليل الحالي، ولو مفيش صفقة مناسبة هقولك ليه."
    if intent["intent"] == "clear":
        return "مسحت الرسومات. لو عايز ترجعها قولي «حلل» تاني."
    if intent["intent"] == "compare":
        return "باقارن الفريمات كلها وأقولك فين الاتفاق وفين التضارب."
    if intent["intent"] == "explain":
        return "بشرح سبب كل رسمة على الشارت."
    if intent["intent"] == "show_module":
        return "بوريك عناصر %s على الشارت." % intent["module"]
    if intent["intent"] == "switch":
        return "بنقل الشارت لـ %s على فريم %s." % (sym, tf)
    return "ببدأ التحليل على %s فريم %s." % (sym, tf)
