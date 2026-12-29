"""Session levels, previous day/week extremes, premium/discount and OTE.

Rules
-----
Previous day high/low (PDH/PDL)
    The high and low of the last *completed* UTC day, taken from daily candles.
Previous week high/low (PWH/PWL)
    Same, from weekly candles.
Sessions (UTC)
    Asia 00:00-07:00, London 07:00-12:00, New York 12:00-21:00. For the most
    recent trading day the engine draws the high and low of each session that
    has already printed.
Dealing range
    The range between the most recent confirmed external swing low and swing
    high. Equilibrium is its 50%. Above equilibrium is premium, below is
    discount. OTE is the 0.618-0.79 retracement of that range.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .core import Candle

SESSION_DEFS = [
    ("asia", "الجلسة الآسيوية", 0, 7, "#5dade2"),
    ("london", "جلسة لندن", 7, 12, "#af7ac5"),
    ("ny", "جلسة نيويورك", 12, 21, "#f5b041"),
]


def _utc(ts: int) -> datetime:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc)


def previous_extremes(daily: List[Candle], weekly: List[Candle], tf: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    today = _utc(daily[-1]["t"]).date() if daily else None
    if daily and len(daily) >= 2:
        prev = daily[-2] if today and _utc(daily[-1]["t"]).date() == today else daily[-1]
        for key, name, color in (("h", "أعلى سعر لليوم السابق (PDH)", "#e74c3c"),
                                 ("l", "أقل سعر لليوم السابق (PDL)", "#27ae60")):
            out.append({
                "id": f"pd{'h' if key == 'h' else 'l'}-{tf}-{int(prev['t'])}", "kind": "level",
                "module": "sessions", "subtype": "pdh" if key == "h" else "pdl", "direction": "bear" if key == "h" else "bull",
                "name_ar": name, "name_en": "PDH" if key == "h" else "PDL", "tf": "1d",
                "t_from": int(prev["t"]), "t_to": None,
                "price_from": float(prev[key]), "price_to": float(prev[key]),
                "status": "active",
                "reason_ar": "أعلى/أقل سعر لليوم السابق %s" % _utc(prev["t"]).strftime("%Y-%m-%d"),
                "color": color, "label": "PDH" if key == "h" else "PDL",
            })
    if weekly and len(weekly) >= 2:
        prevw = weekly[-2]
        for key, name, color, label in (("h", "أعلى سعر للأسبوع السابق (PWH)", "#c0392b", "PWH"),
                                        ("l", "أقل سعر للأسبوع السابق (PWL)", "#1e8449", "PWL")):
            out.append({
                "id": f"pw{key}-{tf}-{int(prevw['t'])}", "kind": "level", "module": "sessions",
                "subtype": "pwh" if key == "h" else "pwl", "direction": "bear" if key == "h" else "bull",
                "name_ar": name, "name_en": label, "tf": "1wk",
                "t_from": int(prevw["t"]), "t_to": None,
                "price_from": float(prevw[key]), "price_to": float(prevw[key]),
                "status": "active",
                "reason_ar": "أعلى/أقل سعر للأسبوع السابق %s" % _utc(prevw["t"]).strftime("%Y-%m-%d"),
                "color": color, "label": label,
            })
    return out


def session_levels(candles: List[Candle], tf: str, lookback_days: int = 1) -> List[Dict[str, Any]]:
    """High/low of each session for the most recent N trading days."""
    if not candles:
        return []
    by_day: Dict[str, List[Candle]] = {}
    for c in candles:
        d = _utc(c["t"]).strftime("%Y-%m-%d")
        by_day.setdefault(d, []).append(c)
    days = sorted(by_day)[-lookback_days:]
    out: List[Dict[str, Any]] = []
    for day in days:
        for key, name, start, end, color in SESSION_DEFS:
            bucket = [c for c in by_day[day] if start <= _utc(c["t"]).hour < end]
            if not bucket:
                continue
            hi = max(float(c["h"]) for c in bucket)
            lo = min(float(c["l"]) for c in bucket)
            t0 = int(bucket[0]["t"])
            out.append({
                "id": f"ses-{key}-{day}-{tf}", "kind": "zone", "module": "sessions", "subtype": key,
                "direction": "neutral", "name_ar": f"مدى {name}", "name_en": name, "tf": tf,
                "t_from": t0, "t_to": int(bucket[-1]["t"]),
                "price_from": lo, "price_to": hi, "status": "active",
                "reason_ar": "أعلى وأقل سعر في %s يوم %s" % (name, day),
                "color": color, "label": None,
            })
    return out


def premium_discount(structure: Dict[str, Any], price: float, tf: str) -> Dict[str, Any]:
    high = structure.get("last_swing_high")
    low = structure.get("last_swing_low")
    if not high or not low or high["price"] <= low["price"]:
        return {"drawings": [], "state": None}
    hi, lo = float(high["price"]), float(low["price"])
    rng = hi - lo
    eq = (hi + lo) / 2
    ote_hi = hi - 0.618 * rng
    ote_lo = hi - 0.79 * rng
    state = "premium" if price > eq else "discount"
    drawings = [
        {"id": f"eq-{tf}", "kind": "level", "module": "ranges", "subtype": "equilibrium",
         "direction": "neutral", "name_ar": "التوازن ٥٠٪", "name_en": "Equilibrium", "tf": tf,
         "t_from": int(low["t"]), "t_to": None, "price_from": eq, "price_to": eq,
         "status": "active", "reason_ar": "نص المدى بين %.5f و %.5f" % (lo, hi),
         "color": "#95a5a6", "label": "EQ"},
        {"id": f"ote-{tf}", "kind": "zone", "module": "ranges", "subtype": "ote",
         "direction": "bull" if structure["trend"] != "bearish" else "bear",
         "name_ar": "منطقة الدخول المثالية OTE", "name_en": "Optimal Trade Entry", "tf": tf,
         "t_from": int(high["t"]), "t_to": None, "price_from": ote_lo, "price_to": ote_hi,
         "status": "active", "reason_ar": "تصحيح ٦١.٨٪ إلى ٧٩٪ من آخر مدى (%.5f - %.5f)" % (lo, hi),
         "color": "#f39c12", "label": "OTE"},
    ]
    return {
        "drawings": drawings,
        "state": state,
        "range": {"low": lo, "high": hi, "eq": eq, "ote_low": ote_lo, "ote_high": ote_hi,
                  "low_t": int(low["t"]), "high_t": int(high["t"])},
    }
