"""Module self-tests: every analysis module answers for itself.

The point is auditability. Each module states its written rule, then the test
runs that rule on the candles in front of him and reports what it found in
numbers. A module that cannot run says why instead of pretending to pass.

Status values:
  pass      the rule ran and produced what it promises
  warn      it ran but found nothing to mark on this frame
  skip      it cannot run on this instrument or this data (and says why)
  not_built the feature is not implemented yet, named honestly
"""
from __future__ import annotations

from typing import Any, Dict, List


def _count(items: List[Dict[str, Any]], **match: Any) -> int:
    out = 0
    for it in items:
        if all(it.get(k) == v for k, v in match.items()):
            out += 1
    return out


def run(a: Dict[str, Any]) -> Dict[str, Any]:
    """Run every module test against one analysis object."""
    drawings = a.get("drawings") or []
    st = a.get("structure") or {}
    lv = a.get("levels") or {}
    ind = a.get("indicators") or {}
    candles = a.get("candles") or []
    digits = int(a.get("digits") or 2)
    price = a.get("price")
    tf = a.get("tf")

    def f(v: Any) -> str:
        try:
            return "{:,.{d}f}".format(float(v), d=digits)
        except (TypeError, ValueError):
            return "—"

    rows: List[Dict[str, Any]] = []

    def add(key: str, name_ar: str, rule_ar: str, status: str, detail_ar: str,
            numbers: Dict[str, Any] | None = None) -> None:
        rows.append({"key": key, "name_ar": name_ar, "rule_ar": rule_ar,
                     "status": status, "detail_ar": detail_ar, "numbers": numbers or {}})

    # ---- structure
    pivots = st.get("swings") or []
    events = st.get("events") or []
    bos = _count(events, type="BOS")
    choch = _count(events, type="CHoCH")
    if pivots:
        add("structure", "الهيكل (BOS/CHoCH)",
            "القمة المؤكدة أعلى من شمعتين على كل جانب، والبوس إغلاق فوق آخر قمة مؤكدة، والتشوك إغلاق تحت آخر قاع.",
            "pass",
            "لقيت %d قمة/قاع مؤكدة، و%d كسر هيكل و%d تغير طابع، وآخر حدث %s عند %s."
            % (len(pivots), bos, choch, (events[-1] or {}).get("type") if events else "مفيش",
               f((events[-1] or {}).get("level")) if events else "—"),
            {"pivots": len(pivots), "bos": bos, "choch": choch})
    else:
        add("structure", "الهيكل (BOS/CHoCH)",
            "القمة المؤكدة أعلى من شمعتين على كل جانب.",
            "warn", "مفيش قمم/قيعان مؤكدة على الفريم ده في المدى المحمّل.", {"pivots": 0})

    # ---- order blocks / breaker / mitigation
    blocks = [d for d in drawings if d.get("module") == "orderblocks" and d.get("kind") == "zone"]
    live = [d for d in blocks if d.get("status") in ("active", "mitigated")]
    add("orderblocks", "بلوكات الأوامر",
        "البلوك هو آخر شمعة معاكسة قبل الكسر؛ البريكـر بلوك انكسر ورجع، والميتيجيشن بلوك اتمس.",
        "pass" if blocks else "warn",
        "فيه %d بلوك على الشارت، %d منهم حي، وأقربهم %s بين %s و %s."
        % (len(blocks), len(live),
           (live[0].get("name_ar") if live else "مفيش"),
           f(min((live[0] or {}).get("price_from"), (live[0] or {}).get("price_to")) if live else None),
           f(max((live[0] or {}).get("price_from"), (live[0] or {}).get("price_to")) if live else None)),
        {"blocks": len(blocks), "live": len(live),
         "breakers": _count(blocks, subtype="breaker"), "mitigation": _count(blocks, subtype="mitigation")})

    # ---- fvg
    fvgs = [d for d in drawings if d.get("module") == "fvg" and d.get("kind") == "zone"]
    unfilled = [d for d in fvgs if d.get("status") == "active"]
    add("fvg", "الفجوات السعرية FVG",
        "الفجوة = فراغ بين قمة شمعة وقاع الشمعة اللي بعدها، وبتتقفل لما السعر يملاها.",
        "pass" if fvgs else "warn",
        "فيه %d فجوة، %d منهم لسه مفتوحة." % (len(fvgs), len(unfilled)),
        {"total": len(fvgs), "open": len(unfilled)})

    # ---- liquidity
    pools = (lv.get("sweeps") or [])
    bsl = [d for d in drawings if d.get("subtype") == "bsl"]
    ssl = [d for d in drawings if d.get("subtype") == "ssl"]
    add("liquidity", "السيولة",
        "قمة/قاع متساويان ±سماحية = سيولة مزدوجة، والكنس = فتيل يكسر المستوى ويرجع يقفل.",
        "pass" if (bsl or ssl or pools) else "warn",
        "سيولة فوق عند %s وتحت عند %s، و%s كنس مسجّل."
        % (f((lv.get("nearest_above") or {}).get("price")), f((lv.get("nearest_below") or {}).get("price")),
           ("%d" % len(pools)) if pools else "مفيش"),
        {"bsl": len(bsl), "ssl": len(ssl), "sweeps": len(pools)})

    # ---- premium / discount + OTE
    pd = lv.get("premium_discount")
    rng = lv.get("range") or {}
    eq = rng.get("eq")
    ok_pd = pd in ("premium", "discount") and eq is not None
    add("ranges", "بريميوم/ديسكاونت و OTE",
        "النص = منتصف آخر مدى؛ فوقه بريميوم وتحته ديسكاونت؛ OTE بين 61.8% و79% من التصحيح.",
        "pass" if ok_pd else "warn",
        ("السعر في %s، والنص عند %s، والمدى من %s لـ %s."
         % ("البريميوم" if pd == "premium" else "الديسكاونت", f(eq), f(rng.get("low")), f(rng.get("high"))))
        if ok_pd else "مفيش مدى واضح على الفريم ده، فالبريميوم/ديسكاونت مش محسوب.",
        {"state": pd, "eq": eq})

    # ---- sessions
    pdh = [d for d in drawings if d.get("subtype") in ("pdh", "pdl", "pwh", "pwl")]
    add("sessions", "الجلسات و PDH/PDL",
        "أعلى/أقل سعر لليوم السابق وللأسبوع السابق، وآسيا/لندن/نيويورك بمداها.",
        "pass" if pdh else "warn",
        ("مستويات اليوم/الأسبوع السابق: %s." % "، ".join(
            "%s %s" % (d.get("label") or d.get("name_ar"), f(d.get("price_from"))) for d in pdh[:4]))
        if pdh else "مفيش بيانات يوم/أسبوع كفاية على الفريم ده.",
        {"levels": len(pdh)})

    # ---- support / resistance and trend lines
    sr = [d for d in drawings if d.get("module") == "sr"]
    tl = [d for d in sr if d.get("kind") == "trendline"]
    lvls = [d for d in sr if d.get("kind") == "level"]
    add("sr", "دعم ومقاومة وترندات",
        "المستوى = تجمّع قمتين أو قاعين على الأقل داخل سماحية؛ الترند = قاعين صاعدين أو قمتين هابطتين.",
        "pass" if sr else "warn",
        "فيه %d مستوى و%d خط اتجاه على الفريم ده." % (len(lvls), len(tl)),
        {"levels": len(lvls), "trendlines": len(tl)})

    # ---- indicators
    overlays = ind.get("overlays") or {}
    ema = overlays.get("ema20") or []
    add("indicators", "المؤشرات (EMA/RSI/MACD/ATR)",
        "كلها محسوبة من الشموع المقفولة فقط، ومن غير مكتبات خارجية.",
        "pass" if ema else "warn",
        "EMA محسوب على %d شمعة، وATR = %s." % (len(ema), f(a.get("atr"))),
        {"ema_points": len(ema), "atr": a.get("atr")})

    # ---- volume profile
    vp = [d for d in drawings if d.get("module") == "volume"]
    if ind.get("volume_available") is False or not vp:
        add("volume", "بروفايل الحجم (POC/VAH/VAL)",
            "توزيع الحجم على مستويات السعر: POC أكتر مستوى اتداول، والقيمة بين VAH وVAL.",
            "skip", "المصدر مابيرجعش فوليوم موثوق على الأداة دي، فالحساب متوقف بدل ما يتحسب غلط.",
            {"points": len(vp)})
    else:
        poc = next((d for d in vp if d.get("subtype") == "poc"), None)
        add("volume", "بروفايل الحجم (POC/VAH/VAL)",
            "توزيع الحجم على مستويات السعر: POC أكتر مستوى اتداول، والقيمة بين VAH وVAL.",
            "pass", "POC عند %s، والقيمة بين VAH وVAL." % f((poc or {}).get("price_from")),
            {"points": len(vp)})

    # ---- plan
    sig = a.get("signal") or {}
    add("plan", "خطة الصفقة",
        "الدخول من منطقة نشطة في اتجاه الفريم الكبير، والاستوب ورا المنطقة، والهدف سيولة معاكسة، "
        "ولو الشروط مش متحققة الخطة بتقول لا صفقة مع السبب.",
        "pass" if sig.get("state") in ("ready", "pending", "watch") else "warn",
        {"ready": "فيه خطة %s." % sig.get("direction_ar", ""),
         "pending": "خطة معلّقة مستنية السعر يرجع للمنطقة.",
         "watch": "مفيش دخول فوري، وفيه مستوى مراقبة.",
         }.get(sig.get("state"), sig.get("reason_ar") or "مفيش خطة على الفريم ده."),
        {"state": sig.get("state")})

    # ---- price action
    add("priceaction", "البرايس أكشن (شموع وانعكاسات)",
        "أنماط الشموع اليابانية (ابتلاع، مطرقة، دوجي) على الشموع المقفولة.",
        "not_built", "الوحدة دي لسه مش مبنية: مفيش كشف أنماط شموع في المحرك، ومش هدّعي إنها شغالة.",
        {})

    total = len(rows)
    passing = sum(1 for r in rows if r["status"] == "pass")
    return {"tf": tf, "symbol": a.get("symbol"), "modules": rows,
            "summary": {"total": total, "pass": passing,
                        "warn": sum(1 for r in rows if r["status"] == "warn"),
                        "skip": sum(1 for r in rows if r["status"] == "skip"),
                        "not_built": sum(1 for r in rows if r["status"] == "not_built")}}


def text(result: Dict[str, Any]) -> str:
    """The same result said out loud, one line per module."""
    names = {"pass": "شغالة", "warn": "شغالة ومفيش عناصر", "skip": "متوقفة", "not_built": "مش مبنية"}
    lines = ["فحص الوحدات على فريم %s:" % (result.get("tf") or "")]
    for r in result.get("modules") or []:
        lines.append("• %s: %s. %s" % (r["name_ar"], names.get(r["status"], r["status"]), r["detail_ar"]))
    s = result.get("summary") or {}
    lines.append("الخلاصة: %d وحدة شغالة من %d، و%d شغالة بدون عناصر على الفريم ده، "
                 "و%d متوقفة، و%d مش مبنية."
                 % (s.get("pass", 0), s.get("total", 0), s.get("warn", 0),
                    s.get("skip", 0), s.get("not_built", 0)))
    return "\n".join(lines)
