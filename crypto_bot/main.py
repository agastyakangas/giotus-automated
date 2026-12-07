# crypto_bot/main.py
"""Automated SOL trading bot using CoinDCX API (Spot & Futures).
Features:
- Fetch daily 15‑min candle at configured IST time.
- Detect first price crossing of the candle's high or low.
- Open LONG when price crosses the high first, SHORT when price crosses the low first.
- TP/SL set to the candle length (high‑low) from entry.
- Supports CoinDCX Futures (e.g. B-SOL_USDT with INR margin and 10x leverage) and Spot.
"""

import os
import time
import datetime
from decimal import Decimal

from coindcx_adapter import CoinDCXAdapter
from dotenv import load_dotenv

# Load environment variables
load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"), override=True)

# ---------------------------------------------------------------------------
# Configuration (read from .env)
# ---------------------------------------------------------------------------
EXCHANGE_NAME = os.getenv("EXCHANGE", "coindcx")
API_KEY = os.getenv("API_KEY")
API_SECRET = os.getenv("API_SECRET")
LIVE = os.getenv("LIVE", "false").lower() == "true"
MARKET_TYPE = os.getenv("MARKET_TYPE", "futures").lower()
MARGIN_CURRENCY = os.getenv("MARGIN_CURRENCY", "INR")

LEVERAGE = int(os.getenv("LEVERAGE", "10"))
POSITION_INR = Decimal(os.getenv("POSITION_INR", "1000"))
INR_TO_USDT = Decimal(os.getenv("INR_TO_USDT", "0.012"))
POSITION_USDT = (POSITION_INR * INR_TO_USDT) * LEVERAGE

SYMBOL = os.getenv("SYMBOL", "B-SOL_USDT" if MARKET_TYPE == "futures" else "SOL/INR")
TIMEFRAME = os.getenv("TIMEFRAME", "15m")
CANDLE_HOUR = int(os.getenv("CANDLE_HOUR", "20"))
CANDLE_MINUTE = int(os.getenv("CANDLE_MINUTE", "45"))

# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def get_target_timestamp() -> int:
    """Return the UTC epoch‑ms for the start of the configured IST 15‑min candle."""
    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    now_ist = datetime.datetime.now(ist)
    target_ist = now_ist.replace(hour=CANDLE_HOUR, minute=CANDLE_MINUTE, second=0, microsecond=0)
    return int(target_ist.timestamp() * 1000)


def init_exchange():
    """Create a CoinDCXAdapter instance."""
    if LIVE and (not API_KEY or not API_SECRET):
        raise ValueError("API_KEY and API_SECRET must be set for live trading.")
    return CoinDCXAdapter(API_KEY, API_SECRET, sandbox=not LIVE)


def fetch_candle(exchange, timestamp: int) -> dict:
    """Fetch the specific 15-min candle starting at `timestamp` (ms)."""
    candles = exchange.fetch_ohlcv(SYMBOL, timeframe=TIMEFRAME, since=timestamp, limit=10)
    if not candles:
        raise RuntimeError("No candle returned for the specified timestamp.")

    # API may return newest-first; find the candle whose open time matches exactly
    matched = None
    for candle in candles:
        ts, o, h, l, c, v = candle
        if ts == timestamp:
            matched = candle
            break

    # Fallback: pick the candle closest to target timestamp
    if matched is None:
        matched = min(candles, key=lambda x: abs(x[0] - timestamp))
        ts, o, h, l, c, v = matched
        print(f"[Warning] Exact candle not found. Using closest candle at ts={ts} (diff={(ts-timestamp)//1000}s)")

    ts, o, h, l, c, v = matched
    return {
        "timestamp": ts,
        "open": Decimal(str(o)),
        "high": Decimal(str(h)),
        "low": Decimal(str(l)),
        "close": Decimal(str(c)),
    }


