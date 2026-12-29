"""Support/resistance clusters, trendlines and indicator overlays.

Rules
-----
Support/resistance
    Confirmed swing prices are clustered with a tolerance of `tol_atr * ATR`.
    A cluster needs at least two touches to be drawn. Strength = touch count.

Trendline
    Uptrend: the last two confirmed swing lows, where the second is higher and
    no candle between them closed below the first. Downtrend: the mirror. The
    line is only drawn when that condition holds; it is not fitted.

Indicators
    EMA 20/50/200 as chart overlays. RSI(14), MACD(12,26,9) and ATR(14) as
    numbers (and short series) for the panel. Volume is reported only when the
    provider actually returns it - for spot FX it does not, and the engine says
    so instead of drawing a fake histogram.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .core import Candle, atr_series, closes, ema_series, last_atr, macd_series, rsi_series


def support_resistance(pivots: List[Dict[str, Any]], price: float, tf: str,
                       tol: float, max_levels: int = 6) -> List[Dict[str, Any]]:
    clusters: List[Dict[str, Any]] = []
    for p in sorted(pivots, key=lambda x: x["price"]):
        placed = False
        for cl in clusters:
            if abs(cl["price"] - p["price"]) <= tol:
                cl["touches"] += 1
                cl["price"] = (cl["price"] * (cl["touches"] - 1) + p["price"]) / cl["touches"]
                cl["last_t"] = max(cl["last_t"], p["t"])
                placed = True
                break
        if not placed:
            clusters.append({"price": p["price"], "touches": 1, "first_t": p["t"], "last_t": p["t"]})
    clusters = [c for c in clusters if c["touches"] >= 2]
    clusters.sort(key=lambda c: c["touches"], reverse=True)
    out = []
    for c in clusters[:max_levels]:
        side = "مقاومة" if c["price"] > price else "دعم"
        out.append({
            "id": f"sr-{tf}-{int(c['last_t'])}-{int(c['price']*1000)}", "kind": "level",
            "module": "sr", "subtype": "resistance" if c["price"] > price else "support",
            "direction": "bear" if c["price"] > price else "bull",
            "name_ar": f"{side} ({c['touches']} لمسات)", "name_en": "Support/Resistance", "tf": tf,
            "t_from": int(c["first_t"]), "t_to": None,
            "price_from": c["price"], "price_to": c["price"],
            "status": "active",
            "reason_ar": "مستوى اتلمس %d مرات من قمم/قيعان مؤكدة" % c["touches"],
            "color": "#e67e22" if c["price"] > price else "#16a085", "label": None,
        })
    return out


def trendlines(candles: List[Candle], pivots: List[Dict[str, Any]], tf: str) -> List[Dict[str, Any]]:
    highs = [p for p in pivots if p["kind"] == "high"]
    lows = [p for p in pivots if p["kind"] == "low"]
    out: List[Dict[str, Any]] = []

    if len(lows) >= 2:
        a, b = lows[-2], lows[-1]
        if b["price"] > a["price"]:
            violated = any(float(c["c"]) < a["price"] for c in candles[a["i"]:b["i"]])
            if not violated:
                out.append({
                    "id": f"tl-up-{tf}-{int(b['t'])}", "kind": "trendline", "module": "sr",
                    "subtype": "uptrend", "direction": "bull", "name_ar": "خط اتجاه صاعد",
                    "name_en": "Uptrend line", "tf": tf,
                    "t_from": int(a["t"]), "t_to": None,
                    "price_from": a["price"], "price_to": b["price"],
                    "p1": {"t": int(a["t"]), "price": a["price"]},
                    "p2": {"t": int(b["t"]), "price": b["price"]},
                    "status": "active",
                    "reason_ar": "قاعين صاعدين بدون إغلاق تحت الأول بينهم",
                    "color": "#2ecc71", "label": None,
                })
    if len(highs) >= 2:
        a, b = highs[-2], highs[-1]
        if b["price"] < a["price"]:
            violated = any(float(c["c"]) > a["price"] for c in candles[a["i"]:b["i"]])
            if not violated:
                out.append({
                    "id": f"tl-dn-{tf}-{int(b['t'])}", "kind": "trendline", "module": "sr",
                    "subtype": "downtrend", "direction": "bear", "name_ar": "خط اتجاه هابط",
                    "name_en": "Downtrend line", "tf": tf,
                    "t_from": int(a["t"]), "t_to": None,
                    "price_from": a["price"], "price_to": b["price"],
                    "p1": {"t": int(a["t"]), "price": a["price"]},
                    "p2": {"t": int(b["t"]), "price": b["price"]},
                    "status": "active",
                    "reason_ar": "قمتين هابطتين بدون إغلاق فوق الأولى بينهم",
                    "color": "#e74c3c", "label": None,
                })
    return out


def channel(candles: List[Candle], pivots: List[Dict[str, Any]], tf: str,
            max_points: int = 4) -> List[Dict[str, Any]]:
    """A fitted trend channel through the recent swing lows and highs.

    Least squares through the last `max_points` lows (support) and highs
    (resistance), drawn only when at least three points exist and price has not
    closed through the line since the first point.
    """
    out: List[Dict[str, Any]] = []
    for kind, label_ar, color in (("low", "قناة سفلية (دعم)", "#2ecc71"),
                                  ("high", "قناة علوية (مقاومة)", "#e74c3c")):
        pts = [p for p in pivots if p["kind"] == kind][-max_points:]
        if len(pts) < 3:
            continue
        xs = [p["i"] for p in pts]
        ys = [p["price"] for p in pts]
        n = len(xs)
        mx = sum(xs) / n
        my = sum(ys) / n
        denom = sum((x - mx) ** 2 for x in xs)
        if denom == 0:
            continue
        slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom
        intercept = my - slope * mx
        if kind == "low" and slope <= 0:
            continue
        if kind == "high" and slope >= 0:
            continue
        broken = False
        for idx in range(pts[0]["i"], len(candles)):
            level = slope * idx + intercept
            if kind == "low" and float(candles[idx]["c"]) < level - 0.001 * abs(level):
                broken = True
                break
            if kind == "high" and float(candles[idx]["c"]) > level + 0.001 * abs(level):
                broken = True
                break
        if broken:
            continue
        first, last = pts[0], pts[-1]
        out.append({
            "id": "chan-%s-%s-%s" % (kind, tf, int(last["t"])),
            "kind": "trendline", "module": "sr", "subtype": "channel_" + kind,
            "direction": "bull" if kind == "low" else "bear",
            "name_ar": label_ar, "name_en": "Trend channel", "tf": tf,
            "t_from": int(first["t"]), "t_to": None,
            "price_from": round(slope * first["i"] + intercept, 6),
            "price_to": round(slope * last["i"] + intercept, 6),
            "p1": {"t": int(first["t"]), "price": round(slope * first["i"] + intercept, 6)},
            "p2": {"t": int(last["t"]), "price": round(slope * last["i"] + intercept, 6)},
            "status": "active",
            "reason_ar": "خط مرسوم على %d قمم/قيعان متتالية (%s) وما اتكسرش بإغلاق" % (n, "قيعان" if kind == "low" else "قمم"),
            "color": color, "label": None,
        })
    return out


def indicator_pack(candles: List[Candle]) -> Dict[str, Any]:
    cl = closes(candles)
    ema20 = ema_series(cl, 20)
    ema50 = ema_series(cl, 50)
    ema200 = ema_series(cl, 200)
    rsi = rsi_series(candles, 14)
    macd, signal = macd_series(candles)
    atr = atr_series(candles, 14)

    def series(values: List[Optional[float]]) -> List[Dict[str, Any]]:
        return [{"t": int(candles[i]["t"]), "v": round(v, 6)} for i, v in enumerate(values) if v is not None]

    volume_ok = any(float(c.get("v") or 0) > 0 for c in candles[-50:])
    return {
        "overlays": {
            "ema20": series(ema20),
            "ema50": series(ema50),
            "ema200": series(ema200),
        },
        "latest": {
            "ema20": _last(ema20),
            "ema50": _last(ema50),
            "ema200": _last(ema200),
            "rsi": _last(rsi),
            "macd": _last(macd),
            "macd_signal": _last(signal),
            "atr": _last(atr),
        },
        "rsi_series": series(rsi)[-60:],
        "macd_series": series(macd)[-60:],
        "volume_available": volume_ok,
    }


def _last(values: List[Optional[float]]) -> Optional[float]:
    for v in reversed(values):
        if v is not None:
            return round(float(v), 6)
    return None
