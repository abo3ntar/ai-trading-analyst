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
    "volume": "بروفايل الحجم",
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
    # the volume profile is chart furniture, not a module he has to ask for
    enabled.add("volume")
    warnings: List[str] = []

    v = validate(data.get(tf) or [], tf)
    candles = v["candles"]
    if v["warning"]:
        warnings.append(v["warning"])
    if len(candles) < 60:
        raise ValueError("بيانات غير كافية على فريم %s (%d شمعة)" % (tf, len(candles)))

    digits = digits_for(symbol)
    price = float(candles[-1]["c"])
    # every level is decided on closed candles only. The forming candle can move
    # the close, and a level that moves after the fact is the fastest way to lose
    # a trader's trust, so it is never used to decide anything.
    basis = candles[:-1] if len(candles) > 60 else candles
    last_closed_t = int(basis[-1]["t"])
    atr = last_atr(candles, 14)
    tol = max(atr * 0.15, price * 1e-6)

    internal = structure.analyse_structure(basis, k=2, name="internal")
    external = structure.analyse_structure(basis, k=5, name="external")

    drawings: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}

    def volume_profile(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """VAH / POC / VAL from real volume-at-price over the visible window.

        Every candle's volume is spread across the price range it actually
        traded, so a wide bar does not count as one point. The value area is the
        usual seventy percent of volume around the point of control.
        """
        win = items[-60:]
        if len(win) < 12 or not any((c.get("v") or 0) > 0 for c in win):
            return []
        lo = min(float(c["l"]) for c in win)
        hi = max(float(c["h"]) for c in win)
        if hi <= lo:
            return []
        bins = 40
        step = (hi - lo) / bins
        hist = [0.0] * bins
        for c in win:
            v = float(c.get("v") or 0)
            if v <= 0:
                continue
            a = max(0, min(bins - 1, int((float(c["l"]) - lo) / step)))
            b = max(0, min(bins - 1, int((float(c["h"]) - lo) / step)))
            share = v / (b - a + 1)
            for i in range(a, b + 1):
                hist[i] += share
        total = sum(hist)
        if total <= 0:
            return []
        poc_i = max(range(bins), key=lambda i: hist[i])
        chosen = {poc_i}
        acc = hist[poc_i]
        left = right = poc_i
        while acc < total * 0.70 and (left > 0 or right < bins - 1):
            lv = hist[left - 1] if left > 0 else -1
            rv = hist[right + 1] if right < bins - 1 else -1
            if rv >= lv:
                right += 1
                acc += hist[right]
                chosen.add(right)
            else:
                left -= 1
                acc += hist[left]
                chosen.add(left)
        val = lo + min(chosen) * step
        vah = lo + (max(chosen) + 1) * step
        poc = lo + (poc_i + 0.5) * step
        t0, t1 = int(win[0]["t"]), int(win[-1]["t"])
        out = []
        for sub, price_at, name, label in (
            ("vah", vah, "أعلى منطقة القيمة", "VAH"),
            ("poc", poc, "نقطة التحكم", "POC"),
            ("val", val, "أدنى منطقة القيمة", "VAL"),
        ):
            out.append({
                "id": "vol-%s-%s" % (sub, tf), "kind": "level", "module": "volume", "subtype": sub,
                "direction": "neutral", "name_ar": name, "name_en": label, "tf": tf,
                "t_from": t0, "t_to": t1, "price_from": price_at, "price_to": price_at,
                "status": "active",
                "reason_ar": "بروفايل الحجم على آخر %d شمعة: %s عند %.2f" % (len(win), label, price_at),
                "color": "#95a5a6", "label": label,
            })
        return out


    def add(items: List[Dict[str, Any]], module: str) -> None:
        if module not in enabled:
            return
        for d in items:
            d["digits"] = digits
        drawings.extend(items)
        counts[module] = counts.get(module, 0) + len(items)

    # the blocks are chosen from the breaks, so the list exists even when the
    # structure layer itself is switched off
    main_events = list(external["events"])

    if "structure" in enabled:
        window_start = candles[-chart_limit]["t"] if len(candles) > chart_limit else candles[0]["t"]

        def spread(events, cap):
            # the newest sixteen all sit at the right edge; the labels have to
            # spread across the waves that are actually on screen
            items = [e for e in events if int(e["t"]) >= int(window_start)]
            if len(items) <= cap:
                return items
            step = len(items) / float(cap)
            return [items[min(len(items) - 1, int(i * step))] for i in range(cap)]

        # every structural break on the frame is drawn: the inducement is
        # liquidity taken afterwards, not a condition for calling a break a BOS
        evs = []
        for ev in main_events:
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
        # every break that happened inside the candles on screen, not only the
        # newest six: a chart that shows two weeks of waves must label those
        # waves, otherwise the BOS names stop where the history stops
        shown_events = main_events
        for ev in shown_events:
            # a break is a diagonal from the swing that was broken to the candle
            # that broke it, the way a hand draws it: not a horizontal level
            lines.append({
                "id": "lvl-%s-%s-%s" % (ev["type"].lower(), ev["structure"], ev["t"]),
                "kind": "trendline", "module": "structure", "subtype": ev["type"].lower(),
                "direction": ev["direction"],
                "name_ar": "خط كسر الهيكل" if ev["type"] == "BOS" else "خط تغير الطابع",
                "name_en": ev["type"], "tf": tf,
                # from the swing that was broken to the point that broke it, and
                # it stops there: one short diagonal, no extension
                "p1": {"t": ev.get("level_t", ev["t"]), "price": ev["level"]},
                # horizontal at the broken level, running to the candle that broke it
                "p2": {"t": ev["t"], "price": ev["level"]},
                "t_from": ev.get("level_t", ev["t"]), "t_to": ev["t"],
                "price_from": ev["level"], "price_to": ev.get("break_price", ev["level"]),
                "status": "confirmed", "reason_ar": ev["reason_ar"],
                "color": "#2ecc71" if ev["direction"] == "bull" else "#e74c3c",
                "label": ev["type"], "from_structure": ev["structure"],
            })
        add(lines, "structure")

        # equal highs and lows: a pool of liquidity sitting at one price, named
        # the way the reference names it
        eqs = []
        for eq in (external.get("equals") or []):
            if int(eq["t"]) < int(window_start):
                continue
            eqs.append({
                "id": "eq-%s-%s-%d" % (eq["type"].lower(), tf, eq["t"]),
                "kind": "level", "module": "structure", "subtype": eq["type"].lower(),
                "direction": eq["direction"],
                "name_ar": "قمم متساوية" if eq["type"] == "EQH" else "قيعان متساوية",
                "name_en": eq["type"], "tf": tf,
                "t_from": eq["t_from"], "t_to": eq["t"],
                "price_from": eq["price"], "price_to": eq["price"],
                "status": "confirmed",
                "reason_ar": "قمتين أو قاعين عند نفس السعر: سيولة مستنية عند المستوى ده",
                "color": "#ef5350" if eq["type"] == "EQH" else "#26a69a",
                "label": eq["type"],
            })
        add(eqs, "structure")

        # the internal structure: the same breaks on the smaller swings, drawn
        # small and quiet the way the reference puts them on every wave
        minors = []
        for ev in (internal.get("events") or [])[-60:]:
            if int(ev["t"]) < int(window_start):
                continue
            minors.append({
                "id": "min-%s-%s" % (ev["type"].lower(), ev["t"]),
                "kind": "label", "module": "structure", "subtype": ev["type"].lower(),
                "direction": ev["direction"], "minor": True,
                "name_ar": "كسر داخلي", "name_en": ev["type"], "tf": tf,
                "t_from": ev["t"], "t_to": None,
                "price_from": ev["level"], "price_to": ev["level"],
                "status": "confirmed", "reason_ar": ev["reason_ar"],
                "color": "#26a69a" if ev["direction"] == "bull" else "#ef5350",
                "label": ev["type"],
            })
        add(minors, "structure")

    # the swing-to-swing line a trader draws by hand: high, low, high...
    zig = []
    pts = internal["pivots"][-12:]
    if len(pts) >= 3:
        zig.append({
            "id": "zig-%s" % tf, "kind": "zigzag", "module": "structure", "subtype": "zigzag",
            "direction": "neutral", "name_ar": "خط القمم والقيعان", "name_en": "Swing line", "tf": tf,
            "t_from": int(pts[0]["t"]), "t_to": int(pts[-1]["t"]),
            "price_from": float(pts[0]["price"]), "price_to": float(pts[-1]["price"]),
            "points": [{"t": int(p["t"]), "price": float(p["price"]), "label": p.get("label") or ""} for p in pts],
            "status": "active", "color": "#d8e0ee", "label": None,
            "reason_ar": "خط واصل بين آخر %d قمم وقيعان، وكل قمة/قاع معلّمة HH أو HL أو LH أو LL" % len(pts),
        })
    add(zig, "structure")

    # the block that matters is the one that produced a main-structure break,
    # not every block the internal waves left behind
    ob = zones.detect_order_blocks(basis, main_events[-5:] if main_events else external["events"][-5:], tf, max_blocks=4)
    add(ob, "orderblocks")

    fvg = zones.detect_fvg(basis, tf)
    add(fvg, "fvg")

    liq = liquidity.detect_liquidity(basis, internal["pivots"], tf)
    add(liq["drawings"], "liquidity")

    # buy-side and sell-side liquidity as levels a trader can see above and below price
    last_t = last_closed_t
    extra: List[Dict[str, Any]] = []
    above, below = liq.get("nearest_above"), liq.get("nearest_below")
    if above:
        extra.append({"id": "bsl-%s" % tf, "kind": "level", "module": "liquidity", "subtype": "bsl",
                      "direction": "bull", "name_ar": "سيولة شرائية فوق السعر", "name_en": "Buy-side liquidity",
                      "tf": tf, "t_from": int(above["t"]), "t_to": last_t,
                      "price_from": above["price"], "price_to": above["price"],
                      "status": "active", "label": "BSL",
                      "reason_ar": "أقرب قمة فيها سيولة فوق السعر عند %.5f - هدف طبيعي للحركة الصاعدة" % above["price"],
                      "color": "#3498db"})
    if below:
        extra.append({"id": "ssl-%s" % tf, "kind": "level", "module": "liquidity", "subtype": "ssl",
                      "direction": "bear", "name_ar": "سيولة بيعية تحت السعر", "name_en": "Sell-side liquidity",
                      "tf": tf, "t_from": int(below["t"]), "t_to": last_t,
                      "price_from": below["price"], "price_to": below["price"],
                      "status": "active", "label": "SSL",
                      "reason_ar": "أقرب قاع فيه سيولة تحت السعر عند %.5f - هدف طبيعي للحركة الهابطة" % below["price"],
                      "color": "#e67e22"})
    add(extra, "liquidity")

    pd = levels.premium_discount(external, price, tf)
    add(pd["drawings"], "ranges")

    daily = data.get("1d") or []
    weekly = data.get("1wk") or []
    ses = levels.previous_extremes(daily, weekly, tf) + levels.session_levels(basis, tf)
    add(ses, "sessions")

    live_obs = [d for d in ob if d.get("status") in ("active", "mitigated")]
    if live_obs:
        poi = min(live_obs, key=lambda d: abs((d["price_from"] + d["price_to"]) / 2 - price))
        mid = (poi["price_from"] + poi["price_to"]) / 2
        add([{"id": "po-%s" % tf, "kind": "level", "module": "orderblocks", "subtype": "po",
              "direction": poi["direction"], "name_ar": "منطقة الاهتمام PO", "name_en": "Point of interest",
              "tf": tf, "t_from": poi["t_from"], "t_to": last_t,
              "price_from": mid, "price_to": mid, "status": "active", "label": "PO",
              "reason_ar": "منتصف أقرب بلوك أوامر حي للسعر (%.5f - %.5f) - أول منطقة يرتد منها أو يكسرها" % (poi["price_from"], poi["price_to"]),
              "color": "#9b59b6"}], "orderblocks")

    sr_levels = sr.support_resistance(internal["pivots"], price, tf, tol)
    tl = sr.trendlines(basis, internal["pivots"], tf) + sr.channel(basis, internal["pivots"], tf)
    add(sr_levels + tl, "sr")

    ind = sr.indicator_pack(basis)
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
        st = structure.analyse_structure(series, k=5 if frame not in ("1d", "1wk") else 10, name=frame)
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

    add(volume_profile(candles), "volume")

    drawings = finalize(drawings, price, last_t)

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
        "basis": {
            "closed_candles": len(basis),
            "last_closed_t": last_closed_t,
            "forming_t": int(candles[-1]["t"]),
            "price": price,
            "server_time": datetime.now(timezone.utc).isoformat(),
            "rule_ar": "كل المستويات محسوبة على شموع مقفولة. الشمعة اللي بتتكوّن مش بتغيّر أي مستوى.",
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


DEAD = ("invalidated", "filled", "inverted")


def _band(d: Dict[str, Any]) -> tuple:
    a = d.get("price_from")
    b = d.get("price_to", a)
    if a is None:
        return (0.0, 0.0)
    if b is None:
        b = a
    return (min(a, b), max(a, b))


def _dedupe(drawings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Collapse marks that describe the same place on the chart.

    Two order blocks whose price bands sit on top of each other are one zone
    drawn twice, not two facts. Overlap of 70% of the smaller band, in the same
    module and subtype, means one of them goes; the live, newer one stays.
    """
    out: List[Dict[str, Any]] = []
    for d in drawings:
        if d.get("kind") not in ("zone", "level") or d.get("module") == "structure":
            # a break line is a fact about a specific swing, not a band that can
            # be collapsed with a neighbour: structure is never de-duplicated here
            out.append(d)
            continue
        lo, hi = _band(d)
        dup = None
        for k in out:
            if k.get("kind") != d.get("kind") or k.get("module") != d.get("module"):
                continue
            if k.get("subtype") != d.get("subtype"):
                continue
            klo, khi = _band(k)
            smaller = min(hi - lo, khi - klo)
            overlap = min(hi, khi) - max(lo, klo)
            if smaller <= 0:
                same = abs((hi + lo) / 2 - (khi + klo) / 2) < 1e-9
            else:
                same = overlap >= 0.7 * smaller
            if same:
                dup = k
                break
        if dup is None:
            out.append(d)
            continue
        # keep the live one, and the newer one when both are live
        d_dead = d.get("status") in DEAD
        k_dead = dup.get("status") in DEAD
        if k_dead and not d_dead:
            out[out.index(dup)] = d
        elif k_dead == d_dead and (d.get("t_from") or 0) > (dup.get("t_from") or 0):
            out[out.index(dup)] = d
    return out


def finalize(drawings: List[Dict[str, Any]], price: float, last_t: int) -> List[Dict[str, Any]]:
    """Close every zone at the bar that killed it and keep only what matters.

    A chart with eight order blocks and eight gaps is as unreadable as an empty
    one, so each of those modules keeps the three live zones closest to price
    plus the two newest dead ones, and every box stops at the current bar
    instead of running off the right edge.
    """
    for d in drawings:
        if d.get("kind") == "zone" and not d.get("t_to"):
            d["t_to"] = d.get("invalidated_at") or d.get("filled_at") or last_t
        elif d.get("kind") == "level" and not d.get("t_to"):
            d["t_to"] = last_t

    keep: List[Dict[str, Any]] = []
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for d in drawings:
        if d.get("kind") == "zone" and d.get("module") in ("orderblocks", "fvg", "liquidity"):
            buckets.setdefault(d.get("module", ""), []).append(d)
        else:
            keep.append(d)
    for module, items in buckets.items():
        live = [d for d in items if d.get("status") not in DEAD]
        dead = [d for d in items if d.get("status") in DEAD]
        live.sort(key=lambda d: abs((d["price_from"] + d["price_to"]) / 2 - price))
        dead.sort(key=lambda d: d.get("t_from") or 0, reverse=True)
        if module == "orderblocks":
            # he asked twice: three or four blocks, the ones price can actually
            # react from. A block nobody is trading is noise.
            keep.extend(live[:3])
            # a block that price already left is still the block the last break
            # came from: with nothing live, the newest one stays on the chart
            if not live:
                keep.extend(dead[:1])
            continue
        # the rest of the ICT set stays; it is thinned by placement, not by count
        keep.extend(live[:7])
        keep.extend(dead[:3])
    # support/resistance and break lines: only the few that matter near price
    sr_lv = [d for d in keep if d.get("kind") == "level" and d.get("subtype") in ("support", "resistance")]
    if sr_lv:
        keep = [d for d in keep if d not in sr_lv]
        for side in ("support", "resistance"):
            items = [d for d in sr_lv if d["subtype"] == side]
            items.sort(key=lambda d: abs(d["price_from"] - price))
            keep.extend(items[:3])
    liq_lv = [d for d in keep if d.get("kind") == "level" and d.get("subtype") in ("bsl", "ssl")]
    if liq_lv:
        keep = [d for d in keep if d not in liq_lv]
        for side in ("bsl", "ssl"):
            items = [d for d in liq_lv if d["subtype"] == side]
            items.sort(key=lambda d: abs(d["price_from"] - price))
            keep.extend(items[:1])
    breaks = [d for d in keep if d.get("kind") in ("level", "trendline") and d.get("subtype") in ("bos", "choch")]
    if len(breaks) > 2:
        keep = [d for d in keep if d not in breaks]
        # he asked not to be stingy: every structural break on the frame is drawn
        keep.extend(sorted(breaks, key=lambda d: d.get("t_from") or 0)[-40:])
    # nothing is dropped for being one mark too many. Two marks that sit on the
    # same price band are the same mark twice, and that is what gets collapsed.
    keep = _dedupe(keep)
    # sessions: only the previous day's high and low
    keep = [d for d in keep if not (d.get("module") == "sessions" and d.get("subtype") not in ("pdh", "pdl"))]
    # ranges: OTE plus the equilibrium line, which is part of the read he compares
    # against. It stays one thin line and carries no tag unless there is room.
    for d in keep:
        if d.get("module") == "ranges" and d.get("subtype") == "equilibrium":
            d["label"] = ""
    # plan: the entry area and the invalidation; stop and targets live in the card
    keep = [d for d in keep if not (d.get("module") == "plan" and d.get("subtype") in ("stop", "tp1", "tp2", "watch"))]

    # internal and external structure both catch the same break: draw it once
    seen = set()
    deduped = []
    # the break line is the break; the label that shares its price is the tag.
    # Sort lines first so the line survives and the tag is what gets dropped.
    for d in sorted(keep, key=lambda x: (0 if x.get("kind") in ("level", "trendline") else 1,
                                         -(x.get("t_from") or 0))):
        if d.get("kind") in ("level", "label", "trendline") and d.get("subtype") in ("bos", "choch"):
            # a tag at the same price is one tag; a drawn break is one event, so
            # its own time is part of its identity. Two waves can break the same
            # level twice, and both of them happened.
            key = (d["subtype"], round(float(d.get("price_from") or 0), 3), d.get("direction"),
                   d.get("t_to") if d.get("kind") != "label" else (d.get("t_from") if d.get("minor") else None))
            if key in seen:
                continue
            seen.add(key)
        deduped.append(d)
    deduped.sort(key=lambda d: (d.get("t_from") or 0))

    # one sweep per chart: three "SWEEP" tags at three wicks read as noise
    sweeps_all = [d for d in deduped if d.get("label") == "SWEEP"]
    if len(sweeps_all) > 1:
        sweeps_all.sort(key=lambda d: abs(float(d.get("price_from") or 0) - price))
        drop = set(id(x) for x in sweeps_all[1:])
        deduped = [d for d in deduped if id(d) not in drop]
    # a sweep already names the level it took: the level tag underneath it is a second label on one price
    sweeps = [d for d in deduped if d.get("label") == "SWEEP"]
    if sweeps:
        drop = set()
        for lv in deduped:
            if lv.get("kind") == "level" and lv.get("subtype") in ("bsl", "ssl"):
                for sw in sweeps:
                    if abs(float(lv.get("price_from") or 0) - float(sw.get("price_from") or 0)) <= price * 0.006:
                        drop.add(id(lv))
                        break
        deduped = [d for d in deduped if id(d) not in drop]

    # break diagonals are unique drawings: cap them by recency, never fold them by price
    diag = [d for d in deduped if d.get("kind") == "trendline" and d.get("subtype") in ("bos", "choch")]
    # every wave keeps its break: the reference labels BOS and CHoCH along the
    # whole structure, not only on the last three candles
    if len(diag) > 12:
        diag.sort(key=lambda d: d.get("t_to") or d.get("t_from") or 0, reverse=True)
        drop = set(id(x) for x in diag[12:])
        deduped = [d for d in deduped if id(d) not in drop]
    # the same break caught on two swings is one break: fold repeats inside a hair of each other
    seen_break = []
    drop = set()
    # lines first, tags second: a tag must never be the reason a drawn break goes
    for d in sorted(deduped, key=lambda x: (0 if x.get("kind") in ("trendline", "level") else 1,
                                            -(x.get("t_from") or 0))):
        if d.get("kind") in ("level", "label") and d.get("subtype") in ("bos", "choch") and not d.get("minor"):
            px = float(d.get("price_from") or 0)
            if any(abs(px - p2) <= price * 0.0005 for p2 in seen_break):
                drop.add(id(d))
            else:
                seen_break.append(px)
    if drop:
        deduped = [d for d in deduped if id(d) not in drop]

    # one break story in the price neighbourhood: the newest break wins, older ones live in the panel
    if price:
        # the tags collapse to one near price; the break lines stay, because each
        # one is drawn on the level that was broken and that is the story
        near_breaks = [d for d in deduped
                       if d.get("kind") == "label"
                       and d.get("subtype") in ("bos", "choch")
                       and abs(float(d.get("price_from") or 0) - price) <= price * 0.006]
        if len(near_breaks) > 1:
            near_breaks.sort(key=lambda d: d.get("t_from") or 0, reverse=True)
            drop = set(id(x) for x in near_breaks[1:])
            deduped = [d for d in deduped if id(d) not in drop]

    # nothing stacks at the price line: two tags in the neighbourhood, the rest lives in the panel
    if price:
        # tags stack; a break line does not. The cap is for labels only, or the
        # BOS/CHoCH lines get thrown away to make room for two words.
        near = [d for d in deduped
                if d.get("kind") == "label" and not d.get("minor")
                and d.get("subtype") not in ("entry", "invalidation")
                and abs(float(d.get("price_from") or 0) - price) <= price * 0.006]
        if len(near) > 2:
            near.sort(key=lambda d: abs(float(d.get("price_from") or 0) - price))
            drop = set(id(x) for x in near[2:])
            deduped = [d for d in deduped if id(d) not in drop]
    return deduped


def _mtf_note(b: Dict[str, Any]) -> str:
    if b["bias"] == "bullish":
        return "قمم وقيعان صاعدة" if b["swing_trend"] == "bullish" else "كسر هيكل صاعد"
    if b["bias"] == "bearish":
        return "قمم وقيعان هابطة" if b["swing_trend"] == "bearish" else "كسر هيكل هابط"
    return "هيكل عرضي بدون اتجاه واضح"
