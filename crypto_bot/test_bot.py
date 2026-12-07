"""
Bot test script — checks:
1. API authentication (futures wallet balance)
2. Live ticker price for B-SOL_USDT
3. 8:45 PM IST candle fetch (correct candle matching)
4. Existing position check (safety guard)
No orders are placed.
"""
import os, datetime
from decimal import Decimal
from dotenv import load_dotenv
from coindcx_adapter import CoinDCXAdapter

load_dotenv()

API_KEY         = os.getenv("API_KEY")
API_SECRET      = os.getenv("API_SECRET")
SYMBOL          = os.getenv("SYMBOL", "B-SOL_USDT")
TIMEFRAME       = os.getenv("TIMEFRAME", "15m")
CANDLE_HOUR     = int(os.getenv("CANDLE_HOUR", "20"))
CANDLE_MINUTE   = int(os.getenv("CANDLE_MINUTE", "45"))
MARGIN_CURRENCY = os.getenv("MARGIN_CURRENCY", "INR")
POSITION_INR    = Decimal(os.getenv("POSITION_INR", "80"))
LEVERAGE        = int(os.getenv("LEVERAGE", "10"))

ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
now_ist = datetime.datetime.now(ist)

print("=" * 55)
print(f"  BOT TEST  {now_ist.strftime('%Y-%m-%d %H:%M:%S')} IST")
print("=" * 55)

exchange = CoinDCXAdapter(API_KEY, API_SECRET, sandbox=False)

# 1. Futures wallet balance
print("\n[1] Futures Wallet Balance...")
try:
    wallets = exchange.get_futures_wallets()
    inr_wallet = next((w for w in wallets if w.get("short_name") == "INR"), None)
    if inr_wallet:
        print(f"    INR Balance : {inr_wallet.get('balance')} INR")
        print(f"    Available   : {inr_wallet.get('available_balance')} INR")
    else:
        print(f"    Wallets: {wallets}")
except Exception as e:
    print(f"    [ERROR] {e}")

# 2. Live ticker
print(f"\n[2] Live Ticker for {SYMBOL}...")
try:
    ticker = exchange.fetch_ticker(SYMBOL)
    price = Decimal(str(ticker["last"]))
    print(f"    Current price : {price} USDT")
except Exception as e:
    print(f"    [ERROR] {e}")

# 3. Candle fetch
target_ist = now_ist.replace(hour=CANDLE_HOUR, minute=CANDLE_MINUTE, second=0, microsecond=0)
ts_ms = int(target_ist.timestamp() * 1000)
print(f"\n[3] Fetching {CANDLE_HOUR}:{CANDLE_MINUTE:02d} PM IST candle...")
try:
    candles = exchange.fetch_ohlcv(SYMBOL, timeframe=TIMEFRAME, since=ts_ms, limit=10)
    matched = None
    for c in candles:
        if c[0] == ts_ms:
            matched = c
            break
    if matched is None:
        matched = min(candles, key=lambda x: abs(x[0] - ts_ms))
        diff = abs(matched[0] - ts_ms) // 1000
        print(f"    [Warning] Exact candle not found, using closest (diff={diff}s)")

    ts, o, h, l, c, v = matched
    candle_time = datetime.datetime.fromtimestamp(ts/1000, ist).strftime("%H:%M IST")
    candle_range = round(h - l, 4)
    print(f"    Candle time  : {candle_time}")
    print(f"    O={o}  H={h}  L={l}  C={c}")
    print(f"    Range (H-L)  : {candle_range} USDT")

    conversion_rate = Decimal("102")
    notional_usdt = (POSITION_INR * LEVERAGE) / conversion_rate
    qty = round(float(notional_usdt / Decimal(str(h))), 2)
    print(f"\n    If BUY  triggered at {h}: qty={qty}, TP={round(h+candle_range,4)}, SL={round(h-candle_range,4)}")
    print(f"    If SELL triggered at {l}: qty={qty}, TP={round(l-candle_range,4)}, SL={round(l+candle_range,4)}")
except Exception as e:
    print(f"    [ERROR] {e}")

# 4. Active position check
print(f"\n[4] Checking existing {SYMBOL} position...")
try:
    pos = exchange.get_futures_position(SYMBOL, MARGIN_CURRENCY)
    if pos and pos.get("active_pos", 0) != 0:
        side = "LONG" if pos["active_pos"] > 0 else "SHORT"
        print(f"    [!] Active {side}: {abs(pos['active_pos'])} SOL @ {pos.get('avg_price')} USDT")
        print(f"        Position ID: {pos.get('id')}")
    else:
        print(f"    No active position. Bot is free to trade.")
except Exception as e:
    print(f"    [ERROR] {e}")

print("\n" + "=" * 55)
print("  TEST COMPLETE — No orders were placed.")
print("=" * 55)
