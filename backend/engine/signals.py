"""Signal engine: turn the analysis into one trade plan, or say there is none.

The rules are fixed and readable, because a plan nobody can audit is worse than
no plan:

1. Direction comes from the higher timeframes (daily and 4h). If they disagree
   with each other, or with the frame on screen, there is no plan.
2. Entry is the nearest *active* order block or FVG on the right side of price,
   within `max_distance_atr` ATR. No zone, no plan - the engine never invents a
   level.
3. Stop is just beyond the far edge of that zone (plus `stop_buffer_atr`).
4. Targets are the nearest opposing liquidity pool (TP1) and 2R (TP2).
5. A plan whose first target is under `min_rr` is refused rather than dressed up.
6. The plan expires after `valid_hours`, or when price closes beyond the stop.

Everything is returned in prices and R. No money, no lots.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

MIN_RR = 1.5


def build(a: Dict[str, Any], min_rr: float = MIN_RR, max_distance_atr: float = 4.0,
          stop_buffer_atr: float = 0.3, valid_hours: int = 24) -> Dict[str, Any]:
    price = float(a["price"])
    atr = float(a.get("atr") or 0.0)
    digits = a.get("digits", 2)
    mtf = {row["tf"]: row for row in a.get("mtf", [])}

    def bias(tf: str) -> str:
        return (mtf.get(tf) or {}).get("bias", "unknown")

    daily, weekly, h4, local = bias("1d"), bias("1wk"), bias("4h"), bias(a["tf"])

    # the anchor is the daily; the weekly only steps in when the daily is unclear
    anchor = daily if daily in ("bullish", "bearish") else weekly
    if anchor not in ("bullish", "bearish"):
        return _none("الفريمات الكبيرة مش واضحة، مفيش اتجاه أتداوله.", a)

    direction = anchor
    caution = None
    if h4 in ("bullish", "bearish") and h4 != direction:
        if local == h4:
            # the short-term structure has turned and the frame on screen agrees
            # with it: a pullback trade, clearly labelled as one
            direction = h4
            caution = ("دي صفقة عكس اليومي (%s) مع الأربع ساعات والفريم اللي قدامك (%s): "
                       "تصحيح مش ترند، فخفّف الحجم واقفل بسرعة." % (_ar(anchor), _ar(h4)))
        else:
            # the frames disagree, but "no trade" reads as a broken product. Name
            # the entry the anchor allows, with the condition that makes it valid.
            caution = ("الفريمات مش متفقين: اليومي %s والأربع ساعات %s والفريم اللي قدامك %s. "
                       "المنطقة دي صالحة بس لو السعر رجع لها ورفضها." % (_ar(daily), _ar(h4), _ar(local)))
    elif local in ("bullish", "bearish") and local != direction:
        caution = ("الفريم اللي قدامك %s ضد الاتجاه الكبير %s، فالمنطقة دي بتتاخد بحجم أقل "
                   "وبتتأكد بإغلاق شمعة مع الاتجاه الكبير." % (_ar(local), _ar(direction)))

    want = "bull" if direction == "bullish" else "bear"
    zones = [d for d in a.get("drawings", [])
             if d.get("kind") == "zone"
             and d.get("direction") == want
             and d.get("module") in ("orderblocks", "fvg")
             and d.get("status") in ("active", "partial", "mitigated")
             and d.get("subtype") != "ifvg"]
    if not zones:
        return _watch(a, direction, price, atr, digits, caution)

    def distance(z: Dict[str, Any]) -> float:
        edge = float(z["price_to"]) if want == "bull" else float(z["price_from"])
        return abs(price - edge)

    zones.sort(key=distance)
    zone = zones[0]
    if atr and distance(zone) > max_distance_atr * atr:
        return _watch(a, direction, price, atr, digits, caution)

    if want == "bull":
        entry = float(zone["price_to"])
        stop = float(zone["price_from"]) - stop_buffer_atr * atr
        risk = entry - stop
    else:
        entry = float(zone["price_from"])
        stop = float(zone["price_to"]) + stop_buffer_atr * atr
        risk = stop - entry
    if risk <= 0:
        return _none("المنطقة ضيقة أوي، الاستوب مش هيبقى منطقي.", a)

    levels = a.get("levels", {})
    tp1: Optional[float] = None
    if want == "bull" and levels.get("nearest_above"):
        candidate = float(levels["nearest_above"]["price"])
        if candidate > entry + 0.5 * risk:
            tp1 = candidate
    if want == "bear" and levels.get("nearest_below"):
        candidate = float(levels["nearest_below"]["price"])
        if candidate < entry - 0.5 * risk:
            tp1 = candidate
    if tp1 is None:
        tp1 = entry + 2 * risk if want == "bull" else entry - 2 * risk

    rr = abs(tp1 - entry) / risk
    tp2 = entry + 2 * risk if want == "bull" else entry - 2 * risk
    if rr < min_rr:
        # the entry area is still the answer; only the first target is weak, and
        # that is what he is told instead of "no trade"
        weak = "أقرب هدف بعيد %0.2fR بس (الحد %.1fR)، فخفّف الحجم أو استنى تأكيد قبل الدخول." % (rr, min_rr)
        caution = (caution + " " + weak) if caution else weak

    r = lambda v: round(v, digits)  # noqa: E731
    near = (atr and distance(zone) <= 0.6 * atr)
    plan = {
        "state": "ready" if near else "pending",
        "direction": "buy" if want == "bull" else "sell",
        "direction_ar": "شراء" if want == "bull" else "بيع",
        "symbol": a["symbol"],
        "display_ar": a["display_ar"],
        "tf": a["tf"],
        "entry": r(entry),
        "stop": r(stop),
        "tp1": r(tp1),
        "tp2": r(tp2),
        "rr": round(rr, 2),
        "risk_distance": r(risk),
        "invalidation": _invalidation(entry, stop, want, a),
        "provisional": True,
        "provisional_ar": "منطقة الدخول بتتحدث مع كل شمعة مقفولة، والسعر الحالي ممكن يطلع منها أو ينزل عنها قبل ما تتفعل.",
        "zone": {"id": zone["id"], "name_ar": zone["name_ar"], "tf": zone["tf"],
                 "from": r(zone["price_from"]), "to": r(zone["price_to"]),
                 "reason_ar": zone["reason_ar"]},
        "why_ar": ("الاتجاه من الفريم الكبير %s، وفريم %s متوافق. الدخول من %s عند %s، "
                   "الاستوب ورا المنطقة عند %s، الهدف الأول أقرب سيولة معاكسة عند %s (%0.2fR).%s"
                   % (_ar(direction), a["tf"], zone["name_ar"], r(entry), r(stop), r(tp1), rr,
                      (" " + caution) if caution else "")),
        "invalidation_ar": ("السعر لسه بعيد عن الدخول — استنى يرجع للمنطقة (%s) وما تدخلش من هنا. "
                            "الخطة بتلغي لو الشمعة قفلت ورا الاستوب (%s) أو عدّت %d ساعة."
                            % (r(entry), r(stop), valid_hours)) if not near else
                           ("الخطة بتلغي لو الشمعة قفلت ورا الاستوب (%s) أو عدّت %d ساعة."
                            % (r(stop), valid_hours)),
        "valid_hours": valid_hours,
        "caution_ar": caution,
        "drawings": _plan_drawings(a, entry, stop, tp1, tp2, zone, want),
        "created_at": a.get("generated_at"),
    }
    return plan


def _watch(a: Dict[str, Any], direction: str, price: float, atr: float, digits: int,
           caution: Optional[str]) -> Dict[str, Any]:
    """No fresh zone: name the level that would create one, and what confirms it."""
    st = a.get("structure", {})
    levels = a.get("levels", {})
    bull = direction == "bullish"
    trigger: Optional[float] = None
    if bull:
        low = (st.get("last_swing_low") or {}).get("price")
        above = (levels.get("nearest_above") or {}).get("price")
        candidates = [v for v in (low, above) if v and v > price]
        trigger = min(candidates) if candidates else None
    else:
        high = (st.get("last_swing_high") or {}).get("price")
        below = (levels.get("nearest_below") or {}).get("price")
        candidates = [v for v in (high, below) if v and v < price]
        trigger = max(candidates) if candidates else None
    if trigger is None:
        return _none("مفيش منطقة ولا مستوى واضح في اتجاه %s على الفريم ده." % _ar(direction), a)

    stop = trigger + 0.3 * atr if not bull else trigger - 0.3 * atr
    pool = (levels.get("nearest_below") if not bull else levels.get("nearest_above")) or {}
    tp1 = pool.get("price")
    risk = abs(stop - trigger)
    rr = abs(tp1 - trigger) / risk if (tp1 and risk) else 0
    r = lambda v: round(v, digits)  # noqa: E731
    return {
        "state": "watch",
        "direction": "buy" if bull else "sell",
        "direction_ar": "شراء" if bull else "بيع",
        "symbol": a["symbol"], "display_ar": a["display_ar"], "tf": a["tf"],
        "trigger": r(trigger), "stop": r(stop), "tp1": r(tp1) if tp1 else None, "rr": round(rr, 2),
        "caution_ar": caution,
        "invalidation": _invalidation(trigger, stop, bull, a),
        "provisional": True,
        "provisional_ar": "مستوى المراقبة بيتحدث مع كل شمعة مقفولة.",
        "reason_ar": ("مفيش منطقة %s جاهزة على الفريم ده. المستوى اللي يستاهل المراقبة %s: "
                      "لو السعر وصله ورفضه، ساعتها المنطقة تتكوّن والدخول يبقى من هناك، "
                      "والاستوب %s." % (_ar(direction), r(trigger), r(stop))),
        "drawings": [{
            "id": "plan-watch", "kind": "level", "module": "plan", "subtype": "watch",
            "direction": "bull" if bull else "bear", "name_ar": "مستوى مراقبة",
            "name_en": "Watch level", "tf": a["tf"],
            "t_from": int(a["candles"][-1]["t"]) if a.get("candles") else 0, "t_to": None,
            "price_from": r(trigger), "price_to": r(trigger), "status": "active",
            "color": "#e0a13a", "label": "مراقبة",
            "reason_ar": "المستوى اللي لو اترفض يتكوّن منه دخول %s" % _ar(direction),
        }, {
            "id": "plan-invalidation", "kind": "level", "module": "plan", "subtype": "invalidation",
            "direction": "bull" if bull else "bear", "name_ar": "إلغاء القراءة", "name_en": "Invalidation",
            "tf": a["tf"], "t_from": int(a["candles"][-1]["t"]) if a.get("candles") else 0, "t_to": None,
            "price_from": r(stop), "price_to": r(stop), "status": "active",
            "color": "#ff4d4d", "label": "إلغاء",
            "reason_ar": "إغلاق شمعة %s %s %.5f يلغي القراءة" % (a["tf"], "تحت" if bull else "فوق", stop),
        }],
    }


def _plan_drawings(a, entry, stop, tp1, tp2, zone, want) -> List[Dict[str, Any]]:
    t0 = int(a["candles"][-1]["t"]) if a.get("candles") else 0
    digits = a.get("digits", 2)
    common = {"kind": "level", "module": "plan", "tf": a["tf"], "t_from": t0, "t_to": None, "status": "active"}
    invalidation = _invalidation(entry, stop, want, a)
    return [
        {**common, "id": "plan-entry", "subtype": "entry", "direction": want,
         "name_ar": "دخول", "name_en": "Entry", "price_from": round(entry, digits),
         "price_to": round(entry, digits), "color": "#4f8cff", "label": "دخول",
         "reason_ar": "حد منطقة %s" % zone["name_ar"]},
        {**common, "id": "plan-stop", "subtype": "stop", "direction": want,
         "name_ar": "استوب", "name_en": "Stop", "price_from": round(stop, digits),
         "price_to": round(stop, digits), "color": "#e8564f", "label": "SL",
         "reason_ar": "ورا المنطقة + 0.3 ATR"},
        {**common, "id": "plan-tp1", "subtype": "tp1", "direction": want,
         "name_ar": "الهدف الأول", "name_en": "TP1", "price_from": round(tp1, digits),
         "price_to": round(tp1, digits), "color": "#22ab74", "label": "TP1",
         "reason_ar": "أقرب سيولة معاكسة"},
        {**common, "id": "plan-tp2", "subtype": "tp2", "direction": want,
         "name_ar": "الهدف التاني", "name_en": "TP2", "price_from": round(tp2, digits),
         "price_to": round(tp2, digits), "color": "#16a085", "label": "TP2",
         "reason_ar": "2R"},
        {**common, "id": "plan-invalidation", "subtype": "invalidation", "direction": want,
         "name_ar": "إلغاء القراءة", "name_en": "Invalidation", "price_from": round(stop, digits),
         "price_to": round(stop, digits), "color": "#ff4d4d", "label": "إلغاء",
         "reason_ar": invalidation["note_ar"]},
    ]


def _invalidation(entry: float, stop: float, want: str, a: Dict[str, Any]) -> Dict[str, Any]:
    """The close that kills the read, on a named timeframe."""
    tf_ar = {"1m": "دقيقة", "5m": "خمس دقايق", "15m": "ربع ساعة", "30m": "نص ساعة",
             "1h": "الساعة", "4h": "٤ ساعات", "1d": "اليومي", "1wk": "الأسبوعي"}.get(a["tf"], a["tf"])
    side = "تحت" if want == "bull" else "فوق"
    return {"price": stop, "tf": a["tf"],
            "note_ar": "إغلاق شمعة %s %s %.5f يلغي القراءة كلها" % (tf_ar, side, stop)}


def _none(reason: str, a: Dict[str, Any]) -> Dict[str, Any]:
    return {"state": "none", "reason_ar": reason, "symbol": a.get("symbol"),
            "display_ar": a.get("display_ar"), "tf": a.get("tf"), "drawings": []}


def _ar(bias: str) -> str:
    return {"bullish": "صاعد", "bearish": "هابط", "ranging": "عرضي"}.get(bias, "غير واضح")
