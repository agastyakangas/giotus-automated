# expert_bot/monitor.py
"""Position Monitor & Trade Outcome Updater.
Tracks active expert trades on CoinDCX:
- Detects if TP was hit or SL was triggered
- Computes final Profit/Loss (INR) and ROI (%)
- Closes and updates records in SQLite database
"""

import os
import sys
import time
from decimal import Decimal
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "crypto_bot"))
from coindcx_adapter import CoinDCXAdapter
import db

load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
load_dotenv(os.path.join(os.path.dirname(__file__), "..", "crypto_bot", ".env"))

API_KEY = os.getenv("API_KEY")
API_SECRET = os.getenv("API_SECRET")
MARGIN_CURRENCY = os.getenv("MARGIN_CURRENCY", "INR")
CONVERSION_RATE = Decimal("102")


def update_active_positions():
    """Poll CoinDCX to check status of all ACTIVE trades in SQLite."""
    adapter = CoinDCXAdapter(API_KEY, API_SECRET, sandbox=False)
    active_trades = db.get_active_trades()
    if not active_trades:
        print("[Monitor] No active expert trades to track right now.")
        return

    print(f"[Monitor] Checking {len(active_trades)} active expert trades...")

    for trade in active_trades:
        trade_id = trade["id"]
        pair = trade["symbol"]
        side = trade["side"]
        entry = Decimal(str(trade["entry_price"]))
        tp = Decimal(str(trade["tp_price"])) if trade["tp_price"] else None
        sl = Decimal(str(trade["sl_price"])) if trade["sl_price"] else None
        qty = Decimal(str(trade["quantity"]))
        margin_inr = Decimal(str(trade["margin_inr"]))
        expert = trade["expert_name"]

        # Check CoinDCX position
        pos = adapter.get_futures_position(pair, MARGIN_CURRENCY)
        is_still_open = pos and pos.get("active_pos", 0) != 0

        # Fetch current price
        try:
            ticker = adapter.fetch_ticker(pair)
            current_price = Decimal(str(ticker["last"]))
        except Exception as e:
            print(f"[Warning] Could not fetch live price for {pair}: {e}")
            continue

        if not is_still_open:
            # Position has closed on exchange (either TP or SL was filled)
            status = "CLOSED_MANUALLY"
            exit_price = current_price

            if side == "BUY":
                if tp and current_price >= tp:
                    status = "TP_HIT"
                    exit_price = tp
                elif sl and current_price <= sl:
                    status = "SL_HIT"
                    exit_price = sl
                pnl_usdt = (exit_price - entry) * qty
            else: # SELL
                if tp and current_price <= tp:
                    status = "TP_HIT"
                    exit_price = tp
                elif sl and current_price >= sl:
                    status = "SL_HIT"
                    exit_price = sl
                pnl_usdt = (entry - exit_price) * qty

            pnl_inr = round(float(pnl_usdt * CONVERSION_RATE), 2)
            roi_pct = round(float((pnl_inr / float(margin_inr)) * 100), 2)

            db.close_trade(trade_id, float(exit_price), status, pnl_inr, roi_pct)
            print(f"🎯 Trade #{trade_id} ({expert} on {pair}) CLOSED -> Status: {status} | PnL: ₹{pnl_inr} ({roi_pct}%)")
        else:
            # Still open - display unrealized PnL
            if side == "BUY":
                unrealized_usdt = (current_price - entry) * qty
            else:
                unrealized_usdt = (entry - current_price) * qty
            unrealized_inr = round(float(unrealized_usdt * CONVERSION_RATE), 2)
            print(f"⏳ Trade #{trade_id} ({expert} - {side} {pair}): Live @ {current_price} USDT | Unrealized PnL: ₹{unrealized_inr}")

if __name__ == "__main__":
    update_active_positions()
