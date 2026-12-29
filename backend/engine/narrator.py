"""Arabic narrator: turns the structured analysis into spoken/written Arabic.

Deliberately deterministic. Every sentence is built from a field that the engine
actually computed, so the words cannot drift away from the drawings. If an
optional language model is configured it may re-word the text, but it is handed
this JSON and told not to add facts (see `llm.py`).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

DISCLAIMER = "ده تحليل فني مش توصية، والقرار قرارك."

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


def signal_text(plan: Dict[str, Any]) -> str:
    if plan and plan.get("state") == "watch":
        return "مراقبة مش دخول: " + plan["reason_ar"] + ((" " + plan["caution_ar"]) if plan.get("caution_ar") else "")
    if not plan or plan.get("state") != "ready":
        reason = (plan or {}).get("reason_ar") or "مفيش خطة دلوقتي."
        return "مفيش صفقة: " + reason
    d = 2
    head = "الخطة" if plan.get("state") == "ready" else "خطة معلّقة (السعر لسه مجاش للدخول)"
    return ("%s: %s %s. الدخول %s، الاستوب %s، الهدف الأول %s، الهدف التاني %s، "
            "والمخاطرة للربح %.2fR.\n%s\n%s"
            % (head, plan["direction_ar"], plan["display_ar"], plan["entry"], plan["stop"],
               plan["tp1"], plan["tp2"], plan["rr"], plan["why_ar"], plan["invalidation_ar"]))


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
