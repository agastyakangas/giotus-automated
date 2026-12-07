import os, requests, json, hmac, hashlib, time
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("API_KEY", "")
API_SECRET = os.getenv("API_SECRET", "")

def post(endpoint, body):
    body["timestamp"] = int(time.time() * 1000)
    payload = json.dumps(body, separators=(",", ":"))
    sig = hmac.new(API_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-AUTH-APIKEY": API_KEY,
        "X-AUTH-SIGNATURE": sig,
    }
    r = requests.post(f"https://api.coindcx.com{endpoint}", data=payload, headers=headers)
    print(f"HTTP {r.status_code}")
    return r.json()

# Correct 8:45 PM candle values from user's chart
candle_high = 119.70
candle_low  = 119.42
candle_range = round(candle_high - candle_low, 2)
entry = 119.21

# SHORT trade: TP below entry, SL above entry
tp = round(entry - candle_range, 2)
sl = round(entry + candle_range, 2)

print(f"8:45 PM Candle -> H={candle_high}, L={candle_low}, Range={candle_range}")
print(f"SHORT entry={entry} | New TP={tp} | New SL={sl}")
print()

position_id = "b27737fe-a6cf-11f0-9db0-3750a800f026"

body = {
    "position_id": position_id,
    "orders": [
        {
            "order_type": "take_profit_market",
            "stop_price": tp,
            "side": "buy"
        },
        {
            "order_type": "stop_market",
            "stop_price": sl,
            "side": "buy"
        }
    ]
}

print(f"Setting TP={tp} and SL={sl} on position {position_id}...")
r = post("/exchange/v1/derivatives/futures/positions/create_tpsl", body)
print(r)
