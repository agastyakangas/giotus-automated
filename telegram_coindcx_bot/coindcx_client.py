# telegram_coindcx_bot/coindcx_client.py
"""CoinDCX API Client supporting Spot & Futures trading.
Handles HMAC-SHA256 authentication, order execution, position sizing, and TP/SL brackets.
Supports Live and Sandbox/Paper trading modes.
"""

import json
import time
import hmac
import hashlib
import requests
from decimal import Decimal, ROUND_DOWN
from typing import Dict, Any, Optional, List
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

import config


class CoinDCXClient:
    """Production-grade client for CoinDCX API (REST)."""

    PUBLIC_URL = "https://public.coindcx.com"
    PRIVATE_URL = "https://api.coindcx.com"

    def __init__(self, api_key: str = None, api_secret: str = None, sandbox: bool = True):
        self.api_key = api_key or config.API_KEY
        self.api_secret = api_secret or config.API_SECRET
        self.sandbox = sandbox
        self._pair_cache = {}

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "TelegramCoinDCXBot/1.0",
            "Accept": "application/json"
        })

        # Retry strategy for network blips
        retries = Retry(total=3, backoff_factor=1, status_forcelist=[500, 502, 503, 504])
        adapter = HTTPAdapter(max_retries=retries)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def _post(self, endpoint: str, body: dict) -> Any:
        """Sign and dispatch authenticated POST request."""
        if not self.api_key or not self.api_secret:
            raise ValueError("CoinDCX API_KEY and API_SECRET are required.")

        timestamp = int(round(time.time() * 1000))
        body["timestamp"] = timestamp
        json_body = json.dumps(body, separators=(',', ':'))
        secret_bytes = bytes(self.api_secret, encoding='utf-8')
        signature = hmac.new(secret_bytes, json_body.encode(), hashlib.sha256).hexdigest()

        headers = {
            'Content-Type': 'application/json',
            'X-AUTH-APIKEY': self.api_key,
            'X-AUTH-SIGNATURE': signature
        }
        url = self.PRIVATE_URL + endpoint
        resp = self.session.post(url, data=json_body, headers=headers, timeout=12)
        resp.raise_for_status()
        return resp.json()

    def fetch_ticker(self, symbol: str) -> Dict[str, float]:
        """Fetch latest market price for a given pair (e.g. B-SOL_USDT or SOL/INR)."""
        clean_sym = symbol.strip().upper()

        # 1. CoinDCX Futures real-time ticker
        if clean_sym.startswith("B-"):
            url = f"{self.PUBLIC_URL}/market_data/v3/current_prices/futures/rt"
            resp = self.session.get(url, timeout=10)
            if resp.status_code == 200:
                prices = resp.json().get("prices", {})
                if clean_sym in prices:
                    return {"last": float(prices[clean_sym].get("ls", 0))}

        # 2. General CoinDCX Spot ticker
        market = clean_sym.replace("/", "").replace("B-", "").replace("I-", "")
        url = f"{self.PRIVATE_URL}/exchange/ticker"
        resp = self.session.get(url, timeout=10)
        resp.raise_for_status()
        for t in resp.json():
            if t.get("market") == market:
                return {"last": float(t.get("last_price", 0))}

        raise ValueError(f"Ticker for symbol '{symbol}' not found on CoinDCX.")

    def get_balances(self) -> List[Dict[str, Any]]:
        """Retrieve main account balances."""
        return self._post("/exchange/v1/users/balances", {})

    def get_futures_wallets(self) -> List[Dict[str, Any]]:
        """Retrieve futures wallet balances (INR and USDT)."""
        timestamp = int(round(time.time() * 1000))
        body = {"timestamp": timestamp}
        json_body = json.dumps(body, separators=(',', ':'))
        secret_bytes = bytes(self.api_secret, encoding='utf-8')
        sig = hmac.new(secret_bytes, json_body.encode(), hashlib.sha256).hexdigest()
        headers = {
            'Content-Type': 'application/json',
            'X-AUTH-APIKEY': self.api_key,
            'X-AUTH-SIGNATURE': sig
        }
        url = f"{self.PRIVATE_URL}/exchange/v1/derivatives/futures/wallets"
        resp = self.session.get(url, data=json_body, headers=headers, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def get_futures_position(self, pair: str, margin_currency: str = "INR") -> Optional[Dict[str, Any]]:
        """Check active futures position for the specified pair."""
        endpoint = "/exchange/v1/derivatives/futures/positions"
        body = {
            "page": "1",
            "size": "20",
            "margin_currency_short_name": [margin_currency]
        }
        try:
            positions = self._post(endpoint, body)
            for p in positions:
                if p.get("pair") == pair and float(p.get("active_pos", 0)) != 0:
                    return p
        except Exception as e:
            print(f"[CoinDCX Error] Fetching positions failed: {e}")
        return None

    def calculate_quantity(self, pair: str, current_price: float, margin_inr: Decimal, leverage: int) -> float:
        """Calculate order quantity for a futures trade based on fixed INR margin and leverage.
        Total Notional Value (INR) = margin_inr * leverage
        Total Notional Value (USDT) = (margin_inr * leverage) / INR_TO_USDT_RATE
        Quantity = Notional Value (USDT) / current_price
        """
        notional_inr = margin_inr * Decimal(str(leverage))
        notional_usdt = notional_inr / config.INR_TO_USDT_RATE
        raw_qty = notional_usdt / Decimal(str(current_price))

        # Precision handling: coin dependent
        if "BTC" in pair:
            decimals = 3
        elif "ETH" in pair or "SOL" in pair:
            decimals = 2
        elif "DOGE" in pair or "SHIB" in pair:
            decimals = 0
        else:
            decimals = 1

        factor = Decimal(10 ** decimals)
        rounded_qty = float((raw_qty * factor).quantize(Decimal('1'), rounding=ROUND_DOWN) / factor)
        return max(rounded_qty, float(Decimal(10 ** -decimals)))

    def create_futures_order(self, pair: str, side: str, quantity: float, leverage: int,
                             order_type: str = "market_order", price: float = None,
                             margin_currency: str = "INR") -> Dict[str, Any]:
        """Execute a Futures order on CoinDCX."""
        if self.sandbox:
            print(f"[PAPER COINDCX] Placed Futures Order: {side.upper()} {quantity} {pair} @ {leverage}x leverage (Margin: {margin_currency})")
            return {
                "id": f"paper-fut-{int(time.time())}",
                "status": "filled",
                "pair": pair,
                "side": side,
                "quantity": quantity,
                "leverage": leverage,
                "sandbox": True
            }

        endpoint = "/exchange/v1/derivatives/futures/orders/create"
        body = {
            "order": {
                "side": side.lower(),
                "pair": pair,
                "order_type": order_type,
                "price": str(price) if price and order_type == "limit_order" else None,
                "stop_price": None,
                "total_quantity": quantity,
                "leverage": leverage,
                "notification": "no_notification",
                "hidden": False,
                "post_only": False,
                "margin_currency_short_name": margin_currency,
                "position_margin_type": "isolated"
            }
        }
        res = self._post(endpoint, body)
        return res[0] if isinstance(res, list) and len(res) > 0 else res

    def set_futures_tpsl(self, position_id: str, tp_price: float = None, sl_price: float = None) -> Dict[str, Any]:
        """Attach Take-Profit (TP) and Stop-Loss (SL) bracket to active futures position."""
        if self.sandbox:
            print(f"[PAPER COINDCX] Set TP/SL on Position {position_id}: TP={tp_price}, SL={sl_price}")
            return {"status": "success", "sandbox": True}

        endpoint = "/exchange/v1/derivatives/futures/positions/create_tpsl"
        body = {"id": position_id}
        if tp_price is not None:
            body["take_profit"] = {
                "stop_price": str(round(tp_price, 4)),
                "order_type": "take_profit_market"
            }
        if sl_price is not None:
            body["stop_loss"] = {
                "stop_price": str(round(sl_price, 4)),
                "order_type": "stop_market"
            }
        return self._post(endpoint, body)
