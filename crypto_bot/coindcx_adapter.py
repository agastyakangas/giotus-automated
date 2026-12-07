import os
import time
import json
import hmac
import hashlib
import requests
from decimal import Decimal

class CoinDCXAdapter:
    """Wrapper around CoinDCX REST API.
    Provides:
        - fetch_ohlcv(symbol, timeframe, since, limit)
        - fetch_ticker(symbol)
        - get_balances()
        - create_market_order(symbol, side, amount, price=None, params=None)
        - create_order(symbol, type_, side, amount, price, params=None)
    In paper mode (sandbox=True) order methods only log actions.
    """

    PUBLIC_URL = "https://public.coindcx.com"
    PRIVATE_URL = "https://api.coindcx.com"

    def __init__(self, api_key: str = None, api_secret: str = None, sandbox: bool = True):
        self.api_key = api_key
        self.api_secret = api_secret
        self.sandbox = sandbox
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json"
        })
        # Configure automatic HTTP connection retries
        from requests.adapters import HTTPAdapter
        from urllib3.util import Retry
        retries = Retry(total=3, backoff_factor=1, status_forcelist=[500, 502, 503, 504])
        adapter = HTTPAdapter(max_retries=retries)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self._pair_cache = {}

    def _get_pair_name(self, market: str) -> str:
        """Resolve CoinDCX pair name (e.g. I-SOL_INR or B-SOL_USDT) for a given market."""
        if market.startswith("B-") or market.startswith("I-"):
            return market
        if market in self._pair_cache:
            return self._pair_cache[market]
        try:
            r = self.session.get(f"{self.PRIVATE_URL}/exchange/v1/markets_details", timeout=10).json()
            for m in r:
                sym = m.get("symbol", "")
                if sym == market:
                    pair = m.get("pair")
                    self._pair_cache[market] = pair
                    return pair
        except Exception:
            pass
        # Fallback heuristic
        if market.endswith("INR"):
            return f"I-{market[:-3]}_INR"
        return f"B-{market[:-4]}_USDT"

    def _post(self, endpoint: str, body: dict) -> dict:
        """Authenticate and send a POST request according to official CoinDCX documentation."""
        if not self.api_key or not self.api_secret:
            raise ValueError("API_KEY and API_SECRET are required for private requests.")
        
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
        resp = self.session.post(url, data=json_body, headers=headers, timeout=10)
        resp.raise_for_status()
        return resp.json()

    # ---------------------------------------------------------------------
    # Market data (public endpoints)
    # ---------------------------------------------------------------------
    def fetch_ticker(self, symbol: str) -> dict:
        """Fetch the latest ticker price from CoinDCX."""
        if symbol.startswith("B-"):
            url = "https://public.coindcx.com/market_data/v3/current_prices/futures/rt"
            resp = self.session.get(url, timeout=10)
            resp.raise_for_status()
            prices = resp.json().get("prices", {})
            if symbol in prices:
                return {"last": float(prices[symbol].get("ls", 0))}

        market = symbol.replace("/", "").replace("B-", "").replace("I-", "")
        url = f"{self.PRIVATE_URL}/exchange/ticker"
        resp = self.session.get(url, timeout=10)
        resp.raise_for_status()
        for t in resp.json():
            if t.get("market") == market:
                return {"last": float(t.get("last_price", 0))}
        raise ValueError(f"Ticker for {symbol} not found on CoinDCX.")

    def fetch_ohlcv(self, symbol: str, timeframe: str = "15m", since: int = None, limit: int = 1) -> list:
        """Fetch OHLCV data directly from CoinDCX market_data/candles."""
        market = symbol.replace("/", "")
        pair = self._get_pair_name(market)
        url = f"{self.PRIVATE_URL}/market_data/candles"
        params = {
            "pair": pair,
            "interval": timeframe,
            "limit": limit
        }
        if since:
            params["startTime"] = since

        resp = self.session.get(url, params=params, timeout=10)
        resp.raise_for_status()
        candles = resp.json()
        
        # Sort ascending by time if needed
        candles.sort(key=lambda c: c.get("time", 0))
        result = []
        for c in candles:
            result.append([
                int(c["time"]),
                float(c["open"]),
                float(c["high"]),
                float(c["low"]),
                float(c["close"]),
                float(c.get("volume", 0))
            ])
        return result

    # ---------------------------------------------------------------------
    # Private endpoints
    # ---------------------------------------------------------------------
    def get_balances(self):
        """Retrieve account balances."""
        endpoint = "/exchange/v1/users/balances"
        return self._post(endpoint, {})

    def create_market_order(self, symbol: str, side: str, amount: float, price=None, params=None):
        if self.sandbox:
            print(f"[Paper] Market order – {side.upper()} {amount:.4f} {symbol}")
            return {"id": f"paper-{int(time.time())}", "info": {"sandbox": True}}

        endpoint = "/exchange/v1/orders/create"
        market = symbol.replace("/", "")
        body = {
            "side": side.lower(),
            "order_type": "market_order",
            "market": market,
            "total_quantity": amount,
        }
        return self._post(endpoint, body)

    def create_order(self, symbol: str, type_: str, side: str, amount: float, price: float, params=None):
        if self.sandbox:
            print(f"[Paper] {type_.upper()} order – {side.upper()} {amount:.4f} {symbol} @ {price}")
            return {"id": f"paper-{int(time.time())}", "info": {"sandbox": True}}

        endpoint = "/exchange/v1/orders/create"
        market = symbol.replace("/", "")
        order_type = "limit_order" if type_.lower() == "limit" else "market_order"
        body = {
            "side": side.lower(),
            "order_type": order_type,
            "market": market,
            "total_quantity": amount,
        }
        if order_type == "limit_order":
            body["price_per_unit"] = price
            
        return self._post(endpoint, body)

    # ---------------------------------------------------------------------
    # Futures (Derivatives) endpoints
    # ---------------------------------------------------------------------
    def get_futures_wallets(self):
        """Fetch all futures wallets (INR & USDT)."""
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

    def get_futures_position(self, pair: str = "B-SOL_USDT", margin_currency: str = "INR"):
        """Fetch current futures position for a pair."""
        endpoint = "/exchange/v1/derivatives/futures/positions"
        body = {
            "page": "1",
            "size": "10",
            "margin_currency_short_name": [margin_currency]
        }
        positions = self._post(endpoint, body)
        for p in positions:
            if p.get("pair") == pair:
                return p
        return None

    def create_futures_order(self, pair: str, side: str, quantity: float, leverage: int = 10,
                             order_type: str = "market_order", margin_currency: str = "INR"):
        """Place a market or limit order on CoinDCX Futures."""
        if self.sandbox:
            print(f"[Paper Futures] {side.upper()} {quantity} {pair} with {leverage}x leverage (margin: {margin_currency})")
            return [{"id": f"paper-fut-{int(time.time())}", "status": "initial"}]

        endpoint = "/exchange/v1/derivatives/futures/orders/create"
        body = {
            "order": {
                "side": side.lower(),
                "pair": pair,
                "order_type": order_type,
                "price": None,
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
        return self._post(endpoint, body)

    def create_futures_tpsl(self, position_id: str, tp_price: float = None, sl_price: float = None):
        """Set bracket Take-Profit and Stop-Loss on an active futures position."""
        if self.sandbox:
            print(f"[Paper Futures] TP/SL set on position {position_id}: TP={tp_price}, SL={sl_price}")
            return {"status": "success"}

        endpoint = "/exchange/v1/derivatives/futures/positions/create_tpsl"
        body = {"id": position_id}
        if tp_price is not None:
            body["take_profit"] = {
                "stop_price": str(round(tp_price, 2)),
                "order_type": "take_profit_market"
            }
        if sl_price is not None:
            body["stop_loss"] = {
                "stop_price": str(round(sl_price, 2)),
                "order_type": "stop_market"
            }
        return self._post(endpoint, body)

