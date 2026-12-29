"""Analysis orchestrator: the 12-step pipeline from the spec.

1 fetch (done by the caller and handed in as `data`)
2 validate candles
3 market structure
4 ICT analysis (liquidity, FVG, premium/discount, sessions)
5 SMC analysis (BOS/CHOCH, supply/demand via order blocks)
6 order blocks and FVG detection
7 liquidity analysis
8 multi-timeframe comparison
9 conflict detection
10 structured analysis object
11 drawing instructions (the `drawings` array the chart renders)
12 explanation text (narrator.py)

The engine never invents prices: every number in the output comes from the
candles that were handed in, or is marked as missing.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import levels, liquidity, signals, sr, structure, zones
from .core import Candle, TF_AR, digits_for, last_atr

MTF_FRAMES = ["1wk", "1d", "4h", "1h", "15m", "5m"]

MODULES = {
    "structure": "الهيكل (BOS/CHOCH)",
    "orderblocks": "بلوكات الأوامر",
    "fvg": "الفجوات السعرية FVG",
    "liquidity": "السيولة",
    "ranges": "بريميوم/ديسكاونت و OTE",
    "sessions": "الجلسات و PDH/PDL",
    "sr": "دعم ومقاومة واتجاه",
    "indicators": "المؤشرات",
    "plan": "خطة الصفقة",
}


def validate(candles: List[Candle], tf: str) -> Dict[str, Any]:
    """Drop malformed candles and report what was wrong."""
    clean: List[Candle] = []
    dropped = 0
    for c in candles:
        try:
            o, h, l, cl = float(c["o"]), float(c["h"]), float(c["l"]), float(c["c"])
        except (KeyError, TypeError, ValueError):
            dropped += 1
            continue
        if not all(x == x and x not in (float("inf"), float("-inf")) for x in (o, h, l, cl)):
            dropped += 1
            continue
        if h < l or h < max(o, cl) - 1e-9 or l > min(o, cl) + 1e-9 or min(o, h, l, cl) <= 0:
            dropped += 1
            continue
        clean.append({"t": int(c["t"]), "o": o, "h": h, "l": l, "c": cl, "v": float(c.get("v") or 0.0)})
    clean.sort(key=lambda x: x["t"])
    deduped: List[Candle] = []
    for c in clean:
        if deduped and deduped[-1]["t"] == c["t"]:
            deduped[-1] = c
            continue
        deduped.append(c)
    return {"candles": deduped, "dropped": dropped,
            "warning": ("%d شمعة تالفة تم استبعادها" % dropped) if dropped else None}


def analyze(symbol: str, display_ar: str, tf: str, data: Dict[str, List[Candle]],
            source: Dict[str, Any], enabled_modules: Optional[List[str]] = None,
            chart_limit: int = 400) -> Dict[str, Any]:
    enabled = set(enabled_modules or MODULES.keys())
    warnings: List[str] = []

    v = validate(data.get(tf) or [], tf)
    candles = v["candles"]
    if v["warning"]:
        warnings.append(v["warning"])
    if len(candles) < 60:
        raise ValueError("بيانات غير كافية على فريم %s (%d شمعة)" % (tf, len(candles)))

    digits = digits_for(symbol)
    price = float(candles[-1]["c"])
    atr = last_atr(candles, 14)
    tol = max(atr * 0.15, price * 1e-6)

    internal = structure.analyse_structure(candles, k=2, name="internal")
    external = structure.analyse_structure(candles, k=5, name="external")

    drawings: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}

    def add(items: List[Dict[str, Any]], module: str) -> None:
        if module not in enabled:
            return
        for d in items:
            d["digits"] = digits
        drawings.extend(items)
        counts[module] = counts.get(module, 0) + len(items)

    if "structure" in enabled:
        evs = []
        for ev in internal["events"][-8:] + external["events"][-5:]:
            evs.append({
                "id": f"{ev['type'].lower()}-{ev['structure']}-{tf}-{ev['t']}", "kind": "label",
                "module": "structure", "subtype": ev["type"].lower(), "direction": ev["direction"],
                "name_ar": "كسر هيكل" if ev["type"] == "BOS" else "تغير طابع",
                "name_en": ev["type"], "tf": tf, "t_from": ev["t"], "t_to": None,
                "price_from": ev["level"], "price_to": ev["level"],
                "status": "confirmed", "reason_ar": ev["reason_ar"],
                "color": "#2ecc71" if ev["direction"] == "bull" else "#e74c3c",
                "label": ev["type"],
            })
        add(evs, "structure")
        # the same events as horizontal lines at the broken level, so the break is
        # visible on the chart and not only named in the note
        lines = []
        for ev in (internal["events"][-6:] + external["events"][-4:]):
            lines.append({
                "id": "lvl-%s-%s-%s" % (ev["type"].lower(), ev["structure"], ev["t"]),
                "kind": "level", "module": "structure", "subtype": ev["type"].lower(),
                "direction": ev["direction"],
                "name_ar": "خط كسر الهيكل" if ev["type"] == "BOS" else "خط تغير الطابع",
                "name_en": ev["type"], "tf": tf,
                "t_from": ev["t"], "t_to": None,
                "price_from": ev["level"], "price_to": ev["level"],
                "status": "confirmed", "reason_ar": ev["reason_ar"],
                "color": "#2ecc71" if ev["direction"] == "bull" else "#e74c3c",
                "label": ev["type"], "from_structure": ev["structure"],
            })
        add(lines, "structure")

    ob = zones.detect_order_blocks(candles, internal["events"], tf)
    add(ob, "orderblocks")

    fvg = zones.detect_fvg(candles, tf)
    add(fvg, "fvg")

    liq = liquidity.detect_liquidity(candles, internal["pivots"], tf)
    add(liq["drawings"], "liquidity")

    pd = levels.premium_discount(external, price, tf)
    add(pd["drawings"], "ranges")

    daily = data.get("1d") or []
    weekly = data.get("1wk") or []
    ses = levels.previous_extremes(daily, weekly, tf) + levels.session_levels(candles, tf)
    add(ses, "sessions")

    sr_levels = sr.support_resistance(internal["pivots"], price, tf, tol)
    tl = sr.trendlines(candles, internal["pivots"], tf) + sr.channel(candles, internal["pivots"], tf)
    add(sr_levels + tl, "sr")

    ind = sr.indicator_pack(candles)
    if not ind["volume_available"]:
        warnings.append("المصدر مابيرجعش فوليوم موثوق على %s، فتحليل الفوليوم متوقف بدل ما يتحسب غلط" % symbol)
    if "indicators" not in enabled:
        ind["overlays"] = {"ema20": [], "ema50": [], "ema200": []}

    # ---- multi timeframe
    mtf_rows = []
    for frame in MTF_FRAMES:
        series = data.get(frame)
        if not series or len(series) < 30:
            mtf_rows.append({"tf": frame, "tf_ar": TF_AR.get(frame, frame), "bias": "unknown",
                             "bias_ar": "بيانات غير كافية", "score": 0, "note": "لا توجد بيانات كافية"})
            continue
        st = structure.analyse_structure(series, k=2 if frame not in ("1d", "1wk") else 2, name=frame)
        b = structure.bias_of(st)
        mtf_rows.append({
            "tf": frame, "tf_ar": TF_AR.get(frame, frame), "bias": b["bias"], "bias_ar": b["bias_ar"],
            "score": b["score"], "trend": b["trend"], "swing_trend": b["swing_trend"],
            "last_event": (b["last_event"] or {}).get("type"),
            "note": _mtf_note(b),
        })

    known = [r for r in mtf_rows if r["bias"] != "unknown"]
    bulls = sum(1 for r in known if r["bias"] == "bullish")
    bears = sum(1 for r in known if r["bias"] == "bearish")
    ranges = sum(1 for r in known if r["bias"] == "ranging")
    conflict = bulls > 0 and bears > 0
    htf = next((r for r in mtf_rows if r["tf"] in ("1wk", "1d") and r["bias"] != "unknown"), None)

    nearest_above = liq["nearest_above"]
    nearest_below = liq["nearest_below"]

    result = {
        "symbol": symbol,
        "display_ar": display_ar,
        "tf": tf,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "digits": digits,
        "price": price,
        "candles": candles[-chart_limit:],
        "structure": {
            "trend": internal["trend"],
            "swing_trend": internal["swing_trend"],
            "external_trend": external["trend"],
            "events": [{"t": e["t"], "level": e["level"], "type": e["type"], "direction": e["direction"]}
                       for e in internal["events"][-8:]],
            "swings": [{"t": p["t"], "price": p["price"], "label": p["label"], "kind": p["kind"]}
                       for p in internal["pivots"][-14:]],
            "last_swing_high": internal["last_swing_high"],
            "last_swing_low": internal["last_swing_low"],
        },
        "mtf": mtf_rows,
        "mtf_summary": {
            "bull": bulls, "bear": bears, "ranging": ranges, "conflict": conflict,
            "htf_bias": (htf or {}).get("bias", "unknown"),
            "htf_bias_ar": (htf or {}).get("bias_ar", "غير محدد"),
        },
        "levels": {
            "nearest_above": nearest_above,
            "nearest_below": nearest_below,
            "premium_discount": pd["state"],
            "range": pd.get("range"),
            "sweeps": liq["sweeps"],
        },
        "drawings": drawings,
        "counts": counts,
        "indicators": ind,
        "atr": atr,
        "warnings": warnings,
        "modules": MODULES,
    }
    # one plan built from everything above; it may also be "no plan", honestly
    plan = signals.build(result)
    result["signal"] = plan
    if plan.get("drawings"):
        result["drawings"].extend(plan["drawings"])
        result["counts"]["plan"] = len(plan["drawings"])
    return result


def _mtf_note(b: Dict[str, Any]) -> str:
    if b["bias"] == "bullish":
        return "قمم وقيعان صاعدة" if b["swing_trend"] == "bullish" else "كسر هيكل صاعد"
    if b["bias"] == "bearish":
        return "قمم وقيعان هابطة" if b["swing_trend"] == "bearish" else "كسر هيكل هابط"
    return "هيكل عرضي بدون اتجاه واضح"
