"""Market data.

Primary source: Yahoo Finance's public chart endpoint (no key, no account).
It is unofficial: it rate-limits, and it changes. So this module is built around
four honest fallbacks, in order:

1. live fetch (throttled, retried across two hosts)
2. in-memory cache (seconds)
3. last good payload saved on disk, labelled `stale` with its timestamp
4. generated demo candles, labelled `demo`

The client always receives which one it got. Demo or stale data is never shown
as a live price.
"""
from __future__ import annotations

import json
import math
import os
import random
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import httpx

from ..engine.core import aggregate, tf_minutes
from . import symbols

YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
YAHOO_ALT = "https://query2.finance.yahoo.com/v8/finance/chart/{ticker}"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data"))
CACHE_DIR = os.path.join(DATA_DIR, "cache")

_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_last_error: Optional[str] = None
_last_request_at = 0.0
_down_until = 0.0          # circuit breaker: stop hammering a throttled upstream
MIN_GAP = 0.4              # be a polite client: at most ~2.5 requests/second
DOWN_SECONDS = 30


def _cache_get(key: str, ttl: int) -> Optional[Dict[str, Any]]:
    hit = _cache.get(key)
    if not hit:
        return None
    ts, value = hit
    if time.time() - ts > ttl:
        return None
    return value


def _cache_put(key: str, value: Dict[str, Any]) -> None:
    _cache[key] = (time.time(), value)


def _disk_path(key: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in key)
    return os.path.join(CACHE_DIR, safe + ".json")


def seed_cache() -> int:
    """Copy the bundled market snapshot into the runtime cache if it is empty.

    A fresh instance then has real (clearly stale-labelled) candles instead of
    generated ones when the upstream is throttled.
    """
    bundled = os.path.join(os.path.dirname(__file__), "..", "..", "data", "cache")
    copied = 0
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        if not os.path.isdir(bundled):
            return 0
        for name in os.listdir(bundled):
            if not name.endswith(".json"):
                continue
            target = os.path.join(CACHE_DIR, name)
            if os.path.exists(target):
                continue
            with open(os.path.join(bundled, name), "rb") as src, open(target, "wb") as dst:
                dst.write(src.read())
            copied += 1
    except OSError:
        return copied
    return copied


