"""Market structure: swing points, HH/HL/LH/LL, BOS, CHOCH.

Explicit rules (all configurable):

* Pivot high at i: high[i] > every high in [i-k, i-1] and high[i] >= every high
  in [i+1, i+k]. Pivot low is the mirror. A pivot is only *confirmed* k candles
  after it forms - the engine never uses a swing before it is confirmed.
* Consecutive pivots of the same kind collapse to the more extreme one, so the
  pivot list always alternates high/low.
* Swing label: a high above the previous high is HH, otherwise LH; a low above
  the previous low is HL, otherwise LL.
* BOS (bullish): a candle *closes* above the last confirmed swing high while
  structure is not already bullish-broken at that level.
* CHOCH: the same break, but against the prevailing trend. The trend flips.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .core import Candle, last_atr


def find_pivots(candles: List[Candle], k: int = 2) -> List[Dict[str, Any]]:
    n = len(candles)
    raw: List[Dict[str, Any]] = []
    for i in range(k, n - k):
        h = float(candles[i]["h"])
        l = float(candles[i]["l"])
        left = [float(candles[j]["h"]) for j in range(i - k, i)]
        right = [float(candles[j]["h"]) for j in range(i + 1, i + k + 1)]
        if h >= max(left) and h > max(right):
            raw.append({"i": i, "t": int(candles[i]["t"]), "price": h, "kind": "high"})
            continue
        left_l = [float(candles[j]["l"]) for j in range(i - k, i)]
        right_l = [float(candles[j]["l"]) for j in range(i + 1, i + k + 1)]
        if l <= min(left_l) and l < min(right_l):
            raw.append({"i": i, "t": int(candles[i]["t"]), "price": l, "kind": "low"})

    # collapse same-kind neighbours to the extreme one
    pivots: List[Dict[str, Any]] = []
    for p in raw:
        if pivots and pivots[-1]["kind"] == p["kind"]:
            prev = pivots[-1]
            better = (p["price"] > prev["price"]) if p["kind"] == "high" else (p["price"] < prev["price"])
            if better:
                pivots[-1] = p
            continue
        pivots.append(p)
    return pivots


def label_pivots(pivots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    prev_high: Optional[float] = None
    prev_low: Optional[float] = None
    for p in pivots:
        item = dict(p)
        if p["kind"] == "high":
            item["label"] = "HH" if (prev_high is not None and p["price"] > prev_high) else ("LH" if prev_high is not None else "H")
            prev_high = p["price"]
        else:
            item["label"] = "HL" if (prev_low is not None and p["price"] > prev_low) else ("LL" if prev_low is not None else "L")
            prev_low = p["price"]
        out.append(item)
    return out


def analyse_structure(candles: List[Candle], k: int = 2, name: str = "internal") -> Dict[str, Any]:
    """Return pivots, labelled swings, BOS/CHOCH events and the current trend."""
    pivots = label_pivots(find_pivots(candles, k))
    n = len(candles)
    events: List[Dict[str, Any]] = []

    # pointers into the pivot list, advanced as levels get broken
    hi_idx = 0
    lo_idx = 0
    trend = "ranging"
    pending_high: Optional[Dict[str, Any]] = None
    pending_low: Optional[Dict[str, Any]] = None

    def next_pivot(start: int, kind: str) -> Optional[Dict[str, Any]]:
        for p in pivots[start:]:
            if p["kind"] == kind:
                return p
        return None

    def inducement_taken(kind: str, pivot: Dict[str, Any], i: int) -> bool:
        """The rule from the course: a break only counts once the last pullback
        in front of it had its liquidity taken. A break without that sweep is
        liquidity being grabbed, not a change of structure."""
        want = "high" if kind == "high" else "low"
        minor = [p for p in pivots if p["kind"] == want and pivot["i"] < p["i"] < i]
        if not minor:
            return True  # nothing in front of it to sweep
        if kind == "high":
            cand = [p for p in minor if p["price"] < pivot["price"]]
        else:
            cand = [p for p in minor if p["price"] > pivot["price"]]
        if not cand:
            return True
        idm = cand[-1]
        for j in range(idm["i"] + 1, i):
            if kind == "high" and float(candles[j]["h"]) > idm["price"]:
                return True
            if kind == "low" and float(candles[j]["l"]) < idm["price"]:
                return True
        return False

    hi_cursor = lo_cursor = 0
    pending_high = next_pivot(hi_cursor, "high")
    pending_low = next_pivot(lo_cursor, "low")

    for i in range(n):
        close = float(candles[i]["c"])
        if pending_high is not None and pending_high["i"] + k < i and close > pending_high["price"]:
            kind = "CHOCH" if trend == "bearish" else "BOS"
            events.append({
                "i": i, "t": int(candles[i]["t"]), "level": pending_high["price"],
                "level_t": int(pending_high["t"]),
                "type": kind, "direction": "bull", "structure": name,
                "break_price": float(candles[i]["h"]),
                "idm_taken": inducement_taken("high", pending_high, i),
                "reason_ar": ("كسر هيكل صاعد: إغلاق فوق قمة سابقة عند %.5f" % pending_high["price"])
                if kind == "BOS" else ("تغير طابع السوق للصعود: إغلاق فوق قمة سابقة عند %.5f" % pending_high["price"]),
            })
            trend = "bullish"
            hi_cursor = pivots.index(pending_high) + 1
            pending_high = next_pivot(hi_cursor, "high")
        elif pending_low is not None and pending_low["i"] + k < i and close < pending_low["price"]:
            kind = "CHOCH" if trend == "bullish" else "BOS"
            events.append({
                "i": i, "t": int(candles[i]["t"]), "level": pending_low["price"],
                "level_t": int(pending_low["t"]),
                "type": kind, "direction": "bear", "structure": name,
                "break_price": float(candles[i]["l"]),
                "idm_taken": inducement_taken("low", pending_low, i),
                "reason_ar": ("كسر هيكل هابط: إغلاق تحت قاع سابق عند %.5f" % pending_low["price"])
                if kind == "BOS" else ("تغير طابع السوق للهبوط: إغلاق تحت قاع سابق عند %.5f" % pending_low["price"]),
            })
            trend = "bearish"
            lo_cursor = pivots.index(pending_low) + 1
            pending_low = next_pivot(lo_cursor, "low")

    highs = [p for p in pivots if p["kind"] == "high"]
    lows = [p for p in pivots if p["kind"] == "low"]
    last_high = highs[-1] if highs else None
    last_low = lows[-1] if lows else None

    # equal highs / lows: two swings of the same kind sitting at the same price
    # are a pool of liquidity, and the reference names them EQH and EQL
    # two swings within about eight hundredths of a percent of price are the
    # same level in the reference's eyes; the ATR floor keeps quiet symbols sane
    atr = last_atr(candles, 14) or 0.0
    tol = max(float(candles[-1]["c"]) * 0.0008, atr * 0.15) if candles else 0.0
    equals: List[Dict[str, Any]] = []
    if tol:
        for kind, label in (("high", "EQH"), ("low", "EQL")):
            seq = [p for p in pivots if p["kind"] == kind]
            for a, b in zip(seq, seq[1:]):
                if abs(a["price"] - b["price"]) <= tol:
                    equals.append({
                        "type": label, "i": b["i"], "t": int(b["t"]),
                        "t_from": int(a["t"]),
                        "price": round((a["price"] + b["price"]) / 2.0, 5),
                        "direction": "bear" if kind == "high" else "bull",
                    })

    # a trend read from the last two swings, independent of the event stream
    swing_trend = "ranging"
    if len(highs) >= 2 and len(lows) >= 2:
        higher_high = highs[-1]["price"] > highs[-2]["price"]
        higher_low = lows[-1]["price"] > lows[-2]["price"]
        if higher_high and higher_low:
            swing_trend = "bullish"
        elif not higher_high and not higher_low:
            swing_trend = "bearish"

    return {
        "name": name,
        "k": k,
        "pivots": pivots,
        "events": events,
        "equals": equals,
        "trend": trend,
        "swing_trend": swing_trend,
        "last_swing_high": last_high,
        "last_swing_low": last_low,
        "last_event": events[-1] if events else None,
    }


def bias_of(structure: Dict[str, Any]) -> Dict[str, Any]:
    """Turn a structure result into a bias row for the MTF dashboard."""
    trend = structure["trend"]
    swing = structure["swing_trend"]
    score = 0
    if trend == "bullish":
        score += 2
    elif trend == "bearish":
        score -= 2
    if swing == "bullish":
        score += 1
    elif swing == "bearish":
        score -= 1
    last_event = structure.get("last_event")
    if last_event:
        score += 1 if last_event["direction"] == "bull" else -1
    if score >= 2:
        label, ar = "bullish", "صاعد"
    elif score <= -2:
        label, ar = "bearish", "هابط"
    else:
        label, ar = "ranging", "عرضي"
    return {"bias": label, "bias_ar": ar, "score": score, "trend": trend, "swing_trend": swing,
            "last_event": last_event}
