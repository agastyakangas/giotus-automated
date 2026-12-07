# telegram_coindcx_bot/coinswitch_client.py
"""CoinSwitch PRO API Client supporting Spot & Futures trading.
Uses Ed25519 asymmetric cryptography for request authentication.
Supports Live and Sandbox/Paper trading modes.
"""

import time
import json
import uuid
import urllib.parse
import requests
from decimal import Decimal, ROUND_DOWN
from typing import Dict, Any, Optional, List
from cryptography.hazmat.primitives.asymmetric import ed25519
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

import config


class CoinSwitchClient:
    """Production-grade client for CoinSwitch PRO API."""

    BASE_URL = "https://coinswitch.co"

    def __init__(self, api_key: str = None, secret_key: str = None, sandbox: bool = True):
        self.api_key = api_key or config.COINSWITCH_API_KEY
        self.secret_key = secret_key or config.COINSWITCH_SECRET_KEY
        self.sandbox = sandbox

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "TelegramCoinSwitchBot/1.0",
            "Accept": "application/json"
        })

        # Retry strategy for network resiliency
        retries = Retry(total=3, backoff_factor=1, status_forcelist=[500, 502, 503, 504])
        adapter = HTTPAdapter(max_retries=retries)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def _get_auth_headers(self, method: str, endpoint: str, params: dict = None) -> tuple:
        """Construct Ed25519 signature headers according to official CoinSwitch specifications:
        signature = Ed25519(METHOD + unquoted_path_with_query + epoch_ms)
        """
        if not self.api_key or not self.secret_key:
            raise ValueError("COINSWITCH_API_KEY and COINSWITCH_SECRET_KEY are required.")

        method = method.upper()
        path = endpoint
        if params:
            sep = "&" if "?" in path else "?"
            path = path + sep + urllib.parse.urlencode(params)

        decoded_path = urllib.parse.unquote_plus(path)
        epoch = str(int(time.time() * 1000))

        # Payload to sign
        signed_message = (method + decoded_path + epoch).encode("utf-8")

        # Ed25519 signature
        clean_secret = self.secret_key.strip().replace("0x", "")
        private_key = ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(clean_secret))
        signature = private_key.sign(signed_message).hex()

        headers = {
            "Content-Type": "application/json",
            "X-AUTH-APIKEY": self.api_key.strip().replace("0x", ""),
            "X-AUTH-SIGNATURE": signature,
            "X-AUTH-EPOCH": epoch
        }
        return headers, path

    def _request(self, method: str, endpoint: str, params: dict = None, json_body: dict = None) -> Any:
        """Send authenticated request to CoinSwitch."""
        headers, path = self._get_auth_headers(method, endpoint, params)
        url = self.BASE_URL + path

        if method.upper() == "GET":
            resp = self.session.get(url, headers=headers, timeout=12)
        elif method.upper() == "POST":
            resp = self.session.post(url, headers=headers, json=json_body, timeout=12)
        elif method.upper() == "DELETE":
            resp = self.session.delete(url, headers=headers, json=json_body, timeout=12)
        else:
            raise ValueError(f"Unsupported HTTP method: {method}")

        resp.raise_for_status()
        return resp.json()

    # -------------------------------------------------------------------------
    # Public Market Data
    # -------------------------------------------------------------------------
    def fetch_ticker(self, symbol: str) -> Dict[str, float]:
        """Fetch latest market price for a given pair (e.g. 'SOL/USDT', 'BTC/USDT', or 'SOL/INR')."""
        clean_sym = symbol.strip().upper().replace("B-", "").replace("I-", "").replace("_", "/")
        if "/" not in clean_sym and (clean_sym.endswith("USDT") or clean_sym.endswith("INR")):
            quote = "USDT" if clean_sym.endswith("USDT") else "INR"
            base = clean_sym[:-len(quote)]
            clean_sym = f"{base}/{quote}"

        coin = clean_sym.split("/")[0]
        fut_sym = f"{coin}USDT"

        # 1. Primary: CoinSwitch PRO authenticated Futures ticker
        try:
            res = self._request(
                "GET",
                "/trade/api/v2/futures/ticker",
                params={"symbol": fut_sym, "exchange": "EXCHANGE_2"},
            )
            data = res.get("data", {})
            if isinstance(data, dict):
                ex_data = data.get("EXCHANGE_2") or next(
                    (v for v in data.values() if isinstance(v, dict) and v.get("last_price")),
                    None,
                )
                if ex_data and ex_data.get("last_price"):
                    return {"last": float(ex_data["last_price"])}
        except Exception:
            pass

        # 2. Fallback: US-friendly public exchanges (Gate.io Futures/Spot, Bybit, Binance)
        fallback_sources = [
            (
                f"https://api.gateio.ws/api/v4/futures/usdt/tickers?contract={coin}_USDT",
                lambda d: float(d[0]["last"]) if isinstance(d, list) and d else 0,
            ),
            (
                f"https://api.gateio.ws/api/v4/spot/tickers?currency_pair={coin}_USDT",
                lambda d: float(d[0]["last"]) if isinstance(d, list) and d else 0,
            ),
            (
                f"https://api.bybit.com/v5/market/tickers?category=linear&symbol={fut_sym}",
                lambda d: float(d["result"]["list"][0]["lastPrice"])
                if d.get("result", {}).get("list")
                else 0,
            ),
            (
                f"https://fapi.binance.com/fapi/v1/ticker/price?symbol={fut_sym}",
                lambda d: float(d.get("price", 0)),
            ),
            (
                f"https://api.binance.com/api/v3/ticker/price?symbol={fut_sym}",
                lambda d: float(d.get("price", 0)),
            ),
        ]
        for url, extractor in fallback_sources:
            try:
                resp = self.session.get(url, timeout=6)
                if resp.status_code == 200:
                    price = extractor(resp.json())
                    if price > 0:
                        return {"last": price}
            except Exception:
                continue

        raise ValueError(f"Could not fetch ticker price for {symbol} on CoinSwitch.")

    # -------------------------------------------------------------------------
    # Portfolio / Balances
    # -------------------------------------------------------------------------
    def get_portfolio(self) -> Dict[str, Any]:
        """Retrieve portfolio / user wallet balances."""
        return self._request("GET", "/trade/api/v2/user/portfolio")

    def get_futures_positions(self) -> List[Dict[str, Any]]:
        """Retrieve open futures positions."""
        try:
            res = self._request("GET", "/trade/api/v2/futures/positions")
            return res.get("data", [])
        except Exception:
            return []

    def get_futures_position(self, symbol: str, margin_currency: str = "INR") -> Optional[Dict[str, Any]]:
        """Retrieve specific active position if it exists."""
        clean_sym = symbol.replace("B-", "").replace("I-", "").replace("/", "").lower()
        positions = self.get_futures_positions()
        for p in positions:
            p_sym = str(p.get("symbol", "")).lower()
            if p_sym == clean_sym and float(p.get("quantity") or p.get("size") or 0) != 0:
                return p
        return None

    # -------------------------------------------------------------------------
    # Order Sizing & Placement
    # -------------------------------------------------------------------------
    def calculate_quantity(self, symbol: str, current_price: float, margin_inr: Decimal, leverage: int = 1) -> float:
        """Calculate quantity based on fixed INR margin and leverage.
        Notional Value (USDT) = (margin_inr * leverage) / INR_TO_USDT_RATE
        Quantity = Notional Value (USDT) / current_price
        """
        notional_inr = margin_inr * Decimal(str(leverage))
        notional_usdt = notional_inr / config.INR_TO_USDT_RATE
        raw_qty = notional_usdt / Decimal(str(current_price))

        sym_upper = symbol.upper()
        if "BTC" in sym_upper:
            decimals = 4
        elif "ETH" in sym_upper or "SOL" in sym_upper:
            decimals = 2
        elif "DOGE" in sym_upper or "SHIB" in sym_upper:
            decimals = 0
        else:
            decimals = 1

        factor = Decimal(10 ** decimals)
        rounded_qty = float((raw_qty * factor).quantize(Decimal('1'), rounding=ROUND_DOWN) / factor)
        return max(rounded_qty, float(Decimal(10 ** -decimals)))

    def create_spot_order(self, symbol: str, side: str, quantity: float,
                          order_type: str = "market", price: float = None,
                          exchange: str = "c2c1") -> Dict[str, Any]:
        """Place a Spot order on CoinSwitch PRO."""
        clean_sym = symbol.replace("B-", "").replace("I-", "")
        if "/" not in clean_sym and clean_sym.endswith("USDT"):
            clean_sym = f"{clean_sym[:-4]}/USDT"

        if self.sandbox:
            print(f"[PAPER COINSWITCH SPOT] {side.upper()} {quantity} {clean_sym} ({order_type.upper()})")
            return {
                "order_id": f"paper-cs-spot-{int(time.time())}",
                "status": "FILLED",
                "symbol": clean_sym,
                "side": side,
                "quantity": quantity,
                "sandbox": True
            }

        endpoint = "/trade/api/v2/order"
        payload = {
            "exchange": exchange,
            "symbol": clean_sym,
            "side": side.lower(),
            "type": order_type.lower(),
            "quantity": quantity,
        }
        if order_type.lower() == "limit" and price:
            payload["price"] = price

        return self._request("POST", endpoint, json_body=payload)

    def create_futures_order(self, symbol: str, side: str, quantity: float, leverage: int = 10,
                             order_type: str = "MARKET", price: float = None,
                             exchange: str = "EXCHANGE_2") -> Dict[str, Any]:
        """Place a Perpetual Futures order on CoinSwitch PRO."""
        clean_sym = symbol.replace("B-", "").replace("I-", "").replace("/", "").lower()
        client_oid = f"cs-{uuid.uuid4().hex[:12]}"

        if self.sandbox:
            print(f"[PAPER COINSWITCH FUTURES] {side.upper()} {quantity} {clean_sym.upper()} @ {leverage}x leverage")
            return {
                "order_id": f"paper-cs-fut-{int(time.time())}",
                "client_order_id": client_oid,
                "status": "FILLED",
                "symbol": clean_sym,
                "side": side,
                "quantity": quantity,
                "leverage": leverage,
                "sandbox": True
            }

        endpoint = "/trade/api/v2/futures/order"
        payload = {
            "exchange": exchange,
            "symbol": clean_sym,
            "side": side.upper(),
            "order_type": order_type.upper(),
            "quantity": quantity,
            "reduce_only": False,
            "client_order_id": client_oid
        }
        if order_type.upper() == "LIMIT" and price:
            payload["price"] = price

        return self._request("POST", endpoint, json_body=payload)