def _disk_get(key: str) -> Optional[Dict[str, Any]]:
    try:
        with open(_disk_path(key), "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        if payload.get("candles"):
            return payload
    except (OSError, ValueError):
        return None
    return None


def _disk_put(key: str, value: Dict[str, Any]) -> None:
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(_disk_path(key), "w", encoding="utf-8") as fh:
            json.dump(value, fh)
    except OSError:
        pass


def fetch(symbol: str, tf: str, allow_demo: bool = True) -> Dict[str, Any]:
    """Return {"candles": [...], "source": {...}} for one instrument/timeframe."""
    global _last_error, _down_until
    inst = symbols.get(symbol)
    conf = symbols.TIMEFRAMES.get(tf) or symbols.TIMEFRAMES["15m"]
    base_tf = conf["aggregate_from"] or tf
    base_conf = symbols.TIMEFRAMES[base_tf]
    key = "%s|%s" % (inst["ticker"], base_tf)
    payload = _cache_get(key, base_conf["ttl"])

    if payload is None:
        try:
            if time.time() < _down_until:
                raise RuntimeError("المصدر مش راد مؤقتاً (rate limit) - بستخدم آخر بيانات محفوظة")
            payload = _download(inst["ticker"], base_conf["interval"], base_conf["range"])
            _cache_put(key, payload)
            _disk_put(key, payload)
            _last_error = None
        except Exception as exc:  # noqa: BLE001
            _last_error = str(exc)
            if "rate limit" in str(exc) or "429" in str(exc) or "تعذر الوصول" in str(exc):
                _down_until = time.time() + DOWN_SECONDS
            payload = _disk_get(key)

    if payload is None:
        if not allow_demo:
            raise RuntimeError("تعذر جلب بيانات %s: %s" % (inst["symbol"], _last_error))
        demo = _demo_series(inst, base_tf)
        if conf["aggregate_from"]:
            demo = aggregate(demo, tf_minutes(tf) // tf_minutes(base_tf))
        return {
            "candles": demo,
            "source": {
                "kind": "demo", "provider": "demo", "live": False,
                "note": "بيانات تجريبية مولّدة محلياً - مش أسعار سوق حقيقية. المصدر الحقيقي مش راد: %s" % (_last_error or "غير معروف"),
                "ticker": inst["ticker"], "as_of": int(demo[-1]["t"]) if demo else None,
            },
        }

    stale = _last_error is not None
    candles = payload["candles"]
    if conf["aggregate_from"]:
        candles = aggregate(candles, tf_minutes(tf) // tf_minutes(base_tf))
    source = {
        "kind": "stale" if stale else "live",
        "provider": "Yahoo Finance",
        "live": not stale,
        "note": ("بيانات محفوظة من آخر تحديث ناجح - المصدر مش راد دلوقتي (%s)" % _last_error) if stale
                else ("بيانات %s من Yahoo Finance (قد يكون فيه تأخير بسيط حسب السوق)" % inst["label_ar"]),
        "ticker": inst["ticker"],
        "currency": payload.get("currency"),
        "exchange": payload.get("exchange"),
        "market_time": payload.get("market_time"),
        "as_of": int(candles[-1]["t"]) if candles else None,
        "fetched_at": payload.get("fetched_at"),
    }
    return {"candles": candles, "source": source}


def _download(ticker: str, interval: str, rng: str) -> Dict[str, Any]:
    global _last_request_at
    params = {"interval": interval, "range": rng, "includePrePost": "false", "events": "div,splits"}
    quoted = urllib.parse.quote(ticker)
    last_exc: Optional[Exception] = None
    payload: Optional[Dict[str, Any]] = None

    for attempt in range(5):
        gap = time.time() - _last_request_at
        if gap < MIN_GAP:
            time.sleep(MIN_GAP - gap)
        url = (YAHOO if attempt % 2 == 0 else YAHOO_ALT).format(ticker=quoted)
        try:
            with httpx.Client(timeout=20.0, follow_redirects=True,
                              headers={"User-Agent": UA, "Accept": "application/json,text/plain,*/*",
                                       "Accept-Language": "en-US,en;q=0.9"}) as client:
                resp = client.get(url, params=params)
            _last_request_at = time.time()
            if resp.status_code in (429, 999):
                last_exc = RuntimeError("rate limit (%d)" % resp.status_code)
                time.sleep(1.0 + attempt * 1.5)
                continue
            resp.raise_for_status()
            payload = resp.json()
            break
        except Exception as exc:  # noqa: BLE001
            _last_request_at = time.time()
            last_exc = exc
            time.sleep(0.6 + attempt * 1.0)

    if payload is None:
        raise RuntimeError("تعذر الوصول للمصدر بعد ٥ محاولات: %s" % last_exc)

    return parse_chart_payload(payload)


def parse_chart_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Parse one Yahoo chart payload. Separated so it can be tested on captured data."""
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise RuntimeError("Yahoo: %s" % chart["error"].get("description", "unknown error"))
    results = chart.get("result") or []
    if not results:
        raise RuntimeError("Yahoo رجّع نتيجة فاضية")
    result = results[0]
    meta = result.get("meta") or {}
    stamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []

    candles: List[Dict[str, Any]] = []
    for i, ts in enumerate(stamps):
        try:
            o, h, l, c = opens[i], highs[i], lows[i], closes[i]
        except IndexError:
            continue
        if None in (o, h, l, c):
            continue
        candles.append({"t": int(ts), "o": float(o), "h": float(h), "l": float(l),
                        "c": float(c), "v": float(volumes[i] or 0) if i < len(volumes) else 0.0})
    if not candles:
        raise RuntimeError("مفيش شموع صالحة في رد المصدر")
    return {"candles": candles, "currency": meta.get("currency"), "exchange": meta.get("fullExchangeName"),
            "market_time": meta.get("regularMarketTime"), "price": meta.get("regularMarketPrice"),
            "fetched_at": int(time.time())}


def _demo_series(inst: Dict[str, Any], tf: str) -> List[Dict[str, Any]]:
    """Deterministic synthetic series, used only when nothing real is available."""
    step = tf_minutes(tf) * 60
    base = {"XAUUSD": 2650.0, "US100": 21000.0, "US30": 44000.0, "SPX500": 6000.0}.get(inst["symbol"], 1.08)
    rng = random.Random(hash(inst["symbol"]) & 0xFFFF)
    now = int(time.time()) // step * step
    count = 600
    price = base
    out = []
    for i in range(count):
        drift = math.sin(i / 40.0) * base * 0.0006
        shock = rng.gauss(0, base * 0.0012)
        o = price
        c = max(0.0001, o + drift + shock)
        h = max(o, c) + abs(rng.gauss(0, base * 0.0006))
        l = min(o, c) - abs(rng.gauss(0, base * 0.0006))
        out.append({"t": now - (count - i) * step, "o": o, "h": h, "l": l, "c": c, "v": 0.0})
        price = c
    return out


def fetch_bundle(symbol: str, tf: str, frames: List[str],
                 allow_demo: bool = True) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, Any], List[str]]:
    """Fetch the selected timeframe plus every frame the MTF dashboard needs."""
    data: Dict[str, List[Dict[str, Any]]] = {}
    source: Dict[str, Any] = {}
    warnings: List[str] = []
    needed = list(dict.fromkeys([tf] + frames))
    for frame in needed:
        try:
            got = fetch(symbol, frame, allow_demo=allow_demo)
            data[frame] = got["candles"]
            if frame == tf:
                source = got["source"]
            elif got["source"]["kind"] == "demo":
                warnings.append("فريم %s جاي بيانات تجريبية" % frame)
        except Exception as exc:  # noqa: BLE001
            warnings.append("فريم %s مش متاح: %s" % (frame, exc))
    if not source:
        source = {"kind": "unavailable", "provider": "Yahoo Finance", "live": False,
                  "note": "المصدر مش راد دلوقتي", "as_of": None}
    return data, source, warnings
