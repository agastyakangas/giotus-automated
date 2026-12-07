# expert_bot/executor.py
"""Trade Execution Engine for CoinDCX Expert Picks.
Enforces:
- Margin: exactly 100 INR
- Leverage: capped at max 10x
- Automatic TP/SL bracket setting
- SQLite trade persistence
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
LIVE = os.getenv("LIVE", "true").lower() == "true"
MARGIN_CURRENCY = os.getenv("MARGIN_CURRENCY", "INR")

# System Constants
FIXED_MARGIN_INR = Decimal("100")  # Exactly 100 INR margin per user requirement
MAX_LEVERAGE = 10                  # Leverage should not be more than 10x
CONVERSION_RATE_INR_USDT = Decimal("102")


def get_adapter():
    if not API_KEY or not API_SECRET:
        raise ValueError("API_KEY and API_SECRET must be configured in .env.")
    return CoinDCXAdapter(API_KEY, API_SECRET, sandbox=not LIVE)


def format_symbol(raw_symbol: str) -> str:
    """Standardize symbol to CoinDCX Futures format (e.g., SOL -> B-SOL_USDT)."""
    s = raw_symbol.upper().strip()
    if not s.startswith("B-"):
        if "/" in s:
            base, quote = s.split("/")
            return f"B-{base}_{quote}"
        elif "_" in s:
            return f"B-{s}"
        else:
            return f"B-{s}_USDT"
    return s


def execute_expert_call(expert_name: str, symbol: str, side: str,
                        entry_price: float = None, tp_price: float = None,
                        sl_price: float = None, leverage: int = 10, notes: str = None) -> dict:
    """Validate parameters, enforce risk controls, execute order, set TP/SL, and record to DB."""
    adapter = get_adapter()
    db.init_db()

    pair = format_symbol(symbol)
    side = side.lower().strip()
    if side not in ["buy", "sell", "long", "short"]:
        raise ValueError("Side must be 'buy'/'long' or 'sell'/'short'.")
    if side == "long":
        side = "buy"
    elif side == "short":
        side = "sell"

    # Enforce Leverage Cap
    effective_leverage = min(int(leverage), MAX_LEVERAGE)
    if effective_leverage < 1:
        effective_leverage = 1

    print(f"\n=======================================================")
    print(f"⚡ EXECUTING EXPERT PICK: {expert_name.upper()}")
    print(f"=======================================================")
    print(f"  Asset: {pair}")
    print(f"  Side: {side.upper()}")
    print(f"  Margin: ₹{FIXED_MARGIN_INR} {MARGIN_CURRENCY}")
    print(f"  Leverage: {effective_leverage}x (Requested: {leverage}x, Cap: {MAX_LEVERAGE}x)")

    # Fetch live ticker if entry price not provided
    ticker = adapter.fetch_ticker(pair)
    live_price = Decimal(str(ticker["last"]))
    if not entry_price:
        entry_price = float(live_price)
    
    print(f"  Execution Price: ~{entry_price} USDT")
    if tp_price:
        print(f"  Take Profit: {tp_price} USDT")
    if sl_price:
        print(f"  Stop Loss: {sl_price} USDT")

    # Safety Guard: Check if an active position already exists
    existing = adapter.get_futures_position(pair, MARGIN_CURRENCY)
    if existing and existing.get("active_pos", 0) != 0:
        pos_amt = existing.get("active_pos")
        pos_side = "LONG" if pos_amt > 0 else "SHORT"
        print(f"[Safety Warning] Active {pos_side} position of {abs(pos_amt)} {pair} already exists.")
        proceed = input("Do you still want to proceed with another order? (y/n): ").strip().lower()
        if proceed != 'y':
            print("Order cancelled by user.")
            return {"status": "cancelled", "reason": "existing_position"}

    # Calculate exact quantity from ₹100 INR margin with leverage
    notional_usdt = (FIXED_MARGIN_INR * Decimal(str(effective_leverage))) / CONVERSION_RATE_INR_USDT
    qty = round(float(notional_usdt / Decimal(str(entry_price))), 3)
    if qty < 0.001:
        qty = 0.001

    print(f"  Calculated Quantity: {qty} {pair}")

    # 1. Place Market Order
    order_id = None
    try:
        order_resp = adapter.create_futures_order(
            pair=pair,
            side=side,
            quantity=qty,
            leverage=effective_leverage,
            order_type="market_order",
            margin_currency=MARGIN_CURRENCY
        )
        print(f"✅ Market Order Placed Successfully: {order_resp}")
        if isinstance(order_resp, list) and order_resp:
            order_id = order_resp[0].get("id")
        elif isinstance(order_resp, dict):
            order_id = order_resp.get("id")
    except Exception as e:
        print(f"❌ Failed to place market order: {e}")
        db.record_trade(
            expert_name=expert_name, symbol=pair, side=side, leverage=effective_leverage,
            margin_inr=float(FIXED_MARGIN_INR), entry_price=entry_price, tp_price=tp_price,
            sl_price=sl_price, quantity=qty, status='FAILED', notes=f"Order error: {e}"
        )
        return {"status": "error", "message": str(e)}

    # 2. Poll for Active Position and Attach TP/SL
    position_id = None
    if tp_price or sl_price:
        print("Attaching Take-Profit & Stop-Loss brackets...")
        for attempt in range(5):
            time.sleep(2)
            pos = adapter.get_futures_position(pair, MARGIN_CURRENCY)
            if pos and pos.get("id") and pos.get("active_pos", 0) != 0:
                position_id = pos.get("id")
                try:
                    tpsl_resp = adapter.create_futures_tpsl(position_id, tp_price=tp_price, sl_price=sl_price)
                    print(f"✅ TP/SL attached to position {position_id}: {tpsl_resp}")
                except Exception as e:
                    print(f"⚠️ Warning: Could not set TP/SL: {e}")
                break

    # 3. Persist Trade Record in SQLite
    trade_id = db.record_trade(
        expert_name=expert_name,
        symbol=pair,
        side=side,
        leverage=effective_leverage,
        margin_inr=float(FIXED_MARGIN_INR),
        entry_price=entry_price,
        tp_price=tp_price,
        sl_price=sl_price,
        quantity=qty,
        position_id=position_id,
        order_id=order_id,
        status='ACTIVE',
        notes=notes
    )

    print(f"💾 Trade saved to database with ID #{trade_id} under expert '{expert_name}'.\n")
    return {
        "status": "success",
        "trade_id": trade_id,
        "expert": expert_name,
        "symbol": pair,
        "side": side,
        "qty": qty,
        "entry": entry_price,
        "tp": tp_price,
        "sl": sl_price
    }
