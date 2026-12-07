# expert_bot/db.py
"""Database management for Expert Picks trading bot.
Persists trades, calls, outcomes, and statistics in SQLite.
"""

import sqlite3
import os
import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "expert_trades.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
        expert_name TEXT NOT NULL,
        symbol TEXT NOT NULL,
        side TEXT NOT NULL,                -- BUY (LONG) or SELL (SHORT)
        leverage INTEGER NOT NULL,          -- Capped at max 10
        margin_inr REAL NOT NULL,          -- Exactly 100 INR
        entry_price REAL NOT NULL,
        tp_price REAL,
        sl_price REAL,
        exit_price REAL,
        quantity REAL NOT NULL,
        position_id TEXT,
        order_id TEXT,
        status TEXT DEFAULT 'ACTIVE',      -- ACTIVE, TP_HIT, SL_HIT, CLOSED_MANUALLY, FAILED
        pnl_inr REAL DEFAULT 0.0,
        roi_pct REAL DEFAULT 0.0,
        close_timestamp DATETIME,
        notes TEXT
    )
    """)
    conn.commit()
    return conn


def init_db():
    conn = get_connection()
    conn.close()


def record_trade(expert_name: str, symbol: str, side: str, leverage: int, margin_inr: float,
                 entry_price: float, tp_price: float, sl_price: float, quantity: float,
                 position_id: str = None, order_id: str = None, status: str = 'ACTIVE', notes: str = None) -> int:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO trades (
        expert_name, symbol, side, leverage, margin_inr, entry_price,
        tp_price, sl_price, quantity, position_id, order_id, status, notes
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        expert_name, symbol, side.upper(), leverage, margin_inr, entry_price,
        tp_price, sl_price, quantity, position_id, order_id, status, notes
    ))
    trade_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return trade_id


def close_trade(trade_id: int, exit_price: float, status: str, pnl_inr: float, roi_pct: float):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE trades
    SET exit_price = ?,
        status = ?,
        pnl_inr = ?,
        roi_pct = ?,
        close_timestamp = CURRENT_TIMESTAMP
    WHERE id = ?
    """, (exit_price, status, pnl_inr, roi_pct, trade_id))
    conn.commit()
    conn.close()


def get_active_trades():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM trades WHERE status = 'ACTIVE'")
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_expert_stats_7d():
    """Calculate 7-day rolling performance breakdown per expert."""
    conn = get_connection()
    cursor = conn.cursor()
    
    seven_days_ago = (datetime.datetime.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    
    cursor.execute("""
    SELECT 
        expert_name,
        COUNT(*) as total_calls,
        SUM(CASE WHEN status IN ('TP_HIT', 'CLOSED_MANUALLY') AND pnl_inr > 0 THEN 1 ELSE 0 END) as wins,
        SUM(CASE WHEN status = 'SL_HIT' OR (status = 'CLOSED_MANUALLY' AND pnl_inr <= 0) THEN 1 ELSE 0 END) as losses,
        SUM(CASE WHEN status = 'ACTIVE' THEN 1 ELSE 0 END) as active,
        SUM(pnl_inr) as net_pnl_inr,
        AVG(roi_pct) as avg_roi_pct,
        MAX(pnl_inr) as best_trade_pnl,
        MIN(pnl_inr) as worst_trade_pnl
    FROM trades
    WHERE timestamp >= ?
    GROUP BY expert_name
    """, (seven_days_ago,))
    
    rows = cursor.fetchall()
    conn.close()
    
    results = []
    for r in rows:
        d = dict(r)
        closed_trades = (d["wins"] or 0) + (d["losses"] or 0)
        win_rate = (d["wins"] / closed_trades * 100.0) if closed_trades > 0 else 0.0
        d["win_rate"] = round(win_rate, 2)
        d["net_pnl_inr"] = round(d["net_pnl_inr"] or 0.0, 2)
        d["avg_roi_pct"] = round(d["avg_roi_pct"] or 0.0, 2)
        results.append(d)
        
    return results

if __name__ == "__main__":
    init_db()
    print("Database initialized successfully at:", DB_PATH)
