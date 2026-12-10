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
        self._instrument_cache: Dict[str, Any] = {}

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

        if not resp.ok:
            raise requests.HTTPError(f"HTTP {resp.status_code}: {resp.text}", response=resp)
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
    # Portfolio / Balances & Futures Metadata
    # -------------------------------------------------------------------------
    def get_portfolio(self) -> Dict[str, Any]:
        """Retrieve portfolio / user wallet balances."""
        return self._request("GET", "/trade/api/v2/user/portfolio")

    def get_futures_usdt_balance(self) -> float:
        """Retrieve available USDT balance in CoinSwitch PRO Futures wallet."""
        try:
            res = self._request("GET", "/trade/api/v2/futures/wallet_balance")
            balances = res.get("data", {}).get("base_asset_balances", [])
            for item in balances:
                if str(item.get("base_asset", "")).upper() == "USDT":
                    b = item.get("balances", {})
                    return float(b.get("total_available_balance", 0) or 0)
        except Exception as e:
            print(f"[CoinSwitch Warning] Could not fetch futures USDT balance: {e}")
        return 0.0

    def get_futures_positions(self, exchange: str = "EXCHANGE_2") -> List[Dict[str, Any]]:
        """Retrieve active open futures positions."""
        try:
            res = self._request("GET", "/trade/api/v2/futures/positions", params={"exchange": exchange})
            data = res.get("data", [])
            if not isinstance(data, list):
                return []
            active = []
            for p in data:
                size = abs(float(p.get("quantity") or p.get("size") or p.get("position_amount") or 0))
                if size > 0:
                    active.append(p)
            return active
        except Exception:
            return []

    def get_futures_position(self, symbol: str, margin_currency: str = "INR") -> Optional[Dict[str, Any]]:
        """Retrieve specific active position if it exists."""
        clean_sym = symbol.replace("B-", "").replace("I-", "").replace("/", "").lower()
        positions = self.get_futures_positions()
        for p in positions:
            p_sym = str(p.get("symbol", "")).lower()
            if p_sym == clean_sym:
                return p
        return None

    def get_instrument_info(self, symbol: str, exchange: str = "EXCHANGE_2") -> Dict[str, Any]:
        """Fetch and cache CoinSwitch Futures instrument rules (min qty, step size, precision)."""
        if not self._instrument_cache:
            try:
                res = self._request("GET", "/trade/api/v2/futures/instrument_info", params={"exchange": exchange})
                data = res.get("data", {})
                if isinstance(data, dict):
                    self._instrument_cache = data
            except Exception as e:
                print(f"[CoinSwitch Warning] Failed to load instrument_info: {e}")
        clean_sym = symbol.replace("B-", "").replace("I-", "").replace("/", "").upper()
        return self._instrument_cache.get(clean_sym, {})

    def set_futures_leverage(self, symbol: str, leverage: int, exchange: str = "EXCHANGE_2") -> None:
        """Configure symbol leverage on CoinSwitch PRO Futures before placing order."""
        clean_sym = symbol.replace("B-", "").replace("I-", "").replace("/", "").upper()
        info = self.get_instrument_info(clean_sym, exchange)
        if info:
            min_lev = int(float(info.get("min_leverage", 1)))
            max_lev = int(float(info.get("max_leverage", leverage)))
            leverage = max(min_lev, min(int(leverage), max_lev))
        self._request(
            "POST",
            "/trade/api/v2/futures/leverage",
            json_body={"symbol": clean_sym, "exchange": exchange, "leverage": int(leverage)},
        )

    def round_price_to_tick(self, symbol: str, price: float) -> float:
        """Round price/trigger_price to CoinSwitch symbol price_precision / quote_asset_precision."""
        info = self.get_instrument_info(symbol)
        p_prec = info.get("price_precision")
        q_prec = info.get("quote_asset_precision")
        if p_prec is not None and q_prec is not None:
            precision = min(int(p_prec), int(q_prec))
        else:
            precision = int(p_prec or q_prec or 4)
        return round(float(price), precision)

    def round_quantity_to_step(self, symbol: str, raw_qty: Decimal) -> tuple[float, float]:
        """Round quantity down to CoinSwitch step_size and return (qty, min_base_quantity)."""
        info = self.get_instrument_info(symbol)
        if info and info.get("base_quantity_step_size"):
            step = Decimal(str(info["base_quantity_step_size"]))
            min_qty = float(info.get("min_base_quantity") or step)
            rounded = float((raw_qty // step) * step)
            prec = int(info.get("quantity_precision", 4))
            return round(rounded, prec), min_qty

        sym_upper = symbol.upper()
        if "BTC" in sym_upper:
            decimals = 3
        elif "ETH" in sym_upper or "SOL" in sym_upper:
            decimals = 2
        elif "DOGE" in sym_upper or "SHIB" in sym_upper:
            decimals = 0
        else:
            decimals = 1
        factor = Decimal(10 ** decimals)
        rounded_qty = float((raw_qty * factor).quantize(Decimal('1'), rounding=ROUND_DOWN) / factor)
        min_qty = float(Decimal(10 ** -decimals))
        return rounded_qty, min_qty

    # -------------------------------------------------------------------------
    # Order Sizing & Placement
    # -------------------------------------------------------------------------
    def calculate_quantity(self, symbol: str, current_price: float, margin_inr: Decimal, leverage: int = 1) -> tuple[float, float]:
        """Calculate quantity based on INR margin and leverage against CoinSwitch lot rules.
        Returns (rounded_qty, min_base_quantity). If rounded_qty < min_base_quantity, returns (0.0, min_qty)
        unless min_base_quantity fits within 15% tolerance of requested margin.
        """
        notional_inr = margin_inr * Decimal(str(leverage))
        notional_usdt = notional_inr / config.INR_TO_USDT_RATE
        raw_qty = notional_usdt / Decimal(str(current_price))

        rounded_qty, min_qty = self.round_quantity_to_step(symbol, raw_qty)
        if rounded_qty < min_qty:
            # Allow bumping up to min_qty only if its margin stays within 15% of target margin
            min_notional_usdt = Decimal(str(min_qty)) * Decimal(str(current_price))
            if min_notional_usdt <= notional_usdt * Decimal("1.15"):
                return min_qty, min_qty
            return 0.0, min_qty
        return rounded_qty, min_qty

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
                             trigger_price: float = None, reduce_only: bool = False,
                             exchange: str = "EXCHANGE_2") -> Dict[str, Any]:
        """Place a Perpetual Futures order (Entry, TP, or SL) on CoinSwitch PRO."""
        clean_sym = symbol.replace("B-", "").replace("I-", "").replace("/", "").upper()
        client_oid = f"cs-{uuid.uuid4().hex[:12]}"

        if self.sandbox:
            tag = f"{order_type.upper()}{' [REDUCE_ONLY]' if reduce_only else ''}"
            trig = f" @ trigger={trigger_price}" if trigger_price else ""
            print(f"[PAPER COINSWITCH FUTURES] {side.upper()} {quantity} {clean_sym} ({tag}{trig}) @ {leverage}x")
            return {
                "order_id": f"paper-cs-fut-{uuid.uuid4().hex[:8]}",
                "client_order_id": client_oid,
                "status": "FILLED",
                "symbol": clean_sym,
                "side": side,
                "quantity": quantity,
                "leverage": leverage,
                "sandbox": True
            }

        # Configure symbol leverage before entry order
        if not reduce_only and order_type.upper() in ("MARKET", "LIMIT"):
            self.set_futures_leverage(clean_sym, leverage, exchange)

        endpoint = "/trade/api/v2/futures/order"
        payload = {
            "exchange": exchange,
            "symbol": clean_sym.lower(),
            "side": side.upper(),
            "order_type": order_type.upper(),
            "quantity": quantity,
            "reduce_only": reduce_only,
            "client_order_id": client_oid
        }
        if order_type.upper() == "LIMIT" and price is not None:
            payload["price"] = self.round_price_to_tick(symbol, price)
        if trigger_price is not None:
            payload["trigger_price"] = self.round_price_to_tick(symbol, trigger_price)

        res = self._request("POST", endpoint, json_body=payload)
        data = res.get("data", {}) if isinstance(res, dict) else {}
        if isinstance(data, dict) and data.get("order_id") and "order_id" not in res:
            res["order_id"] = data["order_id"]
        return res

    def place_futures_exit_orders(
        self,
        symbol: str,
        entry_side: str,
        quantity: float,
        tp1_price: Optional[float],
        tp2_price: Optional[float],
        sl_price: Optional[float],
        exchange: str = "EXCHANGE_2",
    ) -> Dict[str, Any]:
        """Place live reduce_only Stop-Loss and Take-Profit orders on CoinSwitch PRO."""
        exit_side = "SELL" if entry_side.lower() == "buy" else "BUY"
        results: Dict[str, Any] = {"sl_order_id": None, "tp1_order_id": None, "tp2_order_id": None, "errors": []}

        # 1. Always place full Stop-Loss first to protect the open position
        if sl_price:
            try:
                sl_res = self.create_futures_order(
                    symbol=symbol,
                    side=exit_side,
                    quantity=quantity,
                    order_type="STOP_MARKET",
                    trigger_price=sl_price,
                    reduce_only=True,
                    exchange=exchange,
                )
                results["sl_order_id"] = sl_res.get("order_id") or sl_res.get("id")
            except Exception as e:
                results["errors"].append(f"SL order error: {e}")

        # 2. Place 50/50 TP1 + TP2 if splittable above min_base_quantity; else 100% TP1
        info = self.get_instrument_info(symbol, exchange)
        step = Decimal(str(info.get("base_quantity_step_size") or "0.001"))
        min_qty = float(info.get("min_base_quantity") or step)
        prec = int(info.get("quantity_precision", 4))

        half_qty, _ = self.round_quantity_to_step(symbol, Decimal(str(quantity)) / Decimal("2"))
        rem_qty = round(quantity - half_qty, prec)

        if tp1_price and tp2_price and half_qty >= min_qty and rem_qty >= min_qty:
            for key, qty_part, trig in [("tp1_order_id", half_qty, tp1_price), ("tp2_order_id", rem_qty, tp2_price)]:
                try:
                    tp_res = self.create_futures_order(
                        symbol=symbol,
                        side=exit_side,
                        quantity=qty_part,
                        order_type="TAKE_PROFIT_MARKET",
                        trigger_price=trig,
                        reduce_only=True,
                        exchange=exchange,
                    )
                    results[key] = tp_res.get("order_id") or tp_res.get("id")
                except Exception as e:
                    results["errors"].append(f"{key} error: {e}")
        elif tp1_price or tp2_price:
            target_p = tp1_price or tp2_price
            try:
                tp_res = self.create_futures_order(
                    symbol=symbol,
                    side=exit_side,
                    quantity=quantity,
                    order_type="TAKE_PROFIT_MARKET",
                    trigger_price=target_p,
                    reduce_only=True,
                    exchange=exchange,
                )
                results["tp1_order_id"] = tp_res.get("order_id") or tp_res.get("id")
            except Exception as e:
                results["errors"].append(f"TP order error: {e}")

        return results
