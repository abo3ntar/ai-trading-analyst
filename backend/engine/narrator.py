"""Arabic narrator: turns the structured analysis into spoken/written Arabic.

Deliberately deterministic. Every sentence is built from a field that the engine
actually computed, so the words cannot drift away from the drawings. If an
optional language model is configured it may re-word the text, but it is handed
this JSON and told not to add facts (see `llm.py`).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

DISCLAIMER = "ده تحليل فني مش توصية، والقرار قرارك."

TF_RANK_ORDER = {"1m": 1, "5m": 2, "15m": 3, "30m": 4, "1h": 5, "4h": 6, "1d": 7, "1wk": 8}

TF_AR = {"1m": "الدقيقة", "5m": "٥ دقايق", "15m": "ربع ساعة", "30m": "نص ساعة",
         "1h": "الساعة", "4h": "٤ ساعات", "1d": "اليومي", "1wk": "الأسبوعي"}


def tf_ar(tf: str) -> str:
    return TF_AR.get(tf, tf)


def fmt(value: Optional[float], digits: int = 2) -> str:
    if value is None:
        return "غير متاح"
    return f"{value:,.{digits}f}"


def bias_word(bias: str) -> str:
    return {"bullish": "صاعد", "bearish": "هابط", "ranging": "عرضي"}.get(bias, "غير واضح")


def summary(a: Dict[str, Any]) -> str:
    d = a["digits"]
    price = fmt(a["price"], d)
    st = a["structure"]
    mtf = a["mtf_summary"]
    levels = a["levels"]
    lines: List[str] = []

    lines.append(
        "تمام، حللت %s على فريم %s. السعر الحالي %s." % (a["display_ar"], tf_ar(a["tf"]), price)
    )

    # higher timeframe first
    htf_rows = [r for r in a["mtf"] if r["tf"] in ("1wk", "1d", "4h")]
    if htf_rows:
        parts = ["%s %s" % (r["tf_ar"], bias_word(r["bias"])) for r in htf_rows if r["bias"] != "unknown"]
        if parts:
            lines.append("الفريمات الكبيرة: " + "، ".join(parts) + ".")

    lines.append(
        "على فريم %s الهيكل %s%s." % (
            tf_ar(a["tf"]), bias_word(st["trend"]),
            "" if st["swing_trend"] == st["trend"] else " (القمم والقيعان بتقول %s)" % bias_word(st["swing_trend"]),
        )
    )

    last_ev = (st["events"][-1] if st["events"] else None)
    if last_ev:
        what = "كسر هيكل" if last_ev["type"] == "BOS" else "تغير طابع السوق"
        lines.append("آخر حدث هيكلي: %s %s عند %s." % (
            what, "لأعلى" if last_ev["direction"] == "bull" else "لأسفل", fmt(last_ev["level"], d)))

    if levels.get("nearest_above"):
        lines.append("أقرب سيولة شرائية فوق عند %s." % fmt(levels["nearest_above"]["price"], d))
    if levels.get("nearest_below"):
        lines.append("أقرب سيولة بيعية تحت عند %s." % fmt(levels["nearest_below"]["price"], d))

    counts = a.get("counts", {})
    if counts:
        pieces = []
        if counts.get("orderblocks"):
            pieces.append("%d بلوك أوامر" % counts["orderblocks"])
        if counts.get("fvg"):
            pieces.append("%d فجوة سعرية" % counts["fvg"])
        if counts.get("liquidity"):
            pieces.append("%d مستوى سيولة" % counts["liquidity"])
        if pieces:
            lines.append("على الشارت: " + "، ".join(pieces) + ".")

    pd_state = levels.get("premium_discount")
    if pd_state:
        lines.append("السعر دلوقتي في منطقة %s من المدى الأخير." % ("البريميوم (غالي)" if pd_state == "premium" else "الديسكاونت (رخيص)"))

    if mtf["conflict"]:
        lines.append("خد بالك: الفريمات متضاربة (%d صاعد مقابل %d هابط)، فالأفضل تستنى تأكيد بدل ما تدخل عكس الفريم الكبير." % (mtf["bull"], mtf["bear"]))
    elif mtf["bull"] and not mtf["bear"]:
        lines.append("الفريمات متفقة على الصعود، وده بيقوي السيناريو الشرائي.")
    elif mtf["bear"] and not mtf["bull"]:
        lines.append("الفريمات متفقة على الهبوط، وده بيقوي السيناريو البيعي.")

    for w in a.get("warnings", [])[:2]:
        lines.append("ملاحظة: %s." % w)

    lines.append(DISCLAIMER)
    return "\n".join(lines)


def mtf_text(a: Dict[str, Any]) -> str:
    rows = [r for r in a["mtf"] if r["bias"] != "unknown"]
    if not rows:
        return "مفيش بيانات كفاية على الفريمات."
    read = "، ".join(r["tf_ar"] for r in rows)
    out = ["قرأت %d فريمات: %s. الرسومات على الشارت بتفضل على الفريم اللي قدامك (%s)."
           % (len(rows), read, tf_ar(a["tf"])), "مقارنة الفريمات:"]
    for r in a["mtf"]:
        out.append("• %s: %s — %s" % (r["tf_ar"], r["bias_ar"], r["note"]))
    conflicts = a["mtf_summary"]["conflict"]
    out.append("الحكم: " + ("الفريمات متضاربة، مفيش اتفاق." if conflicts else "الفريمات شبه متفقة."))
    return "\n".join(out)


def explain_drawing(a: Dict[str, Any], drawing_id: str) -> str:
    target = next((d for d in a["drawings"] if d["id"] == drawing_id), None)
    if not target:
        return "مش لاقي الرسمة دي على الشارت الحالي، يمكن اتمسحت أو الفريم اتغير."
    d = a["digits"]
    rng = "%s - %s" % (fmt(target["price_from"], d), fmt(target["price_to"], d))
    status_ar = {
        "active": "لسه شغالة ومحترمة",
        "mitigated": "اتلمست واتخففت",
        "invalidated": "اتلغت",
        "filled": "اتملت",
        "partial": "مملوءة جزئياً",
        "inverted": "انعكست",
        "confirmed": "متأكدة",
    }.get(target.get("status", ""), target.get("status", ""))
    return "%s على فريم %s، المنطقة %s، الحالة: %s. السبب: %s" % (
        target["name_ar"], tf_ar(target["tf"]), rng, status_ar, target["reason_ar"])


def explain_all(a: Dict[str, Any]) -> str:
    if not a["drawings"]:
        return "مفيش رسومات على الشارت دلوقتي."
    seen = []
    for d in a["drawings"]:
        seen.append("• %s (%s): %s" % (d["name_ar"], d["tf"], d["reason_ar"]))
        if len(seen) >= 8:
            break
    return "أسباب الرسومات:\n" + "\n".join(seen)


def signal_text(plan: Dict[str, Any], analysis: Optional[Dict[str, Any]] = None) -> str:
    plan = plan or {}
    state = plan.get("state")
    if state == "watch":
        return "مراقبة مش دخول: " + plan.get("reason_ar", "") + ((" " + plan["caution_ar"]) if plan.get("caution_ar") else "")
    if state == "pending":
        # a pending plan is still an answer: it says what would have to happen and
        # what would cancel it. Saying "no plan" next to a real plan is a lie.
        d = (analysis or {}).get("digits", 2)
        lines = ["خطة معلّقة مش دخول: %s %s لو رجع لمنطقة %s، الاستوب %s، والهدف الأول %s."
                 % (plan.get("direction_ar", ""), (analysis or {}).get("display_ar", ""),
                    fmt(plan.get("entry"), d), fmt(plan.get("stop"), d), fmt(plan.get("tp1"), d))]
        if plan.get("why_ar"):
            lines.append(plan["why_ar"])
        if plan.get("invalidation"):
            lines.append("إلغاء القراءة: " + plan["invalidation"].get("note_ar", ""))
        if plan.get("provisional"):
            lines.append("مبدئي: " + (plan.get("provisional_ar") or "بيتحدث مع كل شمعة مقفولة."))
        return "\n".join(lines)
    if state != "ready":
        reason = plan.get("reason_ar")
        if not reason:
            reason = _why_no_trade(analysis or {})
        return "مفيش صفقة: " + reason
    d = 2
    head = "الخطة" if plan.get("state") == "ready" else "خطة معلّقة (السعر لسه مجاش للدخول)"
    return ("%s: %s %s. الدخول %s، الاستوب %s، الهدف الأول %s، الهدف التاني %s، "
            "والمخاطرة للربح %.2fR.\n%s\n%s"
            % (head, plan["direction_ar"], plan["display_ar"], plan["entry"], plan["stop"],
               plan["tp1"], plan["tp2"], plan["rr"], plan["why_ar"], plan["invalidation_ar"]))


def _why_no_trade(a: Dict[str, Any]) -> str:
    """Never a bare "no trade": name the disagreement and the level that would settle it."""
    bits: List[str] = []
    mtf = a.get("mtf_summary") or {}
    if mtf.get("conflict"):
        bits.append("الفريمات مش متفقين (%s صاعد و%s هابط)، والاتجاه الغامض مش مكان دخول"
                    % (mtf.get("bull", 0), mtf.get("bear", 0)))
    d = a.get("digits", 2)
    price = a.get("price")
    lv = [x for x in (a.get("drawings") or []) if x.get("kind") == "level" and x.get("price_from") is not None]
    if price and lv:
        up = [x for x in lv if x["price_from"] > price]
        dn = [x for x in lv if x["price_from"] < price]
        up.sort(key=lambda x: x["price_from"])
        dn.sort(key=lambda x: -x["price_from"])
        if up:
            bits.append("أقرب مستوى فوق %s" % fmt(up[0]["price_from"], d))
        if dn:
            bits.append("وأقرب مستوى تحت %s" % fmt(dn[0]["price_from"], d))
    if not bits:
        return "الشروط اللي بدخل عليها مش متحققة على الفريم ده دلوقتي."
    return "، ".join(bits) + ". استنى السعر ياخد واحد منهم ويأكده قبل أي دخول."


def frame_line(a: Dict[str, Any], is_entry: bool = False) -> str:
    """One line for one timeframe in the top-down walk.

    Higher frames answer "which way, and where is the strong block"; only the
    entry frame talks about entry, stop and target.
    """
    d = a.get("digits", 2)
    tf_name = tf_ar(a.get("tf", ""))
    st = a.get("structure") or {}
    bias = bias_word(st.get("trend", "ranging"))
    parts: List[str] = ["على فريم %s الاتجاه %s" % (tf_name, bias)]
    # the story is the sequence of breaks, not the letters on the pivots: a BOS
    # continues the move, a CHoCH is where it turned
    evs = st.get("events") or []
    seq = evs[-2:] if len(evs) >= 2 else evs[-1:]
    if seq:
        said = []
        for e in seq:
            word = "كسر هيكل" if e.get("type") == "BOS" else "تغير طابع"
            said.append("%s %s عند %s" % (word, "صاعد" if e.get("direction") == "bull" else "هابط",
                                          fmt(e.get("level"), d)))
        parts.append("و" + "، وبعده ".join(said))
    block_types = {"ob": "بلوك أوامر", "breaker": "بريكـر", "mitigation": "بلوك تعويضي", "po": "منطقة اهتمام"}
    obs = [x for x in (a.get("drawings") or [])
           if x.get("kind") == "zone" and x.get("subtype") in block_types]
    if obs:
        ob = obs[0]
        lo, hi = sorted([ob.get("price_from") or 0, ob.get("price_to") or 0])
        parts.append("وأقوى %s بين %s و %s" % (block_types.get(ob.get("subtype"), "منطقة"), fmt(lo, d), fmt(hi, d)))
    else:
        lv = a.get("levels") or {}
        near = lv.get("nearest_above") or lv.get("nearest_below")
        if near:
            parts.append("وأقرب مستوى مهم عند %s" % fmt(near.get("price"), d))
    line = "، ".join(parts) + "."
    if is_entry:
        sig = a.get("signal") or {}
        if sig.get("state") == "ready":
            line += " وهنا الدخول: %s من %s باستوب %s وهدف %s." % (
                sig.get("direction_ar", ""), fmt(sig.get("entry"), d), fmt(sig.get("stop"), d), fmt(sig.get("tp1"), d))
        elif sig.get("state") == "pending":
            line += " وهنا الدخول لو رجع لمنطقة %s باستوب %s وهدف %s." % (
                fmt(sig.get("entry"), d), fmt(sig.get("stop"), d), fmt(sig.get("tp1"), d))
        else:
            line += " ومفيش دخول من هنا دلوقتي."
    return line


def why_text(walk: List[Dict[str, Any]], entry: Dict[str, Any]) -> str:
    """Three to five sentences that connect the frames, in his language.

    Built only from what the engine computed for each frame: each one's bias,
    whether the entry frame agrees, and the level that cancels the read.
    """
    if not walk:
        return ""
    d = entry.get("digits", 2)
    steps = sorted(walk, key=lambda s: TF_RANK_ORDER.get(s.get("tf"), 0), reverse=True)
    lines: List[str] = []
    top = steps[0]
    top_bias = bias_word((top.get("analysis", {}).get("structure") or {}).get("trend", "ranging"))
    lines.append("الصورة الكبيرة على فريم %s %s، وده اللي بيحدد اتجاه اليوم."
                 % (tf_ar(top.get("tf", "")), top_bias))
    if len(steps) > 2:
        mid = steps[1]
        mid_bias = bias_word((mid.get("analysis", {}).get("structure") or {}).get("trend", "ranging"))
        if mid_bias == top_bias:
            lines.append("وفريم %s ماشي معاه (%s)، يعني الحركة مش تصحيح عكس الترند."
                         % (tf_ar(mid.get("tf", "")), mid_bias))
        else:
            lines.append("لكن فريم %s %s، وده تصحيح جوه الترند مش انعكاس، وعشان كده الدخول لازم يكون من منطقة واضحة مش من نص الحركة."
                         % (tf_ar(mid.get("tf", "")), mid_bias))
    entry_bias = bias_word((entry.get("structure") or {}).get("trend", "ranging"))
    sig = entry.get("signal") or {}
    if entry_bias == top_bias:
        lines.append("فريم الدخول %s متفق مع الفريم الكبير (%s)، وده اللي بيخلي الصفقة تستاهل."
                     % (tf_ar(entry.get("tf", "")), entry_bias))
    else:
        lines.append("فريم الدخول %s %s، يعني مخالف للفريم الكبير، والقراءة دي أضعف وبتتاخد بحجم أقل."
                     % (tf_ar(entry.get("tf", "")), entry_bias))
    if sig.get("state") in ("ready", "pending"):
        # the signal's own note already ends with «يلغي القراءة كلها»; strip it so
        # the paragraph does not say it twice in one sentence
        note = (sig.get("invalidation") or {}).get("note_ar", "") or "كسر المنطقة"
        for tail in (" يلغي القراءة كلها", " يلغي القراءة"):
            if note.endswith(tail):
                note = note[: -len(tail)].strip()
                break
        lines.append("الدخول من %s، واللي يبطّل الفكرة %s."
                     % (fmt(sig.get("entry"), d), note))
    else:
        lines.append("مفيش دخول من هنا دلوقتي، وأول ما السعر ياخد المستوى اللي فوق أو تحت ويأكده هيتحدث الكلام.")
    return " ".join(lines[:5])


def zones_text(a: Dict[str, Any], module: str) -> str:
    items = [d for d in a["drawings"] if d["module"] == module]
    if not items:
        return "مفيش عناصر من النوع ده على الفريم الحالي."
    names = {"orderblocks": "بلوكات الأوامر", "fvg": "الفجوات السعرية", "liquidity": "مستويات السيولة",
             "sr": "الدعم والمقاومة", "sessions": "مستويات الجلسات", "ranges": "مناطق البريميوم والديسكاونت"}
    d = a["digits"]
    lines = ["%s على %s:" % (names.get(module, module), tf_ar(a["tf"]))]
    for it in items[:6]:
        lines.append("• %s: %s - %s (%s)" % (it["name_ar"], fmt(it["price_from"], d), fmt(it["price_to"], d), it["status"]))
    return "\n".join(lines)