def place_order(exchange, side: str, entry_price: Decimal, candle_range: Decimal):
    """Open a position with TP/SL brackets.
    `side` should be "buy" for LONG or "sell" for SHORT.
    """
    if side == "buy":
        tp_price = float(entry_price + candle_range)
        sl_price = float(entry_price - candle_range)
    else:
        tp_price = float(entry_price - candle_range)
        sl_price = float(entry_price + candle_range)

    if MARKET_TYPE == "futures":
        # CoinDCX INR conversion rate for Futures USDT margin calculation
        conversion_rate = Decimal("102")
        notional_usdt = (POSITION_INR * LEVERAGE) / conversion_rate
        qty = round(float(notional_usdt / entry_price), 2)
        if qty < 0.01:
            qty = 0.01
            
        print(f"Placing Futures order: {side.upper()} {qty} {SYMBOL} at ~{entry_price} USDT with {LEVERAGE}x leverage (Margin: INR {POSITION_INR} {MARGIN_CURRENCY})")
        try:
            order = exchange.create_futures_order(
                SYMBOL, side, qty, leverage=LEVERAGE, order_type="market_order", margin_currency=MARGIN_CURRENCY
            )
            print(f"Futures {side.title()} order placed: {order}")
        except Exception as e:
            print(f"[Error] Failed to place futures order: {e}")
            return

        # Poll for the newly active position with retries before attaching TP/SL
        pos = None
        for attempt in range(5):
            time.sleep(2)
            try:
                candidate = exchange.get_futures_position(SYMBOL, MARGIN_CURRENCY)
                if candidate and candidate.get("id") and candidate.get("active_pos", 0) != 0:
                    pos = candidate
                    break
            except Exception as e:
                print(f"[Warning] Error polling position on attempt {attempt+1}: {e}")

        if pos and pos.get("id"):
            try:
                tpsl_resp = exchange.create_futures_tpsl(pos["id"], tp_price=tp_price, sl_price=sl_price)
                print(f"Futures TP/SL attached to position {pos['id']}: TP={tp_price}, SL={sl_price} -> {tpsl_resp}")
            except Exception as e:
                print(f"[Warning] Failed to set futures TP/SL on position {pos['id']}: {e}")
        else:
            print(f"[Notice] Position filled or flattened. Active position was not found to attach TP/SL.")

    else:
        # Spot order logic
        if "INR" in SYMBOL:
            qty = POSITION_INR / entry_price
        else:
            qty = POSITION_USDT / entry_price
        qty = float(qty.quantize(Decimal('0.001')))
        params = {"leverage": LEVERAGE}
        try:
            order = exchange.create_market_order(SYMBOL, side, qty, None, params)
            print(f"{side.title()} order placed: {order}")
        except Exception as e:
            print(f"[Error] Failed to place market order: {e}")
            return

        time.sleep(1)
        exit_side = "sell" if side == "buy" else "buy"
        try:
            exchange.create_order(SYMBOL, "STOP", exit_side, qty, sl_price, {"reduceOnly": True})
        except Exception as e:
            print(f"[Warning] Stop-loss order: {e}")
        try:
            exchange.create_order(SYMBOL, "LIMIT", exit_side, qty, tp_price, {"reduceOnly": True})
        except Exception as e:
            print(f"[Warning] Take-profit order: {e}")
        print(f"TP set to {tp_price}, SL set to {sl_price}")


def monitor_price(exchange, candle: dict):
    high = candle["high"]
    low = candle["low"]
    candle_range = high - low
    print(f"Reference candle – High: {high}, Low: {low}, Range: {candle_range}")
    crossed = None
    consecutive_errors = 0
    while not crossed:
        try:
            ticker = exchange.fetch_ticker(SYMBOL)
            price = Decimal(str(ticker["last"]))
            consecutive_errors = 0  # reset on successful fetch
        except Exception as e:
            consecutive_errors += 1
            print(f"[Warning] Network error fetching ticker ({consecutive_errors}/10): {e}")
            if consecutive_errors >= 10:
                raise RuntimeError(f"Too many consecutive network errors: {e}")
            time.sleep(5)
            continue

        if price >= high:
            crossed = "high"
            side = "buy"
        elif price <= low:
            crossed = "low"
            side = "sell"
        else:
            time.sleep(5)
            continue
        print(f"Price crossed {crossed} at {price}. Opening {side.upper()} position.")
        place_order(exchange, side, price, candle_range)
        break


def main():
    exchange = init_exchange()
    
    # -----------------------------------------------------------------------
    # Safety Guard: Check if an active position already exists for this pair
    # -----------------------------------------------------------------------
    if MARKET_TYPE == "futures":
        try:
            existing_pos = exchange.get_futures_position(SYMBOL, MARGIN_CURRENCY)
            if existing_pos and existing_pos.get("active_pos", 0) != 0:
                pos_amt = existing_pos.get("active_pos")
                side = "LONG" if pos_amt > 0 else "SHORT"
                print(f"[Safety Guard] An active {side} position of {abs(pos_amt)} {SYMBOL} already exists at entry ~{existing_pos.get('avg_price')} USDT.")
                print("[Safety Guard] Skipping new order to avoid conflicting or duplicate positions.")
                return
        except Exception as e:
            print(f"[Warning] Failed to check existing positions: {e}")

    ts = get_target_timestamp()
    print(f"Starting {MARKET_TYPE.upper()} bot for {SYMBOL}...")
    print(f"Fetching 15-min candle starting at {datetime.datetime.fromtimestamp(ts/1000, datetime.timezone.utc)} UTC")
    candle = fetch_candle(exchange, ts)
    monitor_price(exchange, candle)

if __name__ == "__main__":
    main()
