"""Paper trading and the trade journal (SQLite).

Honest labels only: a paper trade is simulated and is stored with mode='paper'.
Nothing here can place a real order - there is no broker connection at all.
"""
from __future__ import annotations

import os
import sqlite3
import time
from typing import Any, Dict, List, Optional

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "data"))
DB_PATH = os.environ.get("DB_PATH", os.path.join(DATA_DIR, "journal.db"))


def _conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init() -> None:
    with _conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS paper_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                tf TEXT NOT NULL,
                direction TEXT NOT NULL,
                entry REAL NOT NULL,
                stop REAL NOT NULL,
                target REAL NOT NULL,
                lots REAL NOT NULL DEFAULT 0.01,
                opened_at INTEGER NOT NULL,
                closed_at INTEGER,
                exit_price REAL,
                outcome TEXT,
                r_multiple REAL,
                note TEXT,
                mode TEXT NOT NULL DEFAULT 'paper'
            )
        """)


def open_trade(symbol: str, tf: str, direction: str, entry: float, stop: float,
               target: float, lots: float = 0.01, note: str = "") -> Dict[str, Any]:
    risk = abs(entry - stop)
    if risk <= 0:
        raise ValueError("الاستوب لازم يكون بعيد عن الدخول")
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO paper_trades (symbol, tf, direction, entry, stop, target, lots, opened_at, note, mode)"
            " VALUES (?,?,?,?,?,?,?,?,?, 'paper')",
            (symbol, tf, direction, entry, stop, target, lots, int(time.time()), note),
        )
        trade_id = cur.lastrowid
    return get_trade(trade_id)


def close_trade(trade_id: int, exit_price: float, outcome: Optional[str] = None) -> Dict[str, Any]:
    trade = get_trade(trade_id)
    if not trade:
        raise ValueError("الصفقة مش موجودة")
    if trade["closed_at"]:
        return trade
    risk = abs(trade["entry"] - trade["stop"])
    direction = 1 if trade["direction"] == "buy" else -1
    r = (exit_price - trade["entry"]) * direction / risk if risk else 0.0
    if outcome is None:
        outcome = "win" if r > 0 else ("loss" if r < 0 else "breakeven")
    with _conn() as conn:
        conn.execute("UPDATE paper_trades SET closed_at=?, exit_price=?, outcome=?, r_multiple=? WHERE id=?",
                     (int(time.time()), exit_price, outcome, round(r, 3), trade_id))
    return get_trade(trade_id)


def get_trade(trade_id: int) -> Optional[Dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM paper_trades WHERE id=?", (trade_id,)).fetchone()
    return dict(row) if row else None


def list_trades(limit: int = 100) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute("SELECT * FROM paper_trades ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def stats() -> Dict[str, Any]:
    trades = list_trades(1000)
    closed = [t for t in trades if t["closed_at"]]
    wins = [t for t in closed if (t["r_multiple"] or 0) > 0]
    losses = [t for t in closed if (t["r_multiple"] or 0) < 0]
    total_r = sum(t["r_multiple"] or 0 for t in closed)
    return {
        "mode": "paper",
        "open": len([t for t in trades if not t["closed_at"]]),
        "closed": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(closed) * 100, 1) if closed else None,
        "total_r": round(total_r, 2),
        "expectancy_r": round(total_r / len(closed), 3) if closed else None,
    }
