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
    # never a bare "ين": it sits inside «البتكوين» and «فين», and it turned a
    # question about bitcoin into a dollar/yen chart
    ("USDJPY", ["دولار ين", "دولار/ين", "الين", "usdjpy", "jpy"]),
    ("BTCUSD", ["البتكوين", "بتكوين", "بيتكوين", "btcusd", "btc", "bitcoin"]),
    ("ETHUSD", ["الإيثيريوم", "ايثريوم", "إيثريوم", "الايثريوم", "ethusd", "eth", "ethereum"]),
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

FRAME_HINTS = [
    ("1wk", ["اسبوعي", "الاسبوعي", "اسبوع", "weekly", "1wk", "w1"]),
    ("1d", ["يومي", "اليومي", "يوم", "daily", "1d", "d1"]),
    ("4h", ["٤ ساعات", "4 ساعات", "اربع ساعات", "أربع ساعات", "4h", "h4"]),
    ("1h", ["الساعه", "ساعه", "فريم الساعه", "1h", "h1"]),
    ("30m", ["نص ساعه", "٣٠ دقيقه", "30 دقيقه", "30m", "m30"]),
    ("15m", ["ربع ساعه", "١٥ دقيقه", "15 دقيقه", "15m", "m15"]),
    ("5m", ["٥ دقايق", "5 دقايق", "خمس دقايق", "5m", "m5"]),
    ("1m", ["دقيقه", "1m", "m1"]),
]

ALL_WORDS = ["كل حاجه", "كل الحاجات", "كل المناطق", "كل الطبقات", "كل حاجة", "كل حاجه", "ict", "smc", "الكل"]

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

    # symbol: the longest alias wins, so «البتكوين» beats «ين» and «داو جونز» beats «داو»
    best = None
    for sym, aliases in _SYMBOLS:
        for a in aliases:
            if a and a in t and (best is None or len(a) > best[1]):
                best = (sym, len(a))
    if best:
        intent["symbol"] = best[0]
        intent["symbol_changed"] = True

    # "ربع ساعة" contains "ساعة", so resolve the compound phrases first or the
    # sentence silently switches to the hourly frame
    t_frames = (t.replace("ربع ساعه", "15 دقيقه").replace("نص ساعه", "30 دقيقه")
                 .replace("ربع ساعة", "15 دقيقة").replace("نص ساعة", "30 دقيقة"))

    # every timeframe the sentence mentions, most specific first
    frames = []
    for tf, aliases in _norm_aliases(FRAME_HINTS):
        if any(a in t_frames for a in aliases) and tf not in frames:
            frames.append(tf)
    if frames:
        # if a longer alias swallowed a shorter one ("15 دقيقه" also matches "دقيقه"),
        # keep the specific frame and drop the bare minute
        if "1m" in frames and len(frames) > 1 and "دقيقه" in t and "15" not in t and "30" not in t:
            pass
        elif "1m" in frames and len(frames) > 1:
            frames = [f for f in frames if f != "1m"]
        intent["frames"] = frames
        intent["tf"] = frames[0]
        intent["tf_changed"] = frames[0] != current_tf

    modules = []
    for mod, aliases in _MODULES:
        if any(a in t for a in aliases) and mod not in modules:
            modules.append(mod)
    if any(w in t for w in ALL_WORDS):
        modules = list(MODULE_ALIASES and [m for m, _ in MODULE_ALIASES])
    intent["modules"] = modules

    intent["module"] = (intent.get("modules") or [None])[0]

    # continuing the conversation, not starting a new one: «كمّل» keeps the read
    # that is already on the chart, «وريني الدخول» goes straight to the trade
    if any(k in t for k in ["كمل", "continue", "رجع للتحليل", "كمل التحليل"]):
        intent["intent"] = "continue"
        intent["understood_ar"] = "فهمت: أكمل على نفس التحليل اللي قدامك."
        intent["reply_ar"] = "ماشي، بكمّل من نفس التحليل."
        return intent
    if any(k in t for k in ["وريني الدخول", "فين الدخول", "الدخول فين", "show entry",
                            "وريني منطقة الدخول", "فين منطقة الدخول"]):
        intent["intent"] = "show_entry"
        intent["understood_ar"] = "فهمت: عايز منطقة الدخول والإبطال والأهداف."
        intent["reply_ar"] = "بوريك منطقة الدخول والإبطال والأهداف."
        return intent

    if any(k in t for k in ["افحص الوحدات", "اختبر الوحدات", "فحص الوحدات", "اختبار الوحدات",
                            "modules", "الوحدات شغالة", "الوحدات"]):
        intent["intent"] = "modules"
        intent["understood_ar"] = "فهمت: عايز فحص لكل وحدة تحليل بقاعدتها ونتيجتها."
        intent["reply_ar"] = "بفحص كل وحدة على الشارت اللي قدامك."
        return intent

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

    intent["understood_ar"] = _understood(intent)
    intent["reply_ar"] = _ack(intent)
    return intent


def _understood(intent: Dict[str, Any]) -> str:
    sym = SYMBOL_LABELS.get(intent.get("symbol"), intent.get("symbol"))
    frames = intent.get("frames") or [intent.get("tf")]
    frames_ar = "، ".join(TF_LABELS.get(f, f) for f in frames if f)
    mods = intent.get("modules") or []
    mods_ar = "، ".join(MODULE_LABELS.get(m, m) for m in mods) if mods else "كل الطبقات"
    return "فهمت: %s، فريمات: %s، و%s." % (sym, frames_ar, mods_ar)


SYMBOL_LABELS = {
    "XAUUSD": "ذهب", "EURUSD": "يورو دولار", "GBPUSD": "باوند دولار", "USDJPY": "دولار ين",
    "AUDUSD": "أسترالي دولار", "USDCAD": "دولار كندي", "US100": "ناسداك ١٠٠",
    "US30": "داو جونز", "SPX500": "S&P 500",
}
TF_LABELS = {"1m": "دقيقة", "5m": "٥ دقايق", "15m": "ربع ساعة", "30m": "نص ساعة",
             "1h": "الساعة", "4h": "٤ ساعات", "1d": "اليومي", "1wk": "الأسبوعي"}
MODULE_LABELS = {"structure": "الهيكل", "orderblocks": "بلوكات الأوامر", "fvg": "الفجوات",
                 "liquidity": "السيولة", "ranges": "بريميوم/ديسكاونت", "sessions": "الجلسات",
                 "sr": "دعم ومقاومة", "indicators": "المؤشرات", "plan": "الخطة"}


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
