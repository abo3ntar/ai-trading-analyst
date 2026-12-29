"""Rule-based backtester for the order-block continuation setup.

The setup, stated plainly so the numbers can be argued with:

1. A BOS event fires on a *closed* candle (close beyond the last confirmed
   swing). Nothing about the future is used: the block is the last opposite
   candle inside the displacement leg, which is already visible at that candle.
2. Entry is a limit order back at the block (zone high for a bullish block).
   The order expires after `entry_window` candles if price never returns.
3. Stop goes just beyond the far side of the block (plus `stop_buffer_atr` ATR).
4. Target is `rr` times the risk.
5. If a candle touches both stop and target, it is counted as a loss. That is
   the pessimistic reading, and it is the honest one.

Costs: `spread` is subtracted from every trade's result in price terms.
Results are reported in R (multiples of the risk), never in money.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..engine import structure as st_mod
from ..engine.core import Candle, last_atr


def run(candles: List[Candle], tf: str, rr: float = 2.0, entry_window: int = 20,
        stop_buffer_atr: float = 0.1, spread: float = 0.0, max_trades: int = 200) -> Dict[str, Any]:
    if len(candles) < 80:
        raise ValueError("محتاج ٨٠ شمعة على الأقل للاختبار، المتاح %d" % len(candles))

    st = st_mod.analyse_structure(candles, k=2, name="bt")
    atr = last_atr(candles, 14)
    trades: List[Dict[str, Any]] = []
    equity = 0.0
    peak = 0.0
    max_dd = 0.0

    for ev in st["events"]:
        i = ev["i"]
        if i < 5 or i >= len(candles) - 2:
            continue
        bullish = ev["direction"] == "bull"
        block_idx = None
        for j in range(i - 1, max(0, i - 15) - 1, -1):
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
        z_low, z_high = float(block["l"]), float(block["h"])
        entry = z_high if bullish else z_low
        stop = z_low - stop_buffer_atr * atr if bullish else z_high + stop_buffer_atr * atr
        risk = abs(entry - stop)
        if risk <= 0:
            continue
        target = entry + rr * risk if bullish else entry - rr * risk

        filled_at: Optional[int] = None
        for k in range(i + 1, min(len(candles), i + 1 + entry_window)):
            c = candles[k]
            if bullish and float(c["l"]) <= entry:
                filled_at = k
                break
            if (not bullish) and float(c["h"]) >= entry:
                filled_at = k
                break
        if filled_at is None:
            continue

        outcome = "open"
        exit_price = None
        exit_idx = None
        for k in range(filled_at, len(candles)):
            c = candles[k]
            if bullish:
                hit_stop = float(c["l"]) <= stop
                hit_target = float(c["h"]) >= target
            else:
                hit_stop = float(c["h"]) >= stop
                hit_target = float(c["l"]) <= target
            if hit_stop:
                outcome, exit_price, exit_idx = "loss", stop, k
                break
            if hit_target:
                outcome, exit_price, exit_idx = "win", target, k
                break
        if outcome == "open":
            last = float(candles[-1]["c"])
            r_multiple = ((last - entry) if bullish else (entry - last)) / risk
            outcome = "closed"
            exit_price = last
            exit_idx = len(candles) - 1
        else:
            r_multiple = rr if outcome == "win" else -1.0

        if spread:
            r_multiple -= spread / risk

        equity += r_multiple
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
        trades.append({
            "t_entry": int(candles[filled_at]["t"]),
            "t_exit": int(candles[exit_idx]["t"]) if exit_idx is not None else None,
            "direction": "buy" if bullish else "sell",
            "entry": round(entry, 6), "stop": round(stop, 6), "target": round(target, 6),
            "exit": round(exit_price, 6) if exit_price is not None else None,
            "outcome": outcome, "r": round(r_multiple, 3),
            "block": {"from": round(z_low, 6), "to": round(z_high, 6), "t": int(block["t"])},
        })
        if len(trades) >= max_trades:
            break

    wins = [t for t in trades if t["outcome"] == "win"]
    losses = [t for t in trades if t["outcome"] == "loss"]
    closed = [t for t in trades if t["outcome"] in ("win", "loss")]
    total_r = sum(t["r"] for t in trades)
    gross_win = sum(t["r"] for t in wins)
    gross_loss = abs(sum(t["r"] for t in losses))

    return {
        "setup": "BOS + order block retest",
        "params": {"rr": rr, "entry_window": entry_window, "stop_buffer_atr": stop_buffer_atr,
                   "spread": spread, "tf": tf},
        "candles_tested": len(candles),
        "from": int(candles[0]["t"]), "to": int(candles[-1]["t"]),
        "trades": len(trades),
        "closed": len(closed),
        "wins": len(wins), "losses": len(losses),
        "win_rate": round(len(wins) / len(closed) * 100, 1) if closed else None,
        "total_r": round(total_r, 2),
        "expectancy_r": round(total_r / len(closed), 3) if closed else None,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
        "max_drawdown_r": round(max_dd, 2),
        "equity_curve": _curve(trades),
        "sample": trades[-25:],
        "honest_notes": [
            "النتائج على بيانات Yahoo التاريخية على فريم %s، مش على حساب حقيقي." % tf,
            "لو الشمعة لمست الاستوب والهدف مع بعض، بتحسب خسارة (القراءة المتحفظة).",
            "مفيش هنا سبريد أو عمولة افتراضية غير اللي انت حاطه، فالأرقام متفائلة شوية.",
            "عدد الصفقات %d بس، فأي نسبة نجاح عليها مش دليل إحصائي قوي." % len(trades),
        ],
    }


def _curve(trades: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    eq = 0.0
    out = []
    for t in trades:
        eq += t["r"]
        out.append({"t": t["t_exit"] or t["t_entry"], "equity": round(eq, 3)})
    return out
