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
    return r.json()

print("=== ACTIVE FUTURES POSITIONS ===")
pos_resp = post("/exchange/v1/derivatives/futures/positions", {"page": "1", "size": "10", "margin_currency_short_name": ["INR"]})
if isinstance(pos_resp, list) and pos_resp:
    for p in pos_resp:
        if p.get("active_pos") != 0:
            side = "SHORT" if p.get("active_pos", 0) < 0 else "LONG"
            print(f"  Pair: {p.get('pair')} | Position: {side} {abs(p.get('active_pos', 0))} | Entry: {p.get('avg_price')} USDT")
            print(f"  Take-Profit: {p.get('take_profit_trigger')} | Stop-Loss: {p.get('stop_loss_trigger')} | Liq: {p.get('liquidation_price')}")
            print(f"  Leverage: {p.get('leverage')}x | Margin: {p.get('margin_currency_short_name')}")
elif isinstance(pos_resp, dict) and ("message" in pos_resp or "code" in pos_resp or "error" in pos_resp):
    print(f"  [API Error] {pos_resp}")
else:
    print("  No active open positions.")
print()

for status in ["open", "untriggered", "partially_filled"]:
    print(f"=== Orders with status={status} ===")
    r = post("/exchange/v1/derivatives/futures/orders", {"status": status, "pair": "B-SOL_USDT", "limit": 10})
    orders = r if isinstance(r, list) else r.get("data", r)
    if isinstance(orders, list) and orders:
        for o in orders:
            print(f"  id={o.get('id')} | {o.get('side','?').upper()} {o.get('total_quantity','?')} @ stop={o.get('stop_price','?')} | type={o.get('order_type','?')} | status={o.get('status','?')}")
    elif isinstance(r, dict) and ("message" in r or "code" in r or "error" in r):
        print(f"  [API Error] {r}")
    else:
        print(f"  None / []")
    print()
