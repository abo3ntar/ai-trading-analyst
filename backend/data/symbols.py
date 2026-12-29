"""Instrument catalogue.

`ticker` is the Yahoo Finance symbol actually used. Gold and the indices are
taken from the front-month futures contract because those trade almost around
the clock; the label says so, so nobody mistakes a futures chart for the spot
price. Spot FX pairs come from Yahoo's currency feed.
"""
from __future__ import annotations

from typing import Any, Dict, List

INSTRUMENTS: List[Dict[str, Any]] = [
    {"symbol": "XAUUSD", "name_ar": "الذهب", "name_en": "Gold", "ticker": "GC=F",
     "kind": "metal", "label_ar": "الذهب (عقود COMEX الآجلة)", "digits": 2},
    {"symbol": "EURUSD", "name_ar": "يورو/دولار", "name_en": "EUR/USD", "ticker": "EURUSD=X",
     "kind": "forex", "label_ar": "يورو دولار", "digits": 5},
    {"symbol": "GBPUSD", "name_ar": "باوند/دولار", "name_en": "GBP/USD", "ticker": "GBPUSD=X",
     "kind": "forex", "label_ar": "باوند دولار", "digits": 5},
    {"symbol": "USDJPY", "name_ar": "دولار/ين", "name_en": "USD/JPY", "ticker": "USDJPY=X",
     "kind": "forex", "label_ar": "دولار ين", "digits": 3},
    {"symbol": "AUDUSD", "name_ar": "أسترالي/دولار", "name_en": "AUD/USD", "ticker": "AUDUSD=X",
     "kind": "forex", "label_ar": "أسترالي دولار", "digits": 5},
    {"symbol": "USDCAD", "name_ar": "دولار/كندي", "name_en": "USD/CAD", "ticker": "USDCAD=X",
     "kind": "forex", "label_ar": "دولار كندي", "digits": 5},
    {"symbol": "US100", "name_ar": "ناسداك ١٠٠", "name_en": "NASDAQ 100", "ticker": "NQ=F",
     "kind": "index", "label_ar": "ناسداك ١٠٠ (عقود آجلة)", "digits": 2},
    {"symbol": "US30", "name_ar": "داو جونز", "name_en": "Dow Jones 30", "ticker": "YM=F",
     "kind": "index", "label_ar": "داو جونز (عقود آجلة)", "digits": 2},
    {"symbol": "SPX500", "name_ar": "S&P 500", "name_en": "S&P 500", "ticker": "ES=F",
     "kind": "index", "label_ar": "ستاندرد آند بورز ٥٠٠ (عقود آجلة)", "digits": 2},
    {"symbol": "BTCUSD", "name_ar": "البتكوين", "name_en": "Bitcoin", "ticker": "BTC-USD",
     "kind": "crypto", "label_ar": "البتكوين (سبوت)", "digits": 2},
    {"symbol": "ETHUSD", "name_ar": "الإيثيريوم", "name_en": "Ethereum", "ticker": "ETH-USD",
     "kind": "crypto", "label_ar": "الإيثيريوم (سبوت)", "digits": 2},
]

BY_SYMBOL: Dict[str, Dict[str, Any]] = {i["symbol"]: i for i in INSTRUMENTS}

# Yahoo constraints: interval -> (range, cache seconds)
TIMEFRAMES: Dict[str, Dict[str, Any]] = {
    "1m": {"interval": "1m", "range": "5d", "ttl": 20, "aggregate_from": None},
    "5m": {"interval": "5m", "range": "1mo", "ttl": 25, "aggregate_from": None},
    "15m": {"interval": "15m", "range": "1mo", "ttl": 30, "aggregate_from": None},
    "30m": {"interval": "30m", "range": "1mo", "ttl": 30, "aggregate_from": None},
    "1h": {"interval": "1h", "range": "3mo", "ttl": 60, "aggregate_from": None},
    "4h": {"interval": "1h", "range": "6mo", "ttl": 120, "aggregate_from": "1h"},
    "1d": {"interval": "1d", "range": "2y", "ttl": 300, "aggregate_from": None},
    "1wk": {"interval": "1wk", "range": "5y", "ttl": 600, "aggregate_from": None},
}


def get(symbol: str) -> Dict[str, Any]:
    return BY_SYMBOL.get(symbol.upper(), BY_SYMBOL["XAUUSD"])
