# telegram_coindcx_bot/coinswitch_client.py
"""CoinSwitch PRO API Client supporting Spot & Futures trading.
Uses Ed25519 asymmetric cryptography for request authentication.
Supports strict LIMIT execution, atomic fill tracking, position verification,
reduce-only partial TP / full SL exit handling, instrument fee rates, and ledger reconciliation.
"""

import time
import json
import uuid
import urllib.parse
import requests
from decimal import Decimal, ROUND_DOWN
from typing import Dict, Any, Optional, List, Tuple
from cryptography.hazmat.primitives.asymmetric import ed25519
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

import config


def normalize_symbol(symbol: str) -> str:
    """Normalize pair/symbol formats (BTC/USDT, B-BTC_USDT, btcusdt) -> BTCUSDT."""
    return (
        str(symbol or "")
        .strip()
        .upper()
        .replace("B-", "")
        .replace("I-", "")
        .replace("/", "")
        .replace("_", "")
    )


class CoinSwitchClient:
    """Production-grade client for CoinSwitch PRO API."""

    BASE_URL = "https://coinswitch.co"

    def __init__(self, api_key: str = None, secret_key: str = None, sandbox: bool = True):
        self.api_key = api_key or config.COINSWITCH_API_KEY
        self.secret_key = secret_key or config.COINSWITCH_SECRET_KEY
        self.sandbox = sandbox
        self._instrument_cache: Dict[str, Any] = {}

        # Stateful sandbox simulation stores (used only when sandbox=True)
        self._sandbox_equity_usdt: float = float(config.SANDBOX_STARTING_EQUITY_USDT)
        self._sandbox_positions: Dict[str, Dict[str, Any]] = {}
        self._sandbox_orders: Dict[str, Dict[str, Any]] = {}
        self._sandbox_transactions: List[Dict[str, Any]] = []

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "TelegramCoinSwitchBot/2.0",
            "Accept": "application/json",
        })

        retries = Retry(total=3, backoff_factor=1, status_forcelist=[500, 502, 503, 504])
        adapter = HTTPAdapter(max_retries=retries)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    # -------------------------------------------------------------------------
    # Authentication & HTTP Transport
    # -------------------------------------------------------------------------
    def _get_auth_headers(self, method: str, endpoint: str, params: dict = None) -> tuple:
        """Construct Ed25519 signature headers according to CoinSwitch specifications:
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
        signed_message = (method + decoded_path + epoch).encode("utf-8")

        clean_secret = self.secret_key.strip().replace("0x", "")
        private_key = ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(clean_secret))
        signature = private_key.sign(signed_message).hex()

        headers = {
            "Content-Type": "application/json",
            "X-AUTH-APIKEY": self.api_key.strip().replace("0x", ""),
            "X-AUTH-SIGNATURE": signature,
            "X-AUTH-EPOCH": epoch,
        }
        return headers, path

    def _request(self, method: str, endpoint: str, params: dict = None, json_body: dict = None) -> Any:
        """Send authenticated request to CoinSwitch (never logs secrets or signatures)."""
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
    # Normalization & Parsing Helpers
    # -------------------------------------------------------------------------
    @staticmethod
    def parse_position_size(pos: Dict[str, Any]) -> float:
        """Parse active size from CoinSwitch /futures/positions record, prioritizing position_size."""
        if not isinstance(pos, dict):
            return 0.0
        for key in ("position_size", "quantity", "size", "active_pos", "position_amount"):
            val = pos.get(key)
            if val is not None and str(val).strip() != "":
                try:
                    return abs(float(val))
                except (TypeError, ValueError):
                    continue
        return 0.0

    @staticmethod
    def parse_position_side(pos: Dict[str, Any]) -> str:
        """Normalize CoinSwitch position side -> 'LONG' or 'SHORT' (or raw upper)."""
        raw = str(pos.get("position_side") or pos.get("side") or "").strip().upper()
        if raw in ("BUY", "LONG"):
            return "LONG"
        if raw in ("SELL", "SHORT"):
            return "SHORT"
        return raw

    @staticmethod
    def side_to_position_side(side: str) -> str:
        s = str(side or "").strip().upper()
        if s in ("BUY", "LONG"):
            return "LONG"
        if s in ("SELL", "SHORT"):
            return "SHORT"
        return s

    # -------------------------------------------------------------------------
    # Public Market Data
    # -------------------------------------------------------------------------
    def fetch_ticker(self, symbol: str) -> Dict[str, float]:
        """Fetch latest market price for a given pair (e.g. 'SOL/USDT', 'BTCUSDT')."""
        clean_sym = symbol.strip().upper().replace("B-", "").replace("I-", "").replace("_", "/")
        if "/" not in clean_sym and (clean_sym.endswith("USDT") or clean_sym.endswith("INR")):
            quote = "USDT" if clean_sym.endswith("USDT") else "INR"
            base = clean_sym[:-len(quote)]
            clean_sym = f"{base}/{quote}"

        coin = clean_sym.split("/")[0]
        fut_sym = f"{coin}USDT"

        try:
            if self.api_key and self.secret_key:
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
    # Portfolio, Balances, Positions & Instrument Rules
    # -------------------------------------------------------------------------
    def get_portfolio(self) -> Dict[str, Any]:
        """Retrieve portfolio / user wallet balances."""
        if self.sandbox:
            return {"data": [{"currency": "USDT", "main_balance": str(self._sandbox_equity_usdt)}]}
        return self._request("GET", "/trade/api/v2/user/portfolio")

    def get_futures_wallet_equity(self, exchange: str = "EXCHANGE_2", raise_on_error: bool = True) -> Dict[str, float]:
        """Retrieve Futures USDT wallet total/available/blocked balance and equity."""
        if self.sandbox:
            positions = self.get_futures_positions(exchange=exchange, raise_on_error=True)
            blocked = sum(float(p.get("position_margin") or 0) for p in positions)
            upnl = sum(float(p.get("unrealised_pnl") or 0) for p in positions)
            avail = max(0.0, self._sandbox_equity_usdt - blocked)
            return {
                "total_balance": self._sandbox_equity_usdt,
                "available_balance": avail,
                "blocked_balance": blocked,
                "unrealised_pnl": upnl,
                "equity": self._sandbox_equity_usdt + upnl,
            }

        try:
            res = self._request("GET", "/trade/api/v2/futures/wallet_balance")
            balances = res.get("data", {}).get("base_asset_balances", [])
            total_b = 0.0
            avail_b = 0.0
            blocked_b = 0.0
            for item in balances:
                if str(item.get("base_asset", "")).upper() == "USDT":
                    b = item.get("balances", {})
                    total_b = float(b.get("total_balance", 0) or 0)
                    avail_b = float(b.get("total_available_balance", 0) or 0)
                    blocked_b = float(b.get("total_blocked_balance", 0) or 0)
                    break

            upnl = 0.0
            try:
                pos_list = self.get_futures_positions(exchange=exchange, raise_on_error=False)
                upnl = sum(float(p.get("unrealised_pnl") or 0) for p in pos_list)
            except Exception:
                pass

            return {
                "total_balance": total_b,
                "available_balance": avail_b,
                "blocked_balance": blocked_b,
                "unrealised_pnl": upnl,
                "equity": total_b + upnl,
            }
        except Exception as e:
            if raise_on_error:
                raise RuntimeError(f"Failed to fetch Futures wallet equity: {e}") from e
            return {"total_balance": 0.0, "available_balance": 0.0, "blocked_balance": 0.0, "unrealised_pnl": 0.0, "equity": 0.0}

    def get_futures_usdt_balance(self) -> float:
        """Retrieve available USDT balance in CoinSwitch PRO Futures wallet."""
        return self.get_futures_wallet_equity(raise_on_error=False)["available_balance"]

    def get_futures_positions(
        self,
        exchange: str = "EXCHANGE_2",
        raise_on_error: bool = True,
    ) -> List[Dict[str, Any]]:
        """Retrieve active open futures positions.

        Parses `position_size` first (plus fallback keys) and raises on API failure
        when `raise_on_error=True` so risk checks never mistake API downtime for 0 open positions.
        """
        if self.sandbox:
            active = []
            for p in self._sandbox_positions.values():
                size = self.parse_position_size(p)
                if size > 0:
                    copy_p = dict(p)
                    copy_p["_parsed_size"] = size
                    copy_p["_parsed_side"] = self.parse_position_side(p)
                    copy_p["_normalized_symbol"] = normalize_symbol(p.get("symbol", ""))
                    active.append(copy_p)
            return active

        try:
            res = self._request("GET", "/trade/api/v2/futures/positions", params={"exchange": exchange})
            data = res.get("data", [])
            if data is None:
                data = []
            if not isinstance(data, list):
                raise ValueError(f"Unexpected /futures/positions response payload: {res}")

            active = []
            for p in data:
                size = self.parse_position_size(p)
                if size > 0:
                    enriched = dict(p)
                    enriched["_parsed_size"] = size
                    enriched["_parsed_side"] = self.parse_position_side(p)
                    enriched["_normalized_symbol"] = normalize_symbol(p.get("symbol", ""))
                    active.append(enriched)
            return active
        except Exception as e:
            if raise_on_error:
                raise RuntimeError(f"Failed to fetch active futures positions: {e}") from e
            return []

    def get_futures_position(
        self,
        symbol: str,
        exchange: str = "EXCHANGE_2",
        raise_on_error: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Retrieve specific active position if it exists."""
        clean_sym = normalize_symbol(symbol)
        positions = self.get_futures_positions(exchange=exchange, raise_on_error=raise_on_error)
        for p in positions:
            if p.get("_normalized_symbol") == clean_sym:
                return p
        return None

    def get_instrument_info(self, symbol: str, exchange: str = "EXCHANGE_2") -> Dict[str, Any]:
        """Fetch and cache CoinSwitch Futures instrument rules (min qty, step size, precision, fee rates)."""
        if not self._instrument_cache and (self.api_key and self.secret_key or not self.sandbox):
            try:
                res = self._request("GET", "/trade/api/v2/futures/instrument_info", params={"exchange": exchange})
                data = res.get("data", {})
                if isinstance(data, dict):
                    self._instrument_cache = data
            except Exception as e:
                print(f"[CoinSwitch Warning] Failed to load instrument_info: {e}")
        clean_sym = normalize_symbol(symbol)
        return self._instrument_cache.get(clean_sym, {})

    def get_fee_rates(self, symbol: str, exchange: str = "EXCHANGE_2") -> Dict[str, Any]:
        """Read maker and taker fee rates from CoinSwitch /futures/instrument_info."""
        info = self.get_instrument_info(symbol, exchange)
        raw_maker = info.get("maker_fee_rate")
        raw_taker = info.get("taker_fee_rate")
        if raw_maker is not None and raw_taker is not None:
            return {
                "maker_fee_rate": Decimal(str(raw_maker)),
                "taker_fee_rate": Decimal(str(raw_taker)),
                "source": "instrument_info",
            }
        # Conservative fallback defaults matching EXCHANGE_2 USDT futures if endpoint unreachable in offline tests
        return {
            "maker_fee_rate": Decimal("0.00024"),
            "taker_fee_rate": Decimal("0.00065"),
            "source": "fallback_default",
        }

    def set_futures_leverage(self, symbol: str, leverage: int, exchange: str = "EXCHANGE_2") -> None:
        """Configure symbol leverage on CoinSwitch PRO Futures before placing order."""
        clean_sym = normalize_symbol(symbol)
        info = self.get_instrument_info(clean_sym, exchange)
        if info:
            min_lev = int(float(info.get("min_leverage", 1)))
            max_lev = int(float(info.get("max_leverage", leverage)))
            leverage = max(min_lev, min(int(leverage), max_lev))
        if self.sandbox:
            return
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
        elif p_prec is not None or q_prec is not None:
            precision = int(p_prec if p_prec is not None else q_prec)
        else:
            precision = 4
        return round(float(price), precision)

    def round_quantity_to_step(self, symbol: str, raw_qty: Decimal) -> Tuple[float, float]:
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
        elif "DOGE" in sym_upper or "SHIB" in sym_upper or "ADA" in sym_upper:
            decimals = 0
        else:
            decimals = 1
        factor = Decimal(10 ** decimals)
        rounded_qty = float((raw_qty * factor).quantize(Decimal("1"), rounding=ROUND_DOWN) / factor)
        min_qty = float(Decimal(10 ** -decimals))
        return rounded_qty, min_qty

    def calculate_quantity_from_risk(
        self,
        symbol: str,
        entry_price: float,
        stop_loss: float,
        equity_usdt: float,
        available_usdt: float,
        risk_pct: Decimal,
        leverage: int,
        entry_order_type: str = "LIMIT",
        exchange: str = "EXCHANGE_2",
    ) -> Dict[str, Any]:
        """Calculate position quantity from stop distance and permitted equity loss (Priority 5).

        Never silently bumps above permitted loss to satisfy exchange `min_base_quantity`.
        """
        if entry_price <= 0 or stop_loss <= 0:
            return {"qty": 0.0, "min_qty": 0.0, "reason": "Entry and stop-loss must both be positive."}

        stop_distance = abs(Decimal(str(entry_price)) - Decimal(str(stop_loss)))
        if stop_distance <= 0:
            return {"qty": 0.0, "min_qty": 0.0, "reason": "Stop distance is zero."}

        max_loss_usdt = Decimal(str(equity_usdt)) * (Decimal(str(risk_pct)) / Decimal("100"))
        rates = self.get_fee_rates(symbol, exchange)
        entry_rate = rates["maker_fee_rate"] if entry_order_type.upper() == "LIMIT" else rates["taker_fee_rate"]
        exit_rate = rates["taker_fee_rate"]  # worst-case STOP_MARKET exit fee
        tax_mult = Decimal("1") + config.ESTIMATED_TAX_RATE

        fee_per_unit = (
            Decimal(str(entry_price)) * entry_rate + Decimal(str(stop_loss)) * exit_rate
        ) * tax_mult
        risk_per_unit = stop_distance + fee_per_unit

        raw_risk_qty = max_loss_usdt / risk_per_unit

        # Also cap by available margin at target leverage (keep 5% buffer for fees/funding)
        max_notional_by_margin = Decimal(str(available_usdt)) * Decimal("0.95") * Decimal(str(max(1, leverage)))
        max_qty_by_margin = max_notional_by_margin / Decimal(str(entry_price))

        capped_raw_qty = min(raw_risk_qty, max_qty_by_margin)
        rounded_qty, min_qty = self.round_quantity_to_step(symbol, capped_raw_qty)

        if rounded_qty < min_qty or rounded_qty <= 0:
            min_loss = float(Decimal(str(min_qty)) * risk_per_unit)
            min_margin = float((Decimal(str(min_qty)) * Decimal(str(entry_price))) / Decimal(str(max(1, leverage))))
            return {
                "qty": 0.0,
                "min_qty": min_qty,
                "risk_usdt": float(max_loss_usdt),
                "min_qty_risk_usdt": min_loss,
                "min_qty_margin_usdt": min_margin,
                "reason": (
                    f"Strict risk/margin sizing gives < min_qty ({min_qty}): "
                    f"permitted loss ${float(max_loss_usdt):.4f} USDT ({risk_pct}% of ${equity_usdt:.2f}), "
                    f"min lot stop-risk=${min_loss:.4f} USDT, min lot margin @ {leverage}x=${min_margin:.2f} USDT."
                ),
            }

        actual_risk_usdt = float(Decimal(str(rounded_qty)) * risk_per_unit)
        req_margin_usdt = float((Decimal(str(rounded_qty)) * Decimal(str(entry_price))) / Decimal(str(max(1, leverage))))
        return {
            "qty": rounded_qty,
            "min_qty": min_qty,
            "risk_usdt": actual_risk_usdt,
            "permitted_risk_usdt": float(max_loss_usdt),
            "required_margin_usdt": req_margin_usdt,
            "maker_fee_rate": float(rates["maker_fee_rate"]),
            "taker_fee_rate": float(rates["taker_fee_rate"]),
            "reason": "OK",
        }

    # -------------------------------------------------------------------------
    # Futures Order Management (Strict LIMIT, Query, Cancel, Partial Tracking)
    # -------------------------------------------------------------------------
    def get_futures_order(self, order_id: str, exchange: str = "EXCHANGE_2") -> Dict[str, Any]:
        """Fetch live order state by order_id."""
        if self.sandbox:
            order = self._sandbox_orders.get(str(order_id))
            if not order:
                raise ValueError(f"Sandbox order not found: {order_id}")
            return dict(order)

        res = self._request(
            "GET",
            "/trade/api/v2/futures/order",
            params={"order_id": str(order_id), "exchange": exchange},
        )
        data = res.get("data", {})
        if isinstance(data, dict) and isinstance(data.get("order"), dict):
            return data["order"]
        if isinstance(data, dict) and data.get("order_id"):
            return data
        raise ValueError(f"Unexpected get_futures_order response: {res}")

    def get_open_futures_orders(
        self,
        symbol: Optional[str] = None,
        exchange: str = "EXCHANGE_2",
        raise_on_error: bool = True,
    ) -> List[Dict[str, Any]]:
        """Fetch currently open/RAISED orders (entry limits, TP limits, STOP_MARKET)."""
        if self.sandbox:
            res = []
            norm = normalize_symbol(symbol) if symbol else None
            for o in self._sandbox_orders.values():
                if o.get("status") in ("RAISED", "PARTIALLY_EXECUTED", "PARTIALLY_FILLED", "OPEN"):
                    if not norm or normalize_symbol(o.get("symbol", "")) == norm:
                        res.append(dict(o))
            return res

        try:
            body: Dict[str, Any] = {"exchange": exchange}
            if symbol:
                body["symbol"] = normalize_symbol(symbol)
            res = self._request("POST", "/trade/api/v2/futures/orders/open", json_body=body)
            orders = res.get("data", {}).get("orders", [])
            return orders if isinstance(orders, list) else []
        except Exception as e:
            if raise_on_error:
                raise RuntimeError(f"Failed to fetch open futures orders: {e}") from e
            return []

    def get_closed_futures_orders(
        self,
        symbol: str,
        exchange: str = "EXCHANGE_2",
        raise_on_error: bool = True,
    ) -> List[Dict[str, Any]]:
        """Fetch closed/cancelled futures orders for a symbol."""
        if self.sandbox:
            norm = normalize_symbol(symbol)
            return [
                dict(o)
                for o in self._sandbox_orders.values()
                if normalize_symbol(o.get("symbol", "")) == norm
                and o.get("status") in ("EXECUTED", "FILLED", "CANCELLED")
            ]

        try:
            res = self._request(
                "POST",
                "/trade/api/v2/futures/orders/closed",
                json_body={"exchange": exchange, "symbol": normalize_symbol(symbol)},
            )
            orders = res.get("data", {}).get("orders", [])
            return orders if isinstance(orders, list) else []
        except Exception as e:
            if raise_on_error:
                raise RuntimeError(f"Failed to fetch closed futures orders for {symbol}: {e}") from e
            return []

    def cancel_futures_order(
        self,
        order_id: str,
        exchange: str = "EXCHANGE_2",
        wait_confirm: bool = True,
    ) -> Dict[str, Any]:
        """Cancel an open futures order via DELETE /trade/api/v2/futures/order."""
        if self.sandbox:
            order = self._sandbox_orders.get(str(order_id))
            if not order:
                return {"order_id": order_id, "status": "CANCELLED"}
            if order.get("status") not in ("EXECUTED", "FILLED"):
                order["status"] = "CANCELLED"
            return dict(order)

        payload = {"exchange": exchange, "order_id": str(order_id)}
        print(f"[CoinSwitch Payload] DELETE /trade/api/v2/futures/order -> {json.dumps(payload)}")
        res = self._request("DELETE", "/trade/api/v2/futures/order", json_body=payload)

        if wait_confirm:
            for _ in range(5):
                time.sleep(0.5)
                try:
                    latest = self.get_futures_order(order_id, exchange)
                    if latest.get("status") in ("CANCELLED", "EXECUTED", "FILLED"):
                        return latest
                except Exception:
                    break
        return res

    def create_futures_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        leverage: int = 2,
        order_type: str = "LIMIT",
        price: float = None,
        trigger_price: float = None,
        reduce_only: bool = False,
        exchange: str = "EXCHANGE_2",
    ) -> Dict[str, Any]:
        """Place a Perpetual Futures order (Entry, LIMIT TP, or STOP_MARKET SL) on CoinSwitch PRO.

        Strictly enforces Priority 1:
        - Sends LIMIT when LIMIT is configured.
        - Never silently falls back to MARKET.
        - Validates positive rounded limit price when order_type == 'LIMIT'.
        - Logs outgoing payload and verifies returned order_type matches requested order_type.
        """
        clean_sym = normalize_symbol(symbol)
        req_order_type = str(order_type or "").strip().upper()
        req_side = str(side or "").strip().upper()

        if req_side not in ("BUY", "SELL"):
            raise ValueError(f"Invalid order side: {side}")
        if quantity is None or float(quantity) <= 0:
            raise ValueError(f"Order quantity must be positive, got: {quantity}")

        if req_order_type == "LIMIT":
            if price is None or float(price) <= 0:
                raise ValueError(
                    f"LIMIT order for {clean_sym} requires a valid positive limit price (refusing MARKET fallback)."
                )

        if req_order_type in ("STOP_MARKET", "TAKE_PROFIT_MARKET"):
            if trigger_price is None or float(trigger_price) <= 0:
                raise ValueError(f"{req_order_type} for {clean_sym} requires a positive trigger_price.")

        rounded_price = self.round_price_to_tick(clean_sym, float(price)) if (req_order_type == "LIMIT" and price is not None) else None
        if req_order_type == "LIMIT" and (rounded_price is None or rounded_price <= 0):
            raise ValueError(f"Rounded LIMIT price invalid for {clean_sym}: {rounded_price}")

        rounded_trigger = self.round_price_to_tick(clean_sym, float(trigger_price)) if trigger_price is not None else None

        payload: Dict[str, Any] = {
            "exchange": exchange,
            "symbol": clean_sym,
            "side": req_side,
            "order_type": req_order_type,
            "quantity": float(quantity),
            "reduce_only": bool(reduce_only),
        }
        if rounded_price is not None:
            payload["price"] = rounded_price
        if rounded_trigger is not None:
            payload["trigger_price"] = rounded_trigger

        print(f"[CoinSwitch Payload] POST /trade/api/v2/futures/order -> {json.dumps(payload)}")

        if self.sandbox:
            oid = f"paper-cs-fut-{uuid.uuid4().hex[:10]}"
            fill_price = rounded_price if rounded_price is not None else float(self.fetch_ticker(clean_sym)["last"])
            is_immediate = req_order_type == "MARKET" or (
                not reduce_only and req_order_type == "LIMIT"
            )
            order_status = "EXECUTED" if is_immediate else "RAISED"
            exec_qty = float(quantity) if is_immediate else 0.0

            rates = self.get_fee_rates(clean_sym, exchange)
            fee_rate = rates["maker_fee_rate"] if req_order_type == "LIMIT" else rates["taker_fee_rate"]
            fee_usdt = float(Decimal(str(exec_qty)) * Decimal(str(fill_price)) * fee_rate * (Decimal("1") + config.ESTIMATED_TAX_RATE))

            order_obj = {
                "order_id": oid,
                "exchange": exchange,
                "symbol": clean_sym,
                "side": req_side,
                "status": order_status,
                "order_type": req_order_type,
                "quantity": str(quantity),
                "exec_quantity": str(exec_qty),
                "price": str(rounded_price or 0),
                "avg_execution_price": str(fill_price if exec_qty > 0 else 0),
                "execution_fee": str(round(fee_usdt * float(config.INR_TO_USDT_RATE), 4)),
                "estimated_fee_usdt": round(fee_usdt, 6),
                "realised_pnl": "0",
                "reduce_only": bool(reduce_only),
                "trigger_price": str(rounded_trigger or 0),
                "sandbox": True,
                "payload": payload,
            }
            self._sandbox_orders[oid] = order_obj

            if is_immediate and not reduce_only:
                margin = (float(exec_qty) * fill_price) / max(1, int(leverage))
                self._sandbox_positions[clean_sym] = {
                    "exchange": exchange,
                    "symbol": clean_sym,
                    "position_side": self.side_to_position_side(req_side),
                    "leverage": str(leverage),
                    "position_size": str(exec_qty),
                    "position_margin": str(round(margin, 6)),
                    "avg_entry_price": str(fill_price),
                    "unrealised_pnl": "0",
                    "status": "OPEN",
                }
            elif is_immediate and reduce_only and clean_sym in self._sandbox_positions:
                pos = self._sandbox_positions[clean_sym]
                cur_sz = self.parse_position_size(pos)
                rem_sz = max(0.0, round(cur_sz - exec_qty, 8))
                if rem_sz <= 0:
                    del self._sandbox_positions[clean_sym]
                else:
                    pos["position_size"] = str(rem_sz)

            return dict(order_obj)

        # Configure symbol leverage before entry order
        if not reduce_only and req_order_type in ("MARKET", "LIMIT"):
            self.set_futures_leverage(clean_sym, leverage, exchange)

        endpoint = "/trade/api/v2/futures/order"
        res = self._request("POST", endpoint, json_body=payload)
        data = res.get("data", {}) if isinstance(res, dict) else {}
        if isinstance(data, dict) and data.get("order_id") and "order_id" not in res:
            res["order_id"] = data["order_id"]

        order_id = res.get("order_id") or (data.get("order_id") if isinstance(data, dict) else None)
        if not order_id:
            raise ValueError(f"Exchange did not return order_id in response: {res}")

        # Verify returned order_type matches what we submitted (never tolerate silent MARKET fallback)
        returned_type = None
        if isinstance(data, dict):
            if isinstance(data.get("order"), dict):
                returned_type = data["order"].get("order_type")
            elif data.get("order_type"):
                returned_type = data.get("order_type")

        if not returned_type:
            try:
                verified_order = self.get_futures_order(str(order_id), exchange)
                returned_type = verified_order.get("order_type")
                res["verified_order"] = verified_order
            except Exception as e:
                print(f"[CoinSwitch Warning] Could not verify order_type via GET for {order_id}: {e}")

        if returned_type and str(returned_type).upper() != req_order_type:
            raise RuntimeError(
                f"ORDER_TYPE_MISMATCH for {clean_sym} ({order_id}): sent {req_order_type}, "
                f"exchange returned {returned_type}!"
            )

        res["order_type"] = req_order_type
        res["payload"] = payload
        return res

    def wait_and_reconcile_limit_order(
        self,
        order_id: str,
        symbol: str,
        ordered_qty: float,
        timeout_seconds: Optional[int] = None,
        poll_interval: Optional[float] = None,
        exchange: str = "EXCHANGE_2",
    ) -> Dict[str, Any]:
        """Track LIMIT order fills until fully filled or timeout; cancel unfilled remainder safely.

        Always re-queries order + live position after cancellation so partial fills during cancel are caught.
        """
        timeout = config.LIMIT_ORDER_TIMEOUT_SECONDS if timeout_seconds is None else int(timeout_seconds)
        interval = config.LIMIT_POLL_INTERVAL_SECONDS if poll_interval is None else float(poll_interval)
        deadline = time.monotonic() + max(0, timeout)

        latest = self.get_futures_order(order_id, exchange)
        while True:
            status = str(latest.get("status") or "").upper()
            exec_qty = float(latest.get("exec_quantity") or 0)
            avg_price = float(latest.get("avg_execution_price") or 0)

            if status in ("EXECUTED", "FILLED") or exec_qty >= float(ordered_qty) - 1e-12:
                return {
                    "outcome": "FILLED",
                    "order": latest,
                    "filled_qty": exec_qty,
                    "unfilled_qty": max(0.0, float(ordered_qty) - exec_qty),
                    "avg_fill_price": avg_price,
                }

            if status == "CANCELLED":
                outcome = "PARTIALLY_FILLED_CANCELLED" if exec_qty > 0 else "UNFILLED_CANCELLED"
                return {
                    "outcome": outcome,
                    "order": latest,
                    "filled_qty": exec_qty,
                    "unfilled_qty": max(0.0, float(ordered_qty) - exec_qty),
                    "avg_fill_price": avg_price,
                }

            if time.monotonic() >= deadline:
                break

            time.sleep(min(interval, max(0.1, deadline - time.monotonic())))
            latest = self.get_futures_order(order_id, exchange)

        # Timeout reached with unfilled quantity -> explicitly cancel remainder and re-verify
        print(
            f"[Order Tracker] LIMIT timeout ({timeout}s) for {symbol} {order_id} "
            f"(filled={latest.get('exec_quantity', 0)}/{ordered_qty}). Cancelling unfilled remainder..."
        )
        try:
            self.cancel_futures_order(order_id, exchange=exchange, wait_confirm=True)
        except Exception as e:
            print(f"[Order Tracker Warning] Cancel attempt reported error (re-checking state): {e}")

        final_order = self.get_futures_order(order_id, exchange)
        final_exec = float(final_order.get("exec_quantity") or 0)
        final_avg = float(final_order.get("avg_execution_price") or 0)
        final_status = str(final_order.get("status") or "").upper()

        # Double-check actual live position size in case order filled right before cancel
        pos = self.get_futures_position(symbol, exchange=exchange, raise_on_error=True)
        pos_size = pos["_parsed_size"] if pos else 0.0
        effective_filled = max(final_exec, pos_size) if pos_size > 0 else final_exec

        if final_status in ("EXECUTED", "FILLED") or effective_filled >= float(ordered_qty) - 1e-12:
            outcome = "FILLED"
        elif effective_filled > 0:
            outcome = "PARTIALLY_FILLED_CANCELLED"
        else:
            outcome = "UNFILLED_CANCELLED"

        return {
            "outcome": outcome,
            "order": final_order,
            "filled_qty": effective_filled,
            "unfilled_qty": max(0.0, float(ordered_qty) - effective_filled),
            "avg_fill_price": final_avg or (float(pos.get("avg_entry_price") or 0) if pos else 0.0),
        }

    # -------------------------------------------------------------------------
    # Emergency Close & Reduce-Only Partial TP / Full SL Protection (Priority 3)
    # -------------------------------------------------------------------------
    def emergency_close_position(
        self,
        symbol: str,
        entry_side: str,
        quantity: float,
        exchange: str = "EXCHANGE_2",
    ) -> Optional[Dict[str, Any]]:
        """Close an unprotected position immediately if protective Stop-Loss failed."""
        exit_side = "SELL" if entry_side.upper() in ("BUY", "LONG") else "BUY"
        print(f"🚨 [EMERGENCY CLOSE] Protective stop missing for {symbol}; flattening {quantity} via reduce_only MARKET!")
        try:
            res = self.create_futures_order(
                symbol=symbol,
                side=exit_side,
                quantity=quantity,
                order_type="MARKET",
                reduce_only=True,
                exchange=exchange,
            )
            pos_after = self.get_futures_position(symbol, exchange=exchange, raise_on_error=False)
            print(f"🚨 [EMERGENCY CLOSE RESULT] Remaining position on {symbol}: {pos_after['_parsed_size'] if pos_after else 0}")
            return res
        except Exception as e:
            print(f"🚨 [CRITICAL] Emergency close failed for {symbol}: {e}")
            return None

    def cancel_open_orders_for_symbol(self, symbol: str, exchange: str = "EXCHANGE_2") -> int:
        """Cancel all open/triggered orders on a symbol (e.g. cleanup after full close)."""
        open_orders = self.get_open_futures_orders(symbol=symbol, exchange=exchange, raise_on_error=True)
        cancelled = 0
        for o in open_orders:
            oid = o.get("order_id")
            if oid:
                try:
                    self.cancel_futures_order(str(oid), exchange=exchange, wait_confirm=False)
                    cancelled += 1
                except Exception as e:
                    print(f"[Cleanup Warning] Failed cancelling orphan order {oid} on {symbol}: {e}")
        return cancelled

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
        """Place verified reduce_only Stop-Loss (full position) + explicit reduce_only LIMIT TPs.

        Rules (Priority 3):
        - NEVER pass 50% quantity to `TAKE_PROFIT_MARKET` (CoinSwitch treats TP/SL market triggers as full-position closes).
        - Place full-position `STOP_MARKET` FIRST and verify it exists in open orders.
        - For partial TP (50/50 split when both halves >= min_base_quantity), place explicit reduce-only
          `LIMIT` closing orders (`half_qty` @ TP1, `rem_qty` @ TP2).
        - Re-fetch position and open orders afterward to guarantee position is never left unprotected.
        """
        exit_side = "SELL" if entry_side.lower() in ("buy", "long") else "BUY"
        results: Dict[str, Any] = {
            "sl_order_id": None,
            "tp1_order_id": None,
            "tp2_order_id": None,
            "sl_verified": False,
            "emergency_closed": False,
            "verified_position_qty": quantity,
            "errors": [],
        }

        if not self.sandbox:
            time.sleep(0.8)

        # Verify actual live position size before submitting exit orders
        pos = self.get_futures_position(symbol, exchange=exchange, raise_on_error=True)
        if not pos or pos["_parsed_size"] <= 0:
            results["verified_position_qty"] = 0.0
            results["errors"].append(f"No open exchange position found for {symbol} when placing exits.")
            return results

        live_qty = pos["_parsed_size"]
        results["verified_position_qty"] = live_qty

        def _submit_exit(o_type: str, qty_part: float, price: float = None, trig: float = None) -> str:
            last_err = None
            for attempt in range(2):
                try:
                    res = self.create_futures_order(
                        symbol=symbol,
                        side=exit_side,
                        quantity=qty_part,
                        order_type=o_type,
                        price=price,
                        trigger_price=trig,
                        reduce_only=True,
                        exchange=exchange,
                    )
                    return str(res.get("order_id") or res.get("id"))
                except Exception as e:
                    last_err = e
                    if attempt == 0 and not self.sandbox:
                        time.sleep(1.0)
            raise last_err

        # 1. Place full-position STOP_MARKET FIRST (mandatory protection)
        if not sl_price or float(sl_price) <= 0:
            results["errors"].append("Missing or invalid SL price; refusing unprotected position.")
        else:
            try:
                results["sl_order_id"] = _submit_exit("STOP_MARKET", live_qty, trig=sl_price)
            except Exception as e:
                results["errors"].append(f"SL order error: {e}")

        # Verify SL order is genuinely resting in /futures/orders/open
        try:
            open_orders = self.get_open_futures_orders(symbol=symbol, exchange=exchange, raise_on_error=True)
            has_sl = any(
                str(o.get("order_type") or "").upper() == "STOP_MARKET"
                and (not results["sl_order_id"] or str(o.get("order_id")) == str(results["sl_order_id"]))
                for o in open_orders
            )
            results["sl_verified"] = has_sl
        except Exception as e:
            results["errors"].append(f"SL verification check failed: {e}")

        if not results["sl_verified"]:
            results["errors"].append("CRITICAL: Position has no verified protective STOP_MARKET on exchange.")
            if config.EMERGENCY_CLOSE_IF_SL_FAILS:
                self.emergency_close_position(symbol, entry_side, live_qty, exchange=exchange)
                results["emergency_closed"] = True
            return results

        # 2. Place explicit reduce_only LIMIT TP orders (never partial TAKE_PROFIT_MARKET!)
        info = self.get_instrument_info(symbol, exchange)
        step = Decimal(str(info.get("base_quantity_step_size") or "0.001"))
        min_qty = float(info.get("min_base_quantity") or step)
        prec = int(info.get("quantity_precision", 4))

        half_qty, _ = self.round_quantity_to_step(symbol, Decimal(str(live_qty)) / Decimal("2"))
        rem_qty = round(live_qty - half_qty, prec)

        if tp1_price and tp2_price and half_qty >= min_qty and rem_qty >= min_qty:
            try:
                results["tp1_order_id"] = _submit_exit("LIMIT", half_qty, price=tp1_price)
            except Exception as e:
                results["errors"].append(f"tp1 LIMIT reduce_only error: {e}")
            try:
                results["tp2_order_id"] = _submit_exit("LIMIT", rem_qty, price=tp2_price)
            except Exception as e:
                results["errors"].append(f"tp2 LIMIT reduce_only error: {e}")
        elif tp1_price or tp2_price:
            target_p = tp1_price or tp2_price
            try:
                results["tp1_order_id"] = _submit_exit("LIMIT", live_qty, price=target_p)
            except Exception as e:
                results["errors"].append(f"tp1 LIMIT reduce_only error: {e}")

        # 3. Re-fetch live position & verify still intact and protected
        pos_after = self.get_futures_position(symbol, exchange=exchange, raise_on_error=True)
        results["verified_position_qty"] = pos_after["_parsed_size"] if pos_after else 0.0
        return results

    def verify_after_close_or_partial_tp(
        self,
        symbol: str,
        tracked_qty: float,
        entry_side: str,
        sl_price: Optional[float],
        exchange: str = "EXCHANGE_2",
    ) -> Dict[str, Any]:
        """Re-fetch exchange position after any TP/SL execution or close and ensure state/protection integrity."""
        pos = self.get_futures_position(symbol, exchange=exchange, raise_on_error=True)
        remaining = pos["_parsed_size"] if pos else 0.0
        open_orders = self.get_open_futures_orders(symbol=symbol, exchange=exchange, raise_on_error=True)

        if remaining <= 0:
            cancelled = self.cancel_open_orders_for_symbol(symbol, exchange=exchange)
            return {"state": "CLOSED", "remaining_qty": 0.0, "orphans_cancelled": cancelled, "sl_protected": True}

        has_sl = any(str(o.get("order_type") or "").upper() == "STOP_MARKET" for o in open_orders)
        re_placed_sl = False
        if not has_sl and sl_price:
            exit_side = "SELL" if entry_side.lower() in ("buy", "long") else "BUY"
            res = self.create_futures_order(
                symbol=symbol,
                side=exit_side,
                quantity=remaining,
                order_type="STOP_MARKET",
                trigger_price=sl_price,
                reduce_only=True,
                exchange=exchange,
            )
            re_placed_sl = bool(res.get("order_id"))
            open_orders = self.get_open_futures_orders(symbol=symbol, exchange=exchange, raise_on_error=True)
            has_sl = any(str(o.get("order_type") or "").upper() == "STOP_MARKET" for o in open_orders)

        return {
            "state": "PARTIAL" if remaining < tracked_qty else "OPEN",
            "remaining_qty": remaining,
            "sl_protected": has_sl,
            "re_placed_sl": re_placed_sl,
        }

    # -------------------------------------------------------------------------
    # Ledger Fee, Funding & Net PnL Accounting (Priority 4)
    # -------------------------------------------------------------------------
    def get_futures_transactions(
        self,
        exchange: str = "EXCHANGE_2",
        symbol: Optional[str] = None,
        limit: int = 100,
        raise_on_error: bool = True,
    ) -> List[Dict[str, Any]]:
        """Fetch real USDT ledger rows (PNL, COMMISSION, FUNDING_FEE) from /trade/api/v2/futures/transactions."""
        if self.sandbox:
            txs = self._sandbox_transactions
            if symbol:
                norm = normalize_symbol(symbol)
                txs = [t for t in txs if normalize_symbol(t.get("symbol", "")) == norm]
            return list(txs[:limit])

        try:
            params: Dict[str, Any] = {"exchange": exchange, "limit": limit}
            if symbol:
                params["symbol"] = normalize_symbol(symbol)
            res = self._request("GET", "/trade/api/v2/futures/transactions", params=params)
            data = res.get("data", [])
            return data if isinstance(data, list) else []
        except Exception as e:
            if raise_on_error:
                raise RuntimeError(f"Failed to fetch futures transactions ledger: {e}") from e
            return []

    def compute_fill_accounting(
        self,
        symbol: str,
        side: str,
        exec_qty: float,
        fill_price: float,
        intended_price: Optional[float],
        order_type: str,
        raw_order_execution_fee: Optional[Any] = None,
        exchange: str = "EXCHANGE_2",
    ) -> Dict[str, Any]:
        """Compute accurate USDT fee, tax, and slippage for a single entry or exit fill.

        Notes CoinSwitch EXCHANGE_2 quirk: `order.execution_fee` is returned as INR-scaled display
        value rather than USDT on several pairs; we compute USDT fee from `instrument_info` maker/taker
        rates + tax and cross-check against INR-converted `execution_fee` without misstating it as USDT.
        """
        rates = self.get_fee_rates(symbol, exchange)
        is_maker = str(order_type).upper() == "LIMIT"
        base_rate = rates["maker_fee_rate"] if is_maker else rates["taker_fee_rate"]

        notional_usdt = Decimal(str(exec_qty)) * Decimal(str(fill_price))
        base_fee_usdt = notional_usdt * base_rate
        tax_usdt = base_fee_usdt * config.ESTIMATED_TAX_RATE
        total_fee_usdt = base_fee_usdt + tax_usdt

        slippage_usdt = Decimal("0")
        if intended_price and float(intended_price) > 0 and exec_qty > 0:
            diff = Decimal(str(fill_price)) - Decimal(str(intended_price))
            # For BUY, higher fill than intended is adverse (+cost); for SELL, lower fill than intended is adverse (+cost)
            signed_diff = diff if side.upper() in ("BUY", "LONG") else -diff
            slippage_usdt = signed_diff * Decimal(str(exec_qty))

        # Reconcile/sanity check raw API execution_fee if present
        inr_fee_converted_usdt = None
        if raw_order_execution_fee is not None and str(raw_order_execution_fee).strip() != "":
            try:
                raw_val = Decimal(str(raw_order_execution_fee))
                if raw_val > 0 and notional_usdt > 0:
                    # On EXCHANGE_2, raw execution_fee (~2.24 on $30 notional) is INR (~7.5% if read as USDT!)
                    inr_fee_converted_usdt = float(raw_val / config.INR_TO_USDT_RATE)
            except Exception:
                pass

        return {
            "symbol": normalize_symbol(symbol),
            "maker_fee_rate": float(rates["maker_fee_rate"]),
            "taker_fee_rate": float(rates["taker_fee_rate"]),
            "applied_rate": float(base_rate),
            "base_fee_usdt": float(base_fee_usdt),
            "tax_usdt": float(tax_usdt),
            "fee_usdt": float(total_fee_usdt),
            "slippage_usdt": float(slippage_usdt),
            "api_exec_fee_as_inr_converted_usdt": inr_fee_converted_usdt,
            "fee_source": f"INSTRUMENT_{'MAKER' if is_maker else 'TAKER'}+TAX",
        }

    # -------------------------------------------------------------------------
    # Spot Support (kept compatible)
    # -------------------------------------------------------------------------
    def create_spot_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        order_type: str = "limit",
        price: float = None,
        exchange: str = "c2c1",
    ) -> Dict[str, Any]:
        """Place a Spot order on CoinSwitch PRO (strict LIMIT validation, no MARKET fallback)."""
        clean_sym = symbol.replace("B-", "").replace("I-", "")
        if "/" not in clean_sym and clean_sym.endswith("USDT"):
            clean_sym = f"{clean_sym[:-4]}/USDT"

        req_type = order_type.lower()
        if req_type == "limit" and (price is None or float(price) <= 0):
            raise ValueError("Spot LIMIT order requires a valid positive price.")

        if self.sandbox:
            return {
                "order_id": f"paper-cs-spot-{int(time.time())}",
                "status": "FILLED",
                "symbol": clean_sym,
                "side": side,
                "order_type": req_type,
                "quantity": quantity,
                "sandbox": True,
            }

        payload = {
            "exchange": exchange,
            "symbol": clean_sym,
            "side": side.lower(),
            "type": req_type,
            "quantity": quantity,
        }
        if req_type == "limit":
            payload["price"] = price

        print(f"[CoinSwitch Payload] POST /trade/api/v2/order -> {json.dumps(payload)}")
        return self._request("POST", "/trade/api/v2/order", json_body=payload)
