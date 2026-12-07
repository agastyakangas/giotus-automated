# telegram_coindcx_bot/trade_db.py
"""SQLite Trade Database for Persistence and Duplicate Message Prevention."""

import sqlite3
import hashlib
from datetime import datetime
from typing import Optional, Dict, Any, List
import config


def get_connection():
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create database tables if they do not exist."""
    conn = get_connection()
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS processed_messages (
                msg_hash TEXT PRIMARY KEY,
                channel TEXT,
                processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_msg_id TEXT,
                pair TEXT NOT NULL,
                side TEXT NOT NULL,
                entry_price REAL,
                take_profit REAL,
                take_profit_2 REAL,
                stop_loss REAL,
                leverage INTEGER,
                margin_inr REAL,
                quantity REAL,
                order_id TEXT,
                status TEXT NOT NULL,
                reject_reason TEXT,
                raw_text TEXT,
                strategy TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Safe migration if columns don't exist in existing DB
        try:
            conn.execute("ALTER TABLE trades ADD COLUMN take_profit_2 REAL")
        except Exception:
            pass
        try:
            conn.execute("ALTER TABLE trades ADD COLUMN strategy TEXT")
        except Exception:
            pass


def is_message_already_processed(channel: str, text: str) -> bool:
    """Return True if message content has already been parsed and processed."""
    msg_hash = hashlib.sha256(f"{channel}:{text.strip()}".encode()).hexdigest()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM processed_messages WHERE msg_hash = ?", (msg_hash,))
    return cur.fetchone() is not None


def mark_message_processed(channel: str, text: str):
    """Mark message content hash as processed."""
    msg_hash = hashlib.sha256(f"{channel}:{text.strip()}".encode()).hexdigest()
    conn = get_connection()
    with conn:
        conn.execute("""
            INSERT OR IGNORE INTO processed_messages (msg_hash, channel, processed_at)
            VALUES (?, ?, ?)
        """, (msg_hash, channel, datetime.utcnow()))


def record_trade(data: Dict[str, Any]) -> int:
    """Insert a new trade record into the database and return its row ID."""
    conn = get_connection()
    with conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO trades (
                telegram_msg_id, pair, side, entry_price, take_profit, take_profit_2, stop_loss,
                leverage, margin_inr, quantity, order_id, status, reject_reason,
                raw_text, strategy, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            str(data.get("telegram_msg_id", "")),
            data.get("pair", ""),
            data.get("side", ""),
            data.get("entry_price"),
            data.get("primary_tp"),
            data.get("take_profit_2"),
            data.get("stop_loss"),
            data.get("leverage"),
            float(data.get("margin_inr", 0)),
            float(data.get("quantity", 0)),
            data.get("order_id"),
            data.get("status", "PENDING"),
            data.get("reject_reason"),
            data.get("raw_text"),
            data.get("strategy", "50/50 Split"),
            datetime.utcnow()
        ))
        return cur.lastrowid


def count_active_trades() -> int:
    """Count how many executed trades are currently active."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM trades WHERE status IN ('EXECUTED', 'FILLED')")
    row = cur.fetchone()
    return row[0] if row else 0


def get_recent_trades(limit: int = 10) -> List[Dict[str, Any]]:
    """Fetch recent trade records."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM trades ORDER BY id DESC LIMIT ?", (limit,))
    rows = cur.fetchall()
    return [dict(r) for r in rows]
