"""Order blocks, breaker blocks, mitigation blocks, FVG and inversion FVG.

Every zone is returned as a *drawing* dict with a name, a price range, the
timeframe, the reason it was identified and a validity status, so the chart can
draw it and the assistant can explain it from the same object.

Rules
-----
Bullish order block
    Take a bullish BOS event. The displacement leg is the move that produced it:
    the candles from up to `lookback` bars before the break to the break bar.
    The bullish order block is the *last bearish candle* (close < open) inside
    that leg. Its zone is [low, high] of that candle.
    status: invalidated if a later candle closes below the zone low;
            mitigated   if a later candle trades back into the zone;
            active      otherwise.

Bearish order block: the mirror image (last bullish candle before a bearish BOS).

Breaker block
    An order block that was invalidated (closed through) and then traded back
    into from the other side. It flips role: a failed bullish order block
    becomes resistance.

Mitigation block
    An order block whose BOS event was actually a CHOCH (the block failed to
    hold the old trend). Flagged as `mitigation` so the UI can separate it.

Bullish FVG (3 candles)
    low[i+1] > high[i-1]  ->  gap between high[i-1] and low[i+1].
    A gap smaller than `min_atr_frac * ATR` is ignored as noise.
    filled when price trades to the far edge; partial when it trades into it.

Inversion FVG (IFVG)
    An FVG that price closed through entirely. It now acts with the opposite
    polarity and is flagged `inverted`.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .core import Candle, atr_series, last_atr

COLORS = {
    "ob_bull": "#1f9d55",
    "ob_bear": "#c0392b",
    "breaker": "#8e44ad",
    "mitigation": "#d68910",
    "fvg_bull": "#2e86de",
    "fvg_bear": "#e67e22",
    "ifvg": "#9b59b6",
}


def _status_after(candles: List[Candle], start: int, low: float, high: float, bullish: bool) -> Dict[str, Any]:
    """Walk forward from `start` and report the first thing that happened."""
    touched_at: Optional[int] = None
    for j in range(start, len(candles)):
        c = candles[j]
        if bullish:
            if float(c["c"]) < low:
                return {"status": "invalidated", "invalidated_at": int(c["t"]),
                        "touched_at": touched_at}
            if touched_at is None and float(c["l"]) <= high:
                touched_at = int(c["t"])
        else:
            if float(c["c"]) > high:
                return {"status": "invalidated", "invalidated_at": int(c["t"]),
                        "touched_at": touched_at}
            if touched_at is None and float(c["h"]) >= low:
                touched_at = int(c["t"])
    return {"status": "mitigated" if touched_at else "active", "invalidated_at": None,
            "touched_at": touched_at}


def detect_order_blocks(candles: List[Candle], events: List[Dict[str, Any]], tf: str,
                        lookback: int = 15, max_blocks: int = 8,
                        atr_period: int = 14) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    atr = last_atr(candles, atr_period) or 0.0
    for ev in events:
        i = ev["i"]
        if i < 3 or i >= len(candles):
            continue
        bullish = ev["direction"] == "bull"
        start = max(0, i - lookback)
        block_idx = None
        for j in range(i - 1, start - 1, -1):
            c = candles[j]
            if bullish and float(c["c"]) < float(c["o"]):
                block_idx = j
                break
            if (not bullish) and float(c["c"]) > float(c["o"]):
                block_idx = j
                break
        if block_idx is None:
            continue
        block = candles[block_idx]
        low, high = float(block["l"]), float(block["h"])
        if atr and (high - low) > 3.5 * atr:
            continue  # too wide to be a usable block
        st = _status_after(candles, i, low, high, bullish)
        kind = "mitigation" if ev["type"] == "CHOCH" else "ob"
        name_ar = ("بلوك أوامر صاعد" if bullish else "بلوك أوامر هابط")
        if kind == "mitigation":
            name_ar = "بلوك تعويضي صاعد" if bullish else "بلوك تعويضي هابط"
        out.append({
            "id": f"ob-{tf}-{int(block['t'])}-{'b' if bullish else 's'}",
            "kind": "zone",
            "module": "orderblocks",
            "subtype": kind,
            "direction": "bull" if bullish else "bear",
            "name_ar": name_ar,
            # the reference names its zones by side: a supply block overhead is a
            # Strong High, the demand block underneath is a Weak Low
            "name_en": ("Weak Low" if bullish else "Strong High"),
            "strength": "weak" if bullish else "strong",
            "tf": tf,
            "t_from": int(block["t"]),
            "t_to": None,
            "price_from": low,
            "price_to": high,
            "status": st["status"],
            "invalidated_at": st["invalidated_at"],
            "touched_at": st["touched_at"],
            "reason_ar": _ob_reason(bullish, ev, low, high),
            "color": COLORS["ob_bull" if bullish else "ob_bear"] if kind == "ob" else COLORS["mitigation"],
            "label": None,
        })

    # breaker blocks: invalidated blocks that were traded back into
    breakers: List[Dict[str, Any]] = []
    for ob in out:
        if ob["status"] != "invalidated" or not ob.get("invalidated_at"):
            continue
        bullish = ob["direction"] == "bull"
        after = next((j for j, c in enumerate(candles) if int(c["t"]) == ob["invalidated_at"]), None)
        if after is None:
            continue
        for c in candles[after:]:
            hit = (float(c["h"]) >= ob["price_from"]) if not bullish else (float(c["l"]) <= ob["price_to"])
            if hit:
                breakers.append({
                    **ob,
                    "id": ob["id"] + "-brk",
                    "subtype": "breaker",
                    "name_ar": "بريكـر بلوك هابط" if bullish else "بريكـر بلوك صاعد",
                    "name_en": "Breaker Block",
                    "direction": "bear" if bullish else "bull",
                    "status": "active",
                    "reason_ar": "بلوك أوامر فشل واتكسر بإغلاق، والسعر رجع اختبره من الناحية التانية فبقى منطقة عكسية",
                    "color": COLORS["breaker"],
                })
                break
    out.extend(breakers)
    out.sort(key=lambda d: d["t_from"], reverse=True)
    return out[:max_blocks]


def _ob_reason(bullish: bool, ev: Dict[str, Any], low: float, high: float) -> str:
    if bullish:
        return ("آخر شمعة هابطة قبل حركة دافعة كسرت قمة سابقة، والمنطقة بين %.5f و %.5f" % (low, high))
    return ("آخر شمعة صاعدة قبل حركة دافعة كسرت قاع سابق، والمنطقة بين %.5f و %.5f" % (low, high))


def detect_fvg(candles: List[Candle], tf: str, min_atr_frac: float = 0.12,
               max_zones: int = 8, atr_period: int = 14) -> List[Dict[str, Any]]:
    atr = atr_series(candles, atr_period)
    out: List[Dict[str, Any]] = []
    n = len(candles)
    for i in range(1, n - 1):
        a, b = candles[i - 1], candles[i + 1]
        ref_atr = atr[i] or 0.0
        gap_up = float(b["l"]) - float(a["h"])
        gap_dn = float(a["l"]) - float(b["h"])
        if gap_up > 0 and gap_up >= min_atr_frac * ref_atr:
            low, high = float(a["h"]), float(b["l"])
            st = _fvg_status(candles, i + 2, low, high, bullish=True)
            out.append(_fvg_drawing(tf, candles[i]["t"], low, high, True, st, gap_up, ref_atr))
        elif gap_dn > 0 and gap_dn >= min_atr_frac * ref_atr:
            low, high = float(b["h"]), float(a["l"])
            st = _fvg_status(candles, i + 2, low, high, bullish=False)
            out.append(_fvg_drawing(tf, candles[i]["t"], low, high, False, st, gap_dn, ref_atr))
    out.sort(key=lambda d: d["t_from"], reverse=True)
    return out[:max_zones]


def _fvg_drawing(tf, t, low, high, bullish, st, size, atr) -> Dict[str, Any]:
    inverted = st["status"] == "inverted"
    name_ar = ("فجوة سعرية صاعدة" if bullish else "فجوة سعرية هابطة")
    if inverted:
        name_ar = "فجوة معكوسة (IFVG)"
    elif st["status"] == "filled":
        name_ar += " - تم ملؤها"
    elif st["status"] == "partial":
        name_ar += " - مملوءة جزئياً"
    return {
        "id": f"fvg-{tf}-{int(t)}-{'b' if bullish else 's'}",
        "kind": "zone",
        "module": "fvg",
        "subtype": "ifvg" if inverted else "fvg",
        "direction": ("bear" if bullish else "bull") if inverted else ("bull" if bullish else "bear"),
        "name_ar": name_ar,
        "name_en": "Inversion FVG" if inverted else "Fair Value Gap",
        "tf": tf,
        "t_from": int(t),
        "t_to": None,
        "price_from": low,
        "price_to": high,
        "status": st["status"],
        "filled_at": st.get("filled_at"),
        "reason_ar": ("ثلاث شموع بسعر غير متداخل، الفجوة %.5f والقيمة %.5f (%.0f%% من ATR)"
                      % (size, (low + high) / 2, (size / atr * 100) if atr else 0)),
        "color": COLORS["ifvg"] if inverted else COLORS["fvg_bull" if bullish else "fvg_bear"],
        "label": None,
    }


def _fvg_status(candles: List[Candle], start: int, low: float, high: float, bullish: bool) -> Dict[str, Any]:
    partial = False
    for j in range(start, len(candles)):
        c = candles[j]
        if bullish:
            if float(c["c"]) < low:
                return {"status": "inverted", "filled_at": int(c["t"])}
            if float(c["l"]) <= low:
                return {"status": "filled", "filled_at": int(c["t"])}
            if float(c["l"]) <= high:
                partial = True
        else:
            if float(c["c"]) > high:
                return {"status": "inverted", "filled_at": int(c["t"])}
            if float(c["h"]) >= high:
                return {"status": "filled", "filled_at": int(c["t"])}
            if float(c["h"]) >= low:
                partial = True
    return {"status": "partial" if partial else "active", "filled_at": None}
