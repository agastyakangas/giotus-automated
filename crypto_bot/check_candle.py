import requests, datetime

ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
now_ist = datetime.datetime.now(ist)
target_ist = now_ist.replace(hour=20, minute=30, second=0, microsecond=0)
ts_ms = int(target_ist.timestamp() * 1000)

print(f"Looking for 8:30 PM IST candle -> ts={ts_ms}")
print()

url = f"https://api.coindcx.com/market_data/candles?pair=B-SOL_USDT&interval=15m&startTime={ts_ms}&limit=20"
r = requests.get(url)
candles = r.json()

print(f"Got {len(candles)} candles:")
for c in candles:
    t = datetime.datetime.fromtimestamp(c["time"] / 1000, datetime.timezone.utc)
    ist_t = t.astimezone(ist)
    marker = " <-- 8:45 PM TARGET" if c["time"] == ts_ms else ""
    print(f"  Time (IST): {ist_t.strftime('%H:%M')}  |  O={c['open']}  H={c['high']}  L={c['low']}  C={c['close']}{marker}")
