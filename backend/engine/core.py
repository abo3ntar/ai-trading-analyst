"""Candle primitives and indicator math.

Everything here is pure Python (no numpy/pandas) so the same modules run on the
server and can be unit-tested anywhere.

A candle is a plain dict: {"t": epoch_seconds_utc, "o","h","l","c","v": float}
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

Candle = Dict[str, Any]

TF_MINUTES = {
    "1m": 1, "5m": 5, "15m": 15, "30m": 30,
    "1h": 60, "4h": 240, "1d": 1440, "1wk": 10080,
}

TF_AR = {
    "1m": "دقيقة", "5m": "٥ دقايق", "15m": "١٥ دقيقة", "30m": "٣٠ دقيقة",
    "1h": "الساعة", "4h": "٤ ساعات", "1d": "اليومي", "1wk": "الأسبوعي",
}


def tf_minutes(tf: str) -> int:
    return TF_MINUTES[tf]


def candle_time(c: Candle) -> int:
    return int(c["t"])


def aggregate(candles: List[Candle], factor: int) -> List[Candle]:
    """Aggregate N consecutive candles into one (e.g. 1h -> 4h)."""
    if factor <= 1:
        return list(candles)
    out: List[Candle] = []
    bucket: List[Candle] = []
    for c in candles:
        bucket.append(c)
        if len(bucket) == factor:
            out.append(_merge(bucket))
            bucket = []
    if bucket and out:
        # keep the incomplete tail out: a partial bar is not a closed bar
        pass
    return out


def aggregate_to_tf(candles: List[Candle], from_tf: str, to_tf: str) -> List[Candle]:
    src = tf_minutes(from_tf)
    dst = tf_minutes(to_tf)
    if dst <= src:
        return list(candles)
    return aggregate(candles, dst // src)


def _merge(group: List[Candle]) -> Candle:
    return {
        "t": int(group[0]["t"]),
        "o": float(group[0]["o"]),
        "h": max(float(c["h"]) for c in group),
        "l": min(float(c["l"]) for c in group),
        "c": float(group[-1]["c"]),
        "v": float(sum(float(c.get("v") or 0.0) for c in group)),
    }


def closes(candles: List[Candle]) -> List[float]:
    return [float(c["c"]) for c in candles]


def true_ranges(candles: List[Candle]) -> List[float]:
    out = []
    for i, c in enumerate(candles):
        if i == 0:
            out.append(float(c["h"]) - float(c["l"]))
        else:
            prev_close = float(candles[i - 1]["c"])
            out.append(max(float(c["h"]) - float(c["l"]),
                           abs(float(c["h"]) - prev_close),
                           abs(float(c["l"]) - prev_close)))
    return out


def atr_series(candles: List[Candle], period: int = 14) -> List[Optional[float]]:
    tr = true_ranges(candles)
    out: List[Optional[float]] = [None] * len(candles)
    if len(candles) < period:
        return out
    first = sum(tr[:period]) / period
    out[period - 1] = first
    prev = first
    for i in range(period, len(candles)):
        prev = (prev * (period - 1) + tr[i]) / period
        out[i] = prev
    return out


def last_atr(candles: List[Candle], period: int = 14) -> float:
    series = atr_series(candles, period)
    for v in reversed(series):
        if v is not None:
            return float(v)
    # too few candles: fall back to average range
    if not candles:
        return 0.0
    rng = [float(c["h"]) - float(c["l"]) for c in candles]
    return sum(rng) / len(rng)


def ema_series(values: List[float], period: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(values)
    if len(values) < period:
        return out
    k = 2.0 / (period + 1.0)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def rsi_series(candles: List[Candle], period: int = 14) -> List[Optional[float]]:
    n = len(candles)
    out: List[Optional[float]] = [None] * n
    if n < period + 1:
        return out
    gains, losses = 0.0, 0.0
    for i in range(1, period + 1):
        change = float(candles[i]["c"]) - float(candles[i - 1]["c"])
        gains += max(change, 0.0)
        losses += max(-change, 0.0)
    avg_gain, avg_loss = gains / period, losses / period
    out[period] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    for i in range(period + 1, n):
        change = float(candles[i]["c"]) - float(candles[i - 1]["c"])
        avg_gain = (avg_gain * (period - 1) + max(change, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-change, 0.0)) / period
        out[i] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    return out


def macd_series(candles: List[Candle], fast: int = 12, slow: int = 26, signal: int = 9):
    values = closes(candles)
    fast_e = ema_series(values, fast)
    slow_e = ema_series(values, slow)
    macd: List[Optional[float]] = [
        (fast_e[i] - slow_e[i]) if (fast_e[i] is not None and slow_e[i] is not None) else None
        for i in range(len(values))
    ]
    valid = [(i, v) for i, v in enumerate(macd) if v is not None]
    signal_line: List[Optional[float]] = [None] * len(values)
    if len(valid) >= signal:
        idx = [i for i, _ in valid]
        vals = [v for _, v in valid]
        sig = ema_series(vals, signal)
        for pos, i in enumerate(idx):
            signal_line[i] = sig[pos]
    return macd, signal_line


def round_price(value: float, digits: int = 5) -> float:
    if value is None:
        return None
    return round(float(value), digits)


def digits_for(symbol: str) -> int:
    s = symbol.upper()
    if "JPY" in s:
        return 3
    if s.startswith("XAU") or s in ("GC=F",):
        return 2
    if s.startswith("XAG"):
        return 3
    return 5
