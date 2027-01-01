"""The connected ladder: H4 -> H1 -> M15, read as one story, reported once.

The rules are fixed and each one can be checked against the chart:

* 4h answers direction: its structure bias, the strong block it is respecting,
  the big liquidity around price, and whether price sits in premium or discount.
* 1h answers location: the newest break, the sweep, and the block or gap that
  price would come back to.
* 15m answers the trade: the zone to enter, the close that kills the read, and
  the liquidity it is aiming at.
* When a frame disagrees, the report says so and the entry becomes conditional.
  The disagreement is never hidden and never quietly resolved in the text.

No price is invented here. Every number comes from the per-frame analysis that
was computed on closed candles; a level that is not on the chart is not in the
report, and a missing piece is named as missing instead of filled with a guess.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

LADDER = ["4h", "1h", "15m"]

TF_AR = {"1m": "دقيقة", "5m": "خمس دقايق", "15m": "ربع ساعة", "30m": "نص ساعة",
         "1h": "الساعة", "4h": "٤ ساعات", "1d": "اليومي", "1wk": "الأسبوعي"}

BIAS_AR = {"bullish": "صاعد", "bearish": "هابط", "ranging": "عرضي", "unknown": "غير واضح"}

ZONE_AR = {"ob": "بلوك أوامر", "breaker": "بريكـر", "mitigation": "بلوك تعويضي",
           "fvg": "فجوة سعرية", "ote": "منطقة OTE", "ifvg": "فجوة معكوسة",
           "eqh": "قمم متساوية", "eql": "قيعان متساوية"}

WATCH_AR = {"bull": "مستوى مراقبة للشراء", "bear": "مستوى مراقبة للبيع"}


def _n(v: Any, d: int) -> Optional[float]:
    try:
        return round(float(v), d)
    except (TypeError, ValueError):
        return None


def _mid(dr: Dict[str, Any]) -> float:
    a = dr.get("price_from") or 0
    b = dr.get("price_to")
    b = a if b is None else b
    return (float(a) + float(b)) / 2.0


def _band(dr: Dict[str, Any]) -> tuple:
    a = float(dr.get("price_from") or 0)
    b = dr.get("price_to")
    b = a if b is None else float(b)
    return (min(a, b), max(a, b))


def _dist(price: float, dr: Dict[str, Any]) -> float:
    lo, hi = _band(dr)
    if lo <= price <= hi:
        return 0.0
    return min(abs(price - lo), abs(price - hi))


def _frame_bias(a: Dict[str, Any], tf: str) -> Dict[str, Any]:
    st = a.get("structure") or {}
    bias = st.get("trend") or "ranging"
    evs = st.get("events") or []
    ev = evs[-1] if evs else None
    return {
        "tf": tf,
        "tf_ar": TF_AR.get(tf, tf),
        "bias": bias,
        "bias_ar": BIAS_AR.get(bias, bias),
        "event": (ev or {}).get("type"),
        "event_dir": (ev or {}).get("direction"),
        "event_level": (ev or {}).get("level"),
        "note_ar": _bias_note(bias, ev),
    }

def _bias_note(bias: str, ev: Optional[Dict[str, Any]], d: int = 2) -> str:
    word = BIAS_AR.get(bias, bias)
    if not ev:
        return "الهيكل %s، ومفيش كسر مسجّل على الفريم ده." % word
    kind = "كسر هيكل" if ev.get("type") == "BOS" else "تغير طابع"
    side = "صاعد" if ev.get("direction") == "bull" else "هابط"
    return "الهيكل %s، وآخر حدث %s %s عند %s." % (word, kind, side, _fmt(ev.get("level"), d))


def _entry_side_ok(dr: Dict[str, Any], price: float, want: str, atr: float) -> bool:
    """A zone is an entry only if price has to come back to it, not chase it.

    Selling from a zone that sits below price is chasing a move that already
    happened; the same zone is a target then, not an entry.
    """
    lo, hi = _band(dr)
    slack = 0.1 * atr if atr else 0.0
    return hi >= price - slack if want == "bear" else lo <= price + slack


def _zone_candidates(a: Dict[str, Any], want: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for dr in a.get("drawings") or []:
        if dr.get("kind") != "zone":
            continue
        if dr.get("direction") != want:
            continue
        if dr.get("module") not in ("orderblocks", "fvg", "ranges"):
            continue
        if dr.get("subtype") == "ifvg":
            continue
        if dr.get("status") not in ("active", "partial", "mitigated"):
            continue
        # a weekly or daily zone merged onto the entry frame is context, not an
        # entry: a 15m trade cannot be entered off a level that far away
        if dr.get("from_frame") in ("1d", "1wk"):
            continue
        out.append(dr)
    out.sort(key=lambda dr: _dist(float(a.get("price") or 0), dr))
    return out


def _strong_block(a: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    blocks = [dr for dr in a.get("drawings") or []
              if dr.get("kind") == "zone"
              and dr.get("module") == "orderblocks"
              and dr.get("subtype") in ("ob", "breaker", "mitigation")
              and dr.get("status") in ("active", "partial", "mitigated")]
    blocks.sort(key=lambda dr: _dist(float(a.get("price") or 0), dr))
    return blocks[0] if blocks else None


def _liquidity_targets(a: Dict[str, Any], want: str, trigger: Optional[float], price: float, d: int,
                       atr: float = 0.0, limit: int = 2) -> List[Dict[str, Any]]:
    """Liquidity in front of the trade: pools and session extremes, nearest first.

    "In front" is measured from both the entry and the price on screen: a pool
    between the entry and the current price is already behind the trade, and a
    pool closer than one ATR is noise next to the entry. Both are dropped
    rather than printed as a target.
    """
    ref = float(trigger) if trigger is not None else float(price)
    edge = ref if want == "bear" else ref
    found: List[Dict[str, Any]] = []
    seen: List[float] = []

    def add(item: Dict[str, Any]) -> None:
        p = item.get("price")
        if p is None:
            return
        p = float(p)
        if any(abs(p - s) < 1e-9 for s in seen):
            return
        seen.append(p)
        found.append(item)

    for dr in a.get("drawings") or []:
        sub = dr.get("subtype")
        if dr.get("module") not in ("liquidity", "sessions"):
            continue
        if sub in ("bsl", "pdh", "pwh", "eqh"):
            add({"price": dr.get("price_from"), "name_ar": dr.get("name_ar") or "سيولة فوق",
                 "kind": "liquidity", "label": dr.get("label") or "BSL"})
        elif sub in ("ssl", "pdl", "pwl", "eql"):
            add({"price": dr.get("price_from"), "name_ar": dr.get("name_ar") or "سيولة تحت",
                 "kind": "liquidity", "label": dr.get("label") or "SSL"})

    def in_front(item: Dict[str, Any]) -> bool:
        p = float(item["price"])
        gap = abs(p - edge)
        if atr and gap < 0.8 * atr:
            return False
        if want == "bull":
            return p > max(edge, price)
        return p < min(edge, price)

    found = [x for x in found if in_front(x)]
    found.sort(key=lambda x: abs(float(x["price"]) - edge))
    return [{"price": _n(x["price"], d), "name_ar": x["name_ar"], "label": x.get("label")}
            for x in found[:limit]]


def _market_note(entry: Dict[str, Any]) -> Optional[str]:
    """Is the market open right now? A weekend plan is last week's plan.

    Gold and forex stop on Friday evening and restart on Sunday night (UTC).
    Saying nothing about that makes a Friday read look like it is live on
    Sunday morning, which is the kind of stale claim that costs money.
    """
    from datetime import datetime, timezone

    raw = ((entry.get("basis") or {}).get("server_time")) or ""
    try:
        now = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    wd = now.weekday()  # Monday 0 .. Sunday 6
    hour = now.hour + now.minute / 60.0
    if wd == 4 and hour >= 20.0:
        return ("السوق بيقفل النهاردة بعد ساعات (الجمعة)، فالقراءة دي عن آخر حركة قبل الإغلاق "
                "ولازم تتجدد أول ما يفتح يوم الأحد.")
    if wd == 5 or (wd == 6 and hour < 22.0):
        return ("السوق مقفول دلوقتي (نهاية الأسبوع)، فالتحليل ده مبني على آخر إغلاق يوم الجمعة "
                "والخطة بتتحدث بعد الافتتاح يوم الأحد. أي سعر بتشوفه هنا مش بيتحرك.")
    if wd == 6 and hour >= 22.0:
        return "السوق بيفتح بعد ساعات قليلة، والقراءة دي مبنية على آخر إغلاق قبل الافتتاح."
    return None


def build(frames: Dict[str, Dict[str, Any]], entry_tf: str = "15m",
          week_context: bool = False) -> Dict[str, Any]:
    """One report out of the per-frame analyses of the ladder."""
    have = {tf: a for tf, a in (frames or {}).items() if a}
    entry = have.get(entry_tf) or next(iter(have.values()), None)
    if not entry:
        return {"ok": False, "text_ar": "مفيش تحليل أكمله دلوقتي.", "direction": "none"}

    d = int(entry.get("digits") or 2)
    price = float(entry.get("price") or 0)
    atr = float(entry.get("atr") or 0)
    tf_name = TF_AR.get(entry_tf, entry_tf)

    biases = [_frame_bias(a, tf) for tf, a in ((tf, have[tf]) for tf in LADDER if tf in have)]
    by_tf = {b["tf"]: b for b in biases}
    h4, h1, m15 = by_tf.get("4h"), by_tf.get("1h"), by_tf.get(entry_tf)

    # ---- direction: the biggest frame that has an opinion, in ladder order
    direction = "none"
    for src in (h4, h1, m15):
        if src and src["bias"] in ("bullish", "bearish"):
            direction = src["bias"]
            break
    want = {"bullish": "bull", "bearish": "bear"}.get(direction, "")

    # ---- 4h: the story, the strong block, the big liquidity, premium/discount
    a4 = have.get("4h") or {}
    block4 = _strong_block(a4) if a4 else None
    pd = ((a4.get("levels") or {}).get("premium_discount") if a4 else None) or \
         ((entry.get("levels") or {}).get("premium_discount"))
    rng = ((a4.get("levels") or {}).get("range") if a4 else None) or \
          ((entry.get("levels") or {}).get("range"))

    # ---- 1h: the newest break and the zone price would come back to
    a1 = have.get("1h") or {}
    block1 = None
    if a1 and want:
        cand = _zone_candidates(a1, want)
        block1 = cand[0] if cand else None

    # ---- 15m: the zone to enter, or the level that would create one
    zone: Optional[Dict[str, Any]] = None
    conditional = False
    if want:
        cands = [z for z in _zone_candidates(entry, want) if _entry_side_ok(z, price, want, atr)]
        near = [z for z in cands if atr == 0 or _dist(price, z) <= 3.0 * atr]
        if near:
            zone = near[0]
        elif block1 is not None and _entry_side_ok(block1, price, want, atr):
            # the 1h zone is the location, the 15m has not printed it yet: the
            # entry is conditional and the report says which frame it came from
            zone = dict(block1)
            zone["from_frame"] = "1h"
            conditional = True
        elif cands:
            zone = cands[0]
            conditional = True

    if zone is not None:
        lo, hi = _band(zone)
        entry_from, entry_to = lo, hi
        entry_kind = "zone"
        zone_name = "%s على %s" % (ZONE_AR.get(zone.get("subtype"), "منطقة"),
                                   TF_AR.get(zone.get("from_frame") or entry_tf, entry_tf))
        # the near edge is where he acts: a sell from the bottom of a bearish
        # zone, a buy from the top of a bullish one, and price itself inside it
        if want == "bear":
            trigger = price if price >= lo else lo
        else:
            trigger = price if price <= hi else hi
    else:
        st = entry.get("structure") or {}
        lv = entry.get("levels") or {}
        trigger = None
        if want == "bear":
            high = (st.get("last_swing_high") or {}).get("price")
            above = (lv.get("nearest_above") or {}).get("price")
            # a swing high is a level structure defends; a pool that was already
            # swept is a weaker thing to watch, so the swing wins when it is close
            if high and float(high) > price and (atr == 0 or float(high) - price <= 2.5 * atr):
                trigger = float(high)
            else:
                pool = [v for v in (high, above) if v and float(v) > price]
                trigger = min(pool) if pool else None
        elif want == "bull":
            low = (st.get("last_swing_low") or {}).get("price")
            below = (lv.get("nearest_below") or {}).get("price")
            if low and float(low) < price and (atr == 0 or price - float(low) <= 2.5 * atr):
                trigger = float(low)
            else:
                pool = [v for v in (low, below) if v and float(v) < price]
                trigger = max(pool) if pool else None
        entry_from = entry_to = trigger
        entry_kind = "level"
        zone_name = WATCH_AR.get(want, "مستوى مراقبة")
        conditional = True

    # ---- invalidation: the close that kills the read, above a sell and below a buy
    # the stop also keeps a floor of one ATR from the trigger: a level with a
    # two-tick stop is not a plan, it is a coin flip dressed as one
    st = entry.get("structure") or {}
    inv: Optional[float] = None
    if want == "bear":
        base = _band(zone)[1] if zone is not None else price
        cands = [base]
        hi_swing = (st.get("last_swing_high") or {}).get("price")
        if hi_swing and float(hi_swing) > base and (atr == 0 or float(hi_swing) - base <= 2.0 * atr):
            cands.append(float(hi_swing))
        inv = max(cands) + 0.3 * atr
        if trigger is not None and atr:
            inv = max(inv, float(trigger) + 1.0 * atr)
    elif want == "bull":
        base = _band(zone)[0] if zone is not None else price
        cands = [base]
        lo_swing = (st.get("last_swing_low") or {}).get("price")
        if lo_swing and float(lo_swing) < base and (atr == 0 or base - float(lo_swing) <= 2.0 * atr):
            cands.append(float(lo_swing))
        inv = min(cands) - 0.3 * atr
        if trigger is not None and atr:
            inv = min(inv, float(trigger) - 1.0 * atr)

    # ---- targets: the liquidity in front of the trade, from the entry frame
    targets = _liquidity_targets(entry, want, trigger, price, d, atr=atr, limit=2) if want else []

    # ---- reward against risk, only when both sides are real numbers
    rr: Optional[float] = None
    if inv is not None and trigger is not None and targets and targets[0].get("price") is not None:
        risk = abs(float(trigger) - float(inv))
        reward = abs(float(targets[0]["price"]) - float(trigger))
        rr = round(reward / risk, 2) if risk > 0 else None

    # ---- the setup sentence: what has to happen, on which frame
    setup_ar, trigger_state = _setup(entry, want, zone, trigger if trigger is not None else price,
                                     price, atr, d, conditional, tf_name)

    # ---- reasons, conflicts, uncertainty
    reasons = _reasons(h4, h1, m15, block4, block1, zone, d, entry_tf)
    conflicts = _conflicts(h4, h1, m15, want, pd, conditional, zone, entry_tf)
    if rr is not None and rr < 1.5:
        conflicts.append("الهدف الأول قريب (%sR): العائد مقابل الخطر ضعيف، والأفضل تستنى هدف أبعد "
                         "أو دخول أحسن قبل ما تتنفذ." % rr)
    uncertainty = _uncertainty(entry, frames)
    market = _market_note(entry)
    if week_context:
        uncertainty.insert(0, "الطلب عن بداية الأسبوع الجديد: السوق بيقفل مساء الجمعة ويفتح مساء الأحد، "
                              "فالخطة دي عن آخر شغل قبل الإغلاق، وأول ما يفتح الأسبوع لازم تتجدد "
                              "لأن السعر بيفتح على فجوة في الغالب.")
    if market:
        uncertainty.insert(0, market)

    report = {
        "ok": True,
        "symbol": entry.get("symbol"),
        "display_ar": entry.get("display_ar"),
        "entry_tf": entry_tf,
        "entry_tf_ar": tf_name,
        "digits": d,
        "price": _n(price, d),
        "atr": _n(atr, d),
        "direction": {"bullish": "buy", "bearish": "sell"}.get(direction, "none"),
        "direction_ar": {"bullish": "شراء", "bearish": "بيع"}.get(direction, "لا اتجاه"),
        "direction_bias": direction,
        "bias": biases,
        "setup_ar": setup_ar,
        "trigger_state": trigger_state,
        "entry": {
            "from": _n(entry_from, d),
            "to": _n(entry_to, d),
            "trigger": _n(trigger, d),
            "kind": entry_kind,
            "name_ar": zone_name,
            "conditional": bool(conditional),
        },
        "invalidation": {"price": _n(inv, d),
                         "note_ar": _invalidation_note(inv, want, tf_name, d)},
        "targets": targets,
        "rr": rr,
        "reasons": reasons,
        "conflicts": conflicts,
        "uncertainty": uncertainty,
        "market_ar": market,
        "range": {"premium_discount": pd,
                  "low": _n((rng or {}).get("low"), d),
                  "high": _n((rng or {}).get("high"), d),
                  "eq": _n((rng or {}).get("eq"), d)} if rng else {"premium_discount": pd},
    }
    report["text_ar"] = _text(report)
    return report


def _setup(a: Dict[str, Any], want: str, zone: Optional[Dict[str, Any]], trigger: Optional[float],
           price: float, atr: float, d: int, conditional: bool, tf_name: str) -> tuple:
    """What has to happen on the entry frame before the trade is live."""
    if not want:
        return ("مفيش اتجاه واضح على الفريمات التلاتة، فالقراءة دي مراقبة مستويات "
                "مش صفقة. استنى ٤ ساعات ياخد اتجاه واضح الأول."), "wait"
    side = "فوق" if want == "bull" else "تحت"
    sweeps = (a.get("levels") or {}).get("sweeps") or []
    swept = [s for s in sweeps if (s.get("side") == "ssl" and want == "bull")
             or (s.get("side") == "bsl" and want == "bear")]
    evs = (a.get("structure") or {}).get("events") or []
    last = evs[-1] if evs else None
    choch = last and last.get("type") == "CHoCH" and last.get("direction") == want
    if zone is not None and not conditional and atr and _dist(price, zone) <= 0.6 * atr:        return ("السعر جوه منطقة الدخول دلوقتي على %s. الدخول يتفعل بإغلاق شمعة %s "
                "في اتجاه الصفقة، والاستوب ورا المنطقة." % (tf_name, tf_name)), "at_zone"
    if swept and choch:
        return ("على %s حصل كنس سيولة %s وبعده تغير طابع %s، وده تأكيد الدخول. "
                "الشرط: إغلاق شمعة %s %s مستوى الكسر."
                % (tf_name, "تحت" if want == "bull" else "فوق",
                   "صاعد" if want == "bull" else "هابط", tf_name, side)), "confirmed"
    if choch:
        return ("على %s فيه تغير طابع %s جديد. الشرط: إغلاق شمعة %s %s مستوى الكسر، "
                "والدخول من أقرب منطقة %s." % (tf_name, "صاعد" if want == "bull" else "هابط",
                                                tf_name, side, tf_name)), "confirmed"
    if zone is not None:
        lo, hi = _band(zone)
        return ("السعر لسه بره المنطقة. الشرط: يرجع لمنطقة %s بين %s و %s ويقفل شمعة %s "
                "في اتجاه الصفقة، وساعتها الدخول يتفعل."
                % (ZONE_AR.get(zone.get("subtype"), "الدخول"), _fmt(lo, d), _fmt(hi, d), tf_name)), "waiting"
    return ("مفيش منطقة جاهزة على %s. الشرط: السعر يوصل مستوى المراقبة %s ويرفضه بإغلاق "
            "شمعة %s، وساعتها المنطقة تتكوّن."
            % (tf_name, _fmt(trigger if trigger is not None else price, d), tf_name)), "waiting"


def _reasons(h4, h1, m15, block4, block1, zone, d: int, entry_tf: str) -> List[str]:
    out: List[str] = []
    if h4:
        line = "٤ ساعات: الاتجاه %s" % h4["bias_ar"]
        if h4.get("event"):
            line += "، وآخر %s %s عند %s" % (
                "كسر هيكل" if h4["event"] == "BOS" else "تغير طابع",
                "صاعد" if h4["event_dir"] == "bull" else "هابط", _fmt(h4["event_level"], d))
        if block4 is not None:
            lo, hi = _band(block4)
            line += "، وأقوى %s بين %s و %s" % (ZONE_AR.get(block4.get("subtype"), "منطقة"),
                                                _fmt(lo, d), _fmt(hi, d))
        out.append(line + ".")
    if h1:
        line = "الساعة: الاتجاه %s" % h1["bias_ar"]
        if h1.get("event"):
            line += "، وآخر %s %s" % ("كسر هيكل" if h1["event"] == "BOS" else "تغير طابع",
                                      "صاعد" if h1["event_dir"] == "bull" else "هابط")
        if block1 is not None:
            lo, hi = _band(block1)
            line += "، والمنطقة اللي يرجع لها بين %s و %s" % (_fmt(lo, d), _fmt(hi, d))
        out.append(line + ".")
    if m15:
        line = "%s: الاتجاه %s" % (TF_AR.get(entry_tf, entry_tf), m15["bias_ar"])
        if zone is not None:
            lo, hi = _band(zone)
            line += "، ومنطقة الدخول بين %s و %s" % (_fmt(lo, d), _fmt(hi, d))
        out.append(line + ".")
    return out


def _conflicts(h4, h1, m15, want: str, pd, conditional: bool, zone, entry_tf: str) -> List[str]:
    out: List[str] = []
    if h4 and h1 and h4["bias"] in ("bullish", "bearish") and h1["bias"] in ("bullish", "bearish") \
            and h4["bias"] != h1["bias"]:
        out.append("تعارض بين ٤ ساعات (%s) والساعة (%s): الانحياز من الفريم الأكبر، "
                   "والدخول شرطي لحد ما الساعة تتفق معاه." % (h4["bias_ar"], h1["bias_ar"]))
    if m15 and want and m15["bias"] in ("bullish", "bearish") \
            and ((want == "bull" and m15["bias"] == "bearish") or (want == "bear" and m15["bias"] == "bullish")):
        out.append("فريم الدخول %s عكس الانحياز، فالتأكيد إلزامي والصفقة بحجم أقل."
                   % TF_AR.get(entry_tf, entry_tf))
    if want == "bull" and pd == "premium":
        out.append("السعر في بريميوم على الفريم الكبير، والشراء من فوق النص أضعف: "
                   "الأفضل انتظار رجوع للديسكاونت أو منطقة واضحة.")
    if want == "bear" and pd == "discount":
        out.append("السعر في ديسكاونت على الفريم الكبير، والبيع من تحت النص أضعف: "
                   "الأفضل انتظار رجوع للبريميوم أو منطقة واضحة.")
    if conditional and zone is not None and zone.get("from_frame"):
        out.append("منطقة الدخول متاخدة من فريم %s لأن %s لسه مكوّنش منطقة، "
                   "فالتفعيل محتاج تأكيد على فريم الدخول."
                   % (TF_AR.get(zone.get("from_frame"), zone.get("from_frame")),
                      TF_AR.get(entry_tf, entry_tf)))
    return out

def _uncertainty(entry: Dict[str, Any], frames: Dict[str, Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    src = entry.get("source") or {}
    kind = src.get("kind")
    if kind and kind != "live":
        out.append("البيانات اللي على الشارت مش حية (%s)، والقراءة دي مبنية عليها."
                   % (src.get("note") or kind))
    for w in (entry.get("warnings") or [])[:2]:
        out.append(w)
    missing = [TF_AR.get(tf, tf) for tf in LADDER if tf not in frames]
    if missing:
        out.append("مفيش بيانات كافية على فريم %s، فالقراءة مبنية على باقي الفريمات."
                   % "، ".join(missing))
    out.append("كل المستويات محسوبة على شموع مقفولة، والشمعة اللي بتتكوّن مش بتغيّر القراءة.")
    return out


def _invalidation_note(inv: Optional[float], want: str, tf_name: str, d: int) -> str:
    if inv is None:
        return "مفيش مستوى إبطال واضح على الفريم ده دلوقتي."
    side = "فوق" if want == "bear" else "تحت"
    return "إغلاق شمعة %s %s %s يلغي القراءة كلها." % (tf_name, side, _fmt(inv, d))


def _fmt(v: Any, d: int) -> str:
    if v is None:
        return "—"
    try:
        return "{:,.{d}f}".format(float(v), d=d)
    except (TypeError, ValueError):
        return "—"


def _text(r: Dict[str, Any]) -> str:
    """The report said once, in his language, in the order he asked for."""
    d = r["digits"]
    lines: List[str] = []
    head = "التقرير النهائي على %s: الاتجاه %s." % (r.get("display_ar") or "", r["direction_ar"])
    lines.append(head)
    if r.get("market_ar"):
        lines.append(r["market_ar"])
    for b in r.get("bias") or []:
        lines.append("• %s: %s. %s" % (b["tf_ar"], b["bias_ar"], b.get("note_ar") or ""))
    lines.append("الإعداد: " + r["setup_ar"])
    e = r.get("entry") or {}
    if e.get("from") is not None:
        if e.get("kind") == "zone" and e.get("from") != e.get("to"):
            lines.append("منطقة الدخول: %s بين %s و %s%s." % (
                e.get("name_ar") or "منطقة", _fmt(e.get("from"), d), _fmt(e.get("to"), d),
                " (شرطية)" if e.get("conditional") else ""))
        else:
            lines.append("الدخول: %s عند %s%s." % (
                e.get("name_ar") or "مستوى", _fmt(e.get("trigger") or e.get("from"), d),
                " (شرطي)" if e.get("conditional") else ""))
    inv = r.get("invalidation") or {}
    if inv.get("price") is not None:
        lines.append("الإبطال: " + inv["note_ar"])
    tg = r.get("targets") or []
    if tg:
        lines.append("أهداف السيولة: " + "، ".join(
            "%s عند %s" % (t.get("name_ar") or "سيولة", _fmt(t.get("price"), d)) for t in tg) + ".")
    else:
        lines.append("أهداف السيولة: مفيش مستوى سيولة واضح قدام الحركة على الفريم ده.")
    if r.get("rr"):
        lines.append("الهدف الأول مقابل الخطر: %sR." % r["rr"])
    if r.get("conflicts"):
        lines.append("تعارضات: " + " ".join(r["conflicts"]))
    if r.get("uncertainty"):
        lines.append("عدم يقين: " + " ".join(r["uncertainty"][:2]))
    return "\n".join(lines)
