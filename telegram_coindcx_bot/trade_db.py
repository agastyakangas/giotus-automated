# telegram_coindcx_bot/trade_db.py
"""SQLite Trade Database for Persistence, Atomic Position Locking, Daily Risk State, and Fee Accounting."""

import sqlite3
import hashlib
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List, Tuple
import config


def normalize_symbol(symbol: str) -> str:
    """Normalize symbol representations (BTC/USDT, B-BTC_USDT, btcusdt) -> BTCUSDT."""
    return (
        str(symbol or "")
        .strip()
        .upper()
        .replace("B-", "")
        .replace("I-", "")
        .replace("/", "")
        .replace("_", "")
    )


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.Error:
        pass
    return conn


def init_db():
    """Create database tables and run safe schema migrations."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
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
                symbol TEXT,
                side TEXT NOT NULL,
                order_type TEXT DEFAULT 'LIMIT',
                entry_price REAL,
                intended_price REAL,
                avg_fill_price REAL,
                take_profit REAL,
                take_profit_2 REAL,
                stop_loss REAL,
                leverage INTEGER,
                margin_inr REAL,
                risk_usdt REAL,
                quantity REAL,
                exec_quantity REAL DEFAULT 0,
                unfilled_quantity REAL DEFAULT 0,
                order_id TEXT,
                sl_order_id TEXT,
                tp1_order_id TEXT,
                tp2_order_id TEXT,
                status TEXT NOT NULL,
                reject_reason TEXT,
                raw_text TEXT,
                strategy TEXT,
                maker_fee_rate REAL,
                taker_fee_rate REAL,
                entry_fee_usdt REAL DEFAULT 0,
                exit_fee_usdt REAL DEFAULT 0,
                funding_fee_usdt REAL DEFAULT 0,
                tax_usdt REAL DEFAULT 0,
                slippage_usdt REAL DEFAULT 0,
                gross_pnl_usdt REAL DEFAULT 0,
                net_pnl_usdt REAL DEFAULT 0,
                fee_source TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS position_reservations (
                symbol TEXT PRIMARY KEY,
                side TEXT NOT NULL,
                owner_token TEXT NOT NULL,
                status TEXT NOT NULL,
                order_id TEXT,
                created_at_epoch REAL NOT NULL,
                expires_at_epoch REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS daily_risk_state (
                trade_date TEXT PRIMARY KEY,
                starting_equity_usdt REAL NOT NULL,
                realized_pnl_usdt REAL DEFAULT 0,
                fees_usdt REAL DEFAULT 0,
                funding_usdt REAL DEFAULT 0,
                halted INTEGER DEFAULT 0,
                halt_reason TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_state (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        extra_columns = [
            ("symbol", "TEXT"),
            ("order_type", "TEXT DEFAULT 'LIMIT'"),
            ("intended_price", "REAL"),
            ("avg_fill_price", "REAL"),
            ("take_profit_2", "REAL"),
            ("risk_usdt", "REAL"),
            ("exec_quantity", "REAL DEFAULT 0"),
            ("unfilled_quantity", "REAL DEFAULT 0"),
            ("sl_order_id", "TEXT"),
            ("tp1_order_id", "TEXT"),
            ("tp2_order_id", "TEXT"),
            ("strategy", "TEXT"),
            ("maker_fee_rate", "REAL"),
            ("taker_fee_rate", "REAL"),
            ("entry_fee_usdt", "REAL DEFAULT 0"),
            ("exit_fee_usdt", "REAL DEFAULT 0"),
            ("funding_fee_usdt", "REAL DEFAULT 0"),
            ("tax_usdt", "REAL DEFAULT 0"),
            ("slippage_usdt", "REAL DEFAULT 0"),
            ("gross_pnl_usdt", "REAL DEFAULT 0"),
            ("net_pnl_usdt", "REAL DEFAULT 0"),
            ("fee_source", "TEXT"),
            ("updated_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
        ]
        existing = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(trades)").fetchall()
        }
        for col_name, col_def in extra_columns:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE trades ADD COLUMN {col_name} {col_def}")

        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def is_message_already_processed(channel: str, text: str) -> bool:
    """Return True if message content has already been parsed and processed."""
    msg_hash = hashlib.sha256(f"{channel}:{text.strip()}".encode()).hexdigest()
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM processed_messages WHERE msg_hash = ?", (msg_hash,))
        return cur.fetchone() is not None
    finally:
        conn.close()


def mark_message_processed(channel: str, text: str):
    """Mark message content hash as processed."""
    msg_hash = hashlib.sha256(f"{channel}:{text.strip()}".encode()).hexdigest()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT OR IGNORE INTO processed_messages (msg_hash, channel, processed_at) VALUES (?, ?, ?)",
            (msg_hash, channel, _utc_now()),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def acquire_position_reservation(
    symbol: str,
    side: str,
    owner_token: str,
    ttl_seconds: Optional[int] = None,
    max_reservations: Optional[int] = None,
) -> Tuple[bool, str]:
    """Atomically reserve a symbol slot using BEGIN IMMEDIATE so concurrent signals cannot race.

    Returns:
        (acquired, reason)
    """
    norm_sym = normalize_symbol(symbol)
    now_epoch = datetime.now(timezone.utc).timestamp()
    ttl = ttl_seconds or config.POSITION_RESERVATION_TTL_SECONDS
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        # Clear stale in-flight reservations whose TTL expired without becoming an open exchange order
        conn.execute(
            "DELETE FROM position_reservations WHERE status = 'RESERVED' AND expires_at_epoch <= ?",
            (now_epoch,),
        )
        existing = conn.execute(
            "SELECT side, status, owner_token FROM position_reservations WHERE symbol = ?",
            (norm_sym,),
        ).fetchone()
        if existing:
            conn.execute("ROLLBACK")
            return False, (
                f"Atomic DB lock active for {norm_sym} "
                f"(status={existing['status']}, side={existing['side']})."
            )

        if max_reservations is not None:
            cnt_row = conn.execute("SELECT COUNT(*) AS cnt FROM position_reservations").fetchone()
            active_cnt = int(cnt_row["cnt"]) if cnt_row else 0
            if active_cnt >= max_reservations:
                conn.execute("ROLLBACK")
                return False, f"Concurrent DB reservation cap reached ({active_cnt}/{max_reservations})."

        conn.execute(
            """
            INSERT INTO position_reservations (symbol, side, owner_token, status, order_id, created_at_epoch, expires_at_epoch)
            VALUES (?, ?, ?, 'RESERVED', NULL, ?, ?)
            """,
            (norm_sym, side.upper(), owner_token, now_epoch, now_epoch + ttl),
        )
        conn.execute("COMMIT")
        return True, "Reserved"
    except sqlite3.IntegrityError:
        conn.execute("ROLLBACK")
        return False, f"Atomic DB lock conflict for {norm_sym}."
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def update_position_reservation(
    symbol: str,
    status: str,
    order_id: Optional[str] = None,
    owner_token: Optional[str] = None,
):
    """Promote an atomic symbol reservation (e.g. 'PENDING_ENTRY' or 'OPEN')."""
    norm_sym = normalize_symbol(symbol)
    now_epoch = datetime.now(timezone.utc).timestamp()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        if owner_token:
            conn.execute(
                """
                UPDATE position_reservations
                SET status = ?, order_id = COALESCE(?, order_id), expires_at_epoch = ?
                WHERE symbol = ? AND owner_token = ?
                """,
                (status, order_id, now_epoch + 86400, norm_sym, owner_token),
            )
        else:
            conn.execute(
                """
                UPDATE position_reservations
                SET status = ?, order_id = COALESCE(?, order_id), expires_at_epoch = ?
                WHERE symbol = ?
                """,
                (status, order_id, now_epoch + 86400, norm_sym),
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def release_position_reservation(symbol: str, owner_token: Optional[str] = None):
    """Release symbol lock after failure, unfilled cancellation, or confirmed flat position."""
    norm_sym = normalize_symbol(symbol)
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        if owner_token:
            conn.execute(
                "DELETE FROM position_reservations WHERE symbol = ? AND owner_token = ?",
                (norm_sym, owner_token),
            )
        else:
            conn.execute("DELETE FROM position_reservations WHERE symbol = ?", (norm_sym,))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def list_active_reservations() -> List[Dict[str, Any]]:
    now_epoch = datetime.now(timezone.utc).timestamp()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "DELETE FROM position_reservations WHERE status = 'RESERVED' AND expires_at_epoch <= ?",
            (now_epoch,),
        )
        rows = conn.execute("SELECT * FROM position_reservations").fetchall()
        conn.execute("COMMIT")
        return [dict(r) for r in rows]
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def record_trade(data: Dict[str, Any]) -> int:
    """Insert a new trade record into the database and return its row ID."""
    now = _utc_now()
    norm_sym = normalize_symbol(data.get("symbol") or data.get("pair", ""))
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO trades (
                telegram_msg_id, pair, symbol, side, order_type, entry_price, intended_price, avg_fill_price,
                take_profit, take_profit_2, stop_loss, leverage, margin_inr, risk_usdt,
                quantity, exec_quantity, unfilled_quantity,
                order_id, sl_order_id, tp1_order_id, tp2_order_id,
                status, reject_reason, raw_text, strategy,
                maker_fee_rate, taker_fee_rate, entry_fee_usdt, exit_fee_usdt, funding_fee_usdt,
                tax_usdt, slippage_usdt, gross_pnl_usdt, net_pnl_usdt, fee_source,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            str(data.get("telegram_msg_id", "")),
            data.get("pair", ""),
            norm_sym,
            data.get("side", ""),
            data.get("order_type", config.ENTRY_ORDER_TYPE),
            data.get("entry_price"),
            data.get("intended_price"),
            data.get("avg_fill_price"),
            data.get("primary_tp"),
            data.get("take_profit_2"),
            data.get("stop_loss"),
            data.get("leverage"),
            float(data.get("margin_inr", 0) or 0),
            data.get("risk_usdt"),
            float(data.get("quantity", 0) or 0),
            float(data.get("exec_quantity", 0) or 0),
            float(data.get("unfilled_quantity", 0) or 0),
            data.get("order_id"),
            data.get("sl_order_id"),
            data.get("tp1_order_id"),
            data.get("tp2_order_id"),
            data.get("status", "PENDING"),
            data.get("reject_reason"),
            data.get("raw_text"),
            data.get("strategy", "Reduce-Only Partial TP + Full SL"),
            data.get("maker_fee_rate"),
            data.get("taker_fee_rate"),
            float(data.get("entry_fee_usdt", 0) or 0),
            float(data.get("exit_fee_usdt", 0) or 0),
            float(data.get("funding_fee_usdt", 0) or 0),
            float(data.get("tax_usdt", 0) or 0),
            float(data.get("slippage_usdt", 0) or 0),
            float(data.get("gross_pnl_usdt", 0) or 0),
            float(data.get("net_pnl_usdt", 0) or 0),
            data.get("fee_source"),
            now,
            now,
        ))
        rowid = cur.lastrowid
        conn.execute("COMMIT")
        return rowid
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def update_trade_fields(trade_id: int, fields: Dict[str, Any]):
    """Safely update specified columns on an existing trade record."""
    if not fields:
        return
    allowed = {
        "order_type", "entry_price", "intended_price", "avg_fill_price", "exec_quantity", "unfilled_quantity",
        "order_id", "sl_order_id", "tp1_order_id", "tp2_order_id", "status", "reject_reason",
        "entry_fee_usdt", "exit_fee_usdt", "funding_fee_usdt", "tax_usdt", "slippage_usdt",
        "gross_pnl_usdt", "net_pnl_usdt", "fee_source",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return
    updates["updated_at"] = _utc_now()
    assignments = ", ".join(f"{k} = ?" for k in updates)
    vals = list(updates.values()) + [trade_id]
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"UPDATE trades SET {assignments} WHERE id = ?", vals)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def get_open_tracked_trades() -> List[Dict[str, Any]]:
    """Return trades believed open locally for position reconciliation."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM trades WHERE status IN ('EXECUTED', 'FILLED', 'PARTIALLY_FILLED', 'PARTIALLY_FILLED_CANCELLED', 'OPEN') ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def count_active_trades() -> int:
    """Count how many executed trades are currently active."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM trades WHERE status IN ('EXECUTED', 'FILLED', 'PARTIALLY_FILLED', 'PARTIALLY_FILLED_CANCELLED', 'OPEN')"
        ).fetchone()
        return row[0] if row else 0
    finally:
        conn.close()


def get_recent_trades(limit: int = 10) -> List[Dict[str, Any]]:
    """Fetch recent trade records."""
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM trades ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_or_init_daily_risk_state(current_equity_usdt: float, trade_date: Optional[str] = None) -> Dict[str, Any]:
    """Ensure a daily_risk_state row exists for today and return it."""
    day = trade_date or _today_key()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM daily_risk_state WHERE trade_date = ?", (day,)).fetchone()
        if not row:
            conn.execute(
                """
                INSERT INTO daily_risk_state (trade_date, starting_equity_usdt, realized_pnl_usdt, fees_usdt, funding_usdt, halted, halt_reason, updated_at)
                VALUES (?, ?, 0, 0, 0, 0, NULL, ?)
                """,
                (day, float(current_equity_usdt), _utc_now()),
            )
            row = conn.execute("SELECT * FROM daily_risk_state WHERE trade_date = ?", (day,)).fetchone()
        conn.execute("COMMIT")
        return dict(row)
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def update_daily_risk_metrics(
    realized_pnl_delta: float = 0.0,
    fees_delta: float = 0.0,
    funding_delta: float = 0.0,
    halt: Optional[bool] = None,
    halt_reason: Optional[str] = None,
    trade_date: Optional[str] = None,
):
    """Update daily PnL, fees, funding, or halt state."""
    day = trade_date or _today_key()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM daily_risk_state WHERE trade_date = ?", (day,)).fetchone()
        if row:
            new_halt = int(halt) if halt is not None else int(row["halted"])
            new_reason = halt_reason if halt_reason is not None else row["halt_reason"]
            conn.execute(
                """
                UPDATE daily_risk_state
                SET realized_pnl_usdt = realized_pnl_usdt + ?,
                    fees_usdt = fees_usdt + ?,
                    funding_usdt = funding_usdt + ?,
                    halted = ?,
                    halt_reason = ?,
                    updated_at = ?
                WHERE trade_date = ?
                """,
                (realized_pnl_delta, fees_delta, funding_delta, new_halt, new_reason, _utc_now(), day),
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def get_bot_state(key: str, default: Optional[str] = None) -> Optional[str]:
    conn = get_connection()
    try:
        row = conn.execute("SELECT value FROM bot_state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default
    finally:
        conn.close()


def set_bot_state(key: str, value: Optional[str]):
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO bot_state (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, None if value is None else str(value), _utc_now()),
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
