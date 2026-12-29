"""Liquidity: buy-side / sell-side pools, equal highs and lows, sweep events.

Rules
-----
Pool
    Every confirmed swing high is a buy-side liquidity pool (BSL) until price
    trades above it. Every confirmed swing low is a sell-side pool (SSL).
    A pool whose level has been traded through is marked `swept`.

Equal highs / lows
    Two swing highs (or lows) within `tol_atr * ATR` of each other form a
    double pool - the classic "equal highs" target. Marked with the pair.

Sweep
    A candle whose wick trades beyond a pool level but whose close returns
    inside it (below a high / above a low) is a sweep. Sweeps are the event ICT
    uses to explain "the market took the liquidity then reversed".
"""
from __future__ import annotations

from typing import Any, Dict, List

from .core import Candle, last_atr

COLOR_BSL = "#e74c3c"
COLOR_SSL = "#27ae60"
COLOR_EQ = "#f1c40f"
COLOR_SWEEP = "#00c2ff"


def detect_liquidity(candles: List[Candle], pivots: List[Dict[str, Any]], tf: str,
                     tol_atr: float = 0.15, max_levels: int = 10,
                     atr_period: int = 14) -> Dict[str, Any]:
    atr = last_atr(candles, atr_period) or 0.0
    tol = max(atr * tol_atr, 1e-9)
    price = float(candles[-1]["c"])
    last_t = int(candles[-1]["t"])
    first_t = int(candles[0]["t"])

    drawings: List[Dict[str, Any]] = []
    pools: List[Dict[str, Any]] = []
    sweeps: List[Dict[str, Any]] = []

    highs = [p for p in pivots if p["kind"] == "high"]
    lows = [p for p in pivots if p["kind"] == "low"]

    for p in highs:
        swept_at = None
        for c in candles[p["i"] + 1:]:
            if float(c["h"]) > p["price"]:
                swept_at = int(c["t"])
                break
        pools.append({"side": "bsl", "price": p["price"], "t": p["t"], "swept_at": swept_at})
        if swept_at is None:
            drawings.append(_level(tf, p["t"], p["price"], "bsl", "سيولة شرائية فوق قمة",
                                   "قمة سوينج مؤكدة لسه محدش كسرها فوق - وقود محتمل للصعود", COLOR_BSL))
    for p in lows:
        swept_at = None
        for c in candles[p["i"] + 1:]:
            if float(c["l"]) < p["price"]:
                swept_at = int(c["t"])
                break
        pools.append({"side": "ssl", "price": p["price"], "t": p["t"], "swept_at": swept_at})
        if swept_at is None:
            drawings.append(_level(tf, p["t"], p["price"], "ssl", "سيولة بيعية تحت قاع",
                                   "قاع سوينج مؤكد لسه محدش كسره تحت - وقود محتمل للهبوط", COLOR_SSL))

    # equal highs / lows
    for group, side in ((highs, "eqh"), (lows, "eql")):
        for a, b in zip(group, group[1:]):
            if abs(a["price"] - b["price"]) <= tol and b["i"] - a["i"] > 2:
                drawings.append({
                    "id": f"{side}-{tf}-{int(a['t'])}",
                    "kind": "zone", "module": "liquidity", "subtype": side,
                    "direction": "bull" if side == "eqh" else "bear",
                    "name_ar": "قمم متساوية" if side == "eqh" else "قيعان متساوية",
                    "name_en": "Equal Highs" if side == "eqh" else "Equal Lows",
                    "tf": tf, "t_from": int(a["t"]), "t_to": None,
                    "price_from": min(a["price"], b["price"]) - tol * 0.3,
                    "price_to": max(a["price"], b["price"]) + tol * 0.3,
                    "status": "active",
                    "reason_ar": "قمتين/قاعين على نفس المستوى تقريباً (فرق %.5f) = سيولة مزدوجة" % abs(a["price"] - b["price"]),
                    "color": COLOR_EQ, "label": None,
                })

    # sweeps: wick beyond a pool, close back inside
    for pool in pools:
        for c in candles:
            if int(c["t"]) <= pool["t"]:
                continue
            if pool["side"] == "bsl":
                if float(c["h"]) > pool["price"] and float(c["c"]) < pool["price"]:
                    sweeps.append({"t": int(c["t"]), "level": pool["price"], "side": "bsl"})
                    drawings.append({
                        "id": f"sweep-{tf}-{int(c['t'])}", "kind": "label", "module": "liquidity",
                        "subtype": "sweep", "direction": "bear", "name_ar": "كنس سيولة فوق",
                        "name_en": "Buy-side liquidity sweep", "tf": tf,
                        "t_from": int(c["t"]), "t_to": None,
                        "price_from": pool["price"], "price_to": pool["price"],
                        "status": "confirmed",
                        "reason_ar": "الشمعة كسرت القمة %.5f بالفتيل ورجعت قفلت تحتها - كنس سيولة وارتداد" % pool["price"],
                        "color": COLOR_SWEEP, "label": "SWEEP",
                    })
                    break
            else:
                if float(c["l"]) < pool["price"] and float(c["c"]) > pool["price"]:
                    sweeps.append({"t": int(c["t"]), "level": pool["price"], "side": "ssl"})
                    drawings.append({
                        "id": f"sweep-{tf}-{int(c['t'])}", "kind": "label", "module": "liquidity",
                        "subtype": "sweep", "direction": "bull", "name_ar": "كنس سيولة تحت",
                        "name_en": "Sell-side liquidity sweep", "tf": tf,
                        "t_from": int(c["t"]), "t_to": None,
                        "price_from": pool["price"], "price_to": pool["price"],
                        "status": "confirmed",
                        "reason_ar": "الشمعة كسرت القاع %.5f بالفتيل ورجعت قفلت فوقه - كنس سيولة وارتداد" % pool["price"],
                        "color": COLOR_SWEEP, "label": "SWEEP",
                    })
                    break

    nearest_above = min([p for p in pools if p["price"] > price], key=lambda p: p["price"] - price, default=None)
    nearest_below = max([p for p in pools if p["price"] < price], key=lambda p: p["price"], default=None)

    drawings.sort(key=lambda d: d["t_from"], reverse=True)
    return {
        "drawings": drawings[:max_levels],
        "pools": pools,
        "sweeps": sweeps[-6:],
        "nearest_above": nearest_above,
        "nearest_below": nearest_below,
        "range": {"from": first_t, "to": last_t},
    }


def _level(tf: str, t: int, price: float, subtype: str, name_ar: str, reason: str, color: str) -> Dict[str, Any]:
    return {
        "id": f"{subtype}-{tf}-{int(t)}", "kind": "level", "module": "liquidity", "subtype": subtype,
        "direction": "bull" if subtype == "bsl" else "bear",
        "name_ar": name_ar, "name_en": subtype.upper(), "tf": tf,
        "t_from": int(t), "t_to": None, "price_from": price, "price_to": price,
        "status": "active", "reason_ar": reason, "color": color, "label": None,
    }
