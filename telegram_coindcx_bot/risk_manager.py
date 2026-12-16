# telegram_coindcx_bot/risk_manager.py
"""Risk Manager for Telegram Crypto Calls (Priorities 1, 2, 4 & 5).
Enforces:
- Circuit breaker checks (repeated API errors, position-state mismatches, daily loss limit)
- Strict LIMIT order pricing without silent MARKET fallback
- Stop-distance equity-risk position sizing (0.25-0.5% risk, 1-2x leverage)
- Live exchange position + open order checks via `position_size` (blocking duplicates)
"""

from typing import Dict, Any, Tuple
from decimal import Decimal
import config
import trade_db
from coinswitch_client import normalize_symbol


class RiskManager:
    """Evaluates trades against pre-configured risk parameters before execution."""

    def __init__(self, client: Any):
        self.client = client

    @staticmethod
    def _select_limit_price(
        entry_targets: list,
        side: str,
        current_price: float,
    ) -> float:
        """Choose a strict limit price inside signal entry targets without crossing outside the zone."""
        if len(entry_targets) == 1:
            return float(entry_targets[0])

        min_entry = float(min(entry_targets))
        max_entry = float(max(entry_targets))
        # Clamp live price to [min_entry, max_entry] so LIMIT executes within signal zone
        # and rests as maker when price has moved slightly beyond range within slippage bounds.
        if current_price < min_entry:
            return min_entry
        if current_price > max_entry:
            return max_entry
        return current_price

    @staticmethod
    def is_circuit_breaker_tripped() -> Tuple[bool, str]:
        if trade_db.get_bot_state("circuit_breaker_halted") == "1":
            reason = trade_db.get_bot_state("circuit_breaker_reason") or "Circuit breaker halted."
            return True, reason
        err_count = int(trade_db.get_bot_state("consecutive_api_errors", "0") or "0")
        if err_count >= config.MAX_CONSECUTIVE_API_ERRORS:
            return True, f"Too many consecutive API errors ({err_count}/{config.MAX_CONSECUTIVE_API_ERRORS})."
        return False, ""

    @staticmethod
    def trip_circuit_breaker(reason: str):
        trade_db.set_bot_state("circuit_breaker_halted", "1")
        trade_db.set_bot_state("circuit_breaker_reason", reason)

    @staticmethod
    def reset_circuit_breaker():
        trade_db.set_bot_state("circuit_breaker_halted", "0")
        trade_db.set_bot_state("circuit_breaker_reason", "")
        trade_db.set_bot_state("consecutive_api_errors", "0")

    @staticmethod
    def record_api_error(context: str) -> Tuple[int, bool]:
        count = int(trade_db.get_bot_state("consecutive_api_errors", "0") or "0") + 1
        trade_db.set_bot_state("consecutive_api_errors", str(count))
        tripped = count >= config.MAX_CONSECUTIVE_API_ERRORS
        if tripped:
            RiskManager.trip_circuit_breaker(
                f"Repeated API errors ({count}/{config.MAX_CONSECUTIVE_API_ERRORS}): {context}"
            )
        return count, tripped

    @staticmethod
    def record_api_success():
        if trade_db.get_bot_state("consecutive_api_errors", "0") != "0":
            trade_db.set_bot_state("consecutive_api_errors", "0")

    def validate_and_adjust_signal(self, signal: Dict[str, Any]) -> Tuple[bool, str, Dict[str, Any]]:
        """Validate signal and compute safe LIMIT/risk parameters.

        Returns:
            (is_approved, rejection_reason, adjusted_signal_dict)
        """
        # 0. Circuit breaker check
        tripped, cb_reason = self.is_circuit_breaker_tripped()
        if tripped:
            return False, f"Trading halted by circuit breaker: {cb_reason}", signal

        pair = signal.get("pair", "")
        clean_sym = normalize_symbol(pair)
        side = str(signal.get("side", "")).lower()
        target_pos_side = "LONG" if side == "buy" else "SHORT"
        order_type = str(config.ENTRY_ORDER_TYPE).upper()
        if order_type not in ("LIMIT", "MARKET"):
            return False, f"Unsupported ENTRY_ORDER_TYPE: {order_type}", signal

        # 1. Fetch live market price (fails closed + counts API errors)
        try:
            ticker = self.client.fetch_ticker(pair)
            current_price = float(ticker["last"])
            if current_price <= 0:
                raise ValueError(f"Invalid ticker price: {current_price}")
        except Exception as e:
            self.record_api_error(f"fetch_ticker({pair}): {e}")
            return False, f"Could not fetch current market price for {pair}: {e}", signal

        # 2. Fetch live equity & enforce daily loss limit (Priority 5)
        try:
            wallet = self.client.get_futures_wallet_equity(raise_on_error=True)
            equity_usdt = float(wallet["equity"])
            available_usdt = float(wallet["available_balance"])
        except Exception as e:
            self.record_api_error(f"get_futures_wallet_equity: {e}")
            return False, f"Could not fetch live Futures wallet equity: {e}", signal

        if equity_usdt <= 0:
            return False, f"Account equity is non-positive ({equity_usdt} USDT).", signal

        daily = trade_db.get_or_init_daily_risk_state(equity_usdt)
        if daily.get("halted"):
            return False, f"Daily loss limit reached: {daily.get('halt_reason')}", signal

        start_eq = float(daily["starting_equity_usdt"] or equity_usdt)
        daily_net_ledger = (
            float(daily.get("realized_pnl_usdt") or 0)
            - float(daily.get("fees_usdt") or 0)
            - float(daily.get("funding_usdt") or 0)
        )
        drawdown_pct = max(
            ((start_eq - equity_usdt) / start_eq) * 100.0 if start_eq > 0 else 0.0,
            (-daily_net_ledger / start_eq) * 100.0 if (start_eq > 0 and daily_net_ledger < 0) else 0.0,
        )
        if drawdown_pct >= float(config.DAILY_LOSS_LIMIT_PCT):
            reason = (
                f"Daily loss limit hit ({drawdown_pct:.2f}% >= {config.DAILY_LOSS_LIMIT_PCT}% "
                f"of ${start_eq:.2f} starting equity)."
            )
            trade_db.update_daily_risk_metrics(halt=True, halt_reason=reason)
            return False, reason, signal

        # 3. Leverage capping (Priority 5: 1-2x testing cap)
        raw_leverage = signal.get("leverage") or config.DEFAULT_LEVERAGE
        effective_leverage = min(int(raw_leverage), int(config.MAX_LEVERAGE))
        if effective_leverage < 1:
            effective_leverage = 1
        signal["leverage"] = effective_leverage

        # 4. Entry Price & Strict LIMIT Validation (Priority 1 — NEVER silently fall back to MARKET)
        entry_targets = [float(x) for x in (signal.get("entry_targets") or []) if x and float(x) > 0]
        if order_type == "LIMIT":
            if not entry_targets:
                return False, (
                    f"Order rejected for {pair}: LIMIT entry required (ENTRY_ORDER_TYPE=LIMIT), "
                    f"but signal provided no valid limit price (refusing MARKET fallback)."
                ), signal

            min_entry = min(entry_targets)
            max_entry = max(entry_targets)
            if side == "buy":
                slippage_pct = ((current_price - max_entry) / max_entry) * 100.0
                if slippage_pct > config.MAX_SLIPPAGE_PCT:
                    return False, (
                        f"Current price ({current_price}) is {slippage_pct:.2f}% above entry range "
                        f"({min_entry}-{max_entry})."
                    ), signal
            else:
                slippage_pct = ((min_entry - current_price) / min_entry) * 100.0
                if slippage_pct > config.MAX_SLIPPAGE_PCT:
                    return False, (
                        f"Current price ({current_price}) is {slippage_pct:.2f}% below entry range "
                        f"({min_entry}-{max_entry})."
                    ), signal

            raw_limit = self._select_limit_price(entry_targets, side, current_price)
            rounded_limit = self.client.round_price_to_tick(pair, raw_limit)
            if not rounded_limit or rounded_limit <= 0:
                return False, f"Invalid rounded limit price ({rounded_limit}) for {pair}.", signal
            entry_ref_price = float(rounded_limit)
            signal["limit_price"] = entry_ref_price
            signal["intended_price"] = entry_ref_price
        else:
            entry_ref_price = current_price
            signal["limit_price"] = None
            signal["intended_price"] = current_price

        signal["order_type"] = order_type
        signal["execution_price"] = entry_ref_price

        # 5. Take Profit & Mandatory Stop Loss Directional Sanity Check (Priority 3 & 5)
        tps = [float(x) for x in (signal.get("take_profits") or []) if x and float(x) > 0]
        tp = tps[0] if tps else (float(signal["primary_tp"]) if signal.get("primary_tp") else None)
        tp2 = tps[1] if len(tps) > 1 else None
        sl = float(signal["stop_loss"]) if signal.get("stop_loss") else None

        if not sl or sl <= 0:
            return False, f"Missing/invalid Stop-Loss for {pair}; refused unprotected/unsizable trade.", signal

        signal["primary_tp"] = tp
        signal["take_profit_2"] = tp2
        signal["stop_loss"] = sl

        if side == "buy":
            if sl >= entry_ref_price or sl >= current_price:
                return False, (
                    f"Invalid SL for LONG: SL ({sl}) must be below entry ({entry_ref_price}) and CMP ({current_price})."
                ), signal
            if tp and (tp <= entry_ref_price or tp <= current_price):
                return False, (
                    f"Invalid TP for LONG: TP ({tp}) must be above entry ({entry_ref_price}) and CMP ({current_price})."
                ), signal
            if tp and tp2 and tp2 <= tp:
                signal["take_profit_2"] = None  # ignore non-incremental TP2
        elif side == "sell":
            if sl <= entry_ref_price or sl <= current_price:
                return False, (
                    f"Invalid SL for SHORT: SL ({sl}) must be above entry ({entry_ref_price}) and CMP ({current_price})."
                ), signal
            if tp and (tp >= entry_ref_price or tp >= current_price):
                return False, (
                    f"Invalid TP for SHORT: TP ({tp}) must be below entry ({entry_ref_price}) and CMP ({current_price})."
                ), signal
            if tp and tp2 and tp2 >= tp:
                signal["take_profit_2"] = None

        # 6. Live Exchange Position & Open Order Duplicate Checks (Priority 2 — fails closed!)
        try:
            open_positions = self.client.get_futures_positions(raise_on_error=True)
            open_orders = self.client.get_open_futures_orders(raise_on_error=True)
        except Exception as e:
            self.record_api_error(f"positions/open_orders check: {e}")
            return False, f"Could not verify exchange positions/open orders: {e}", signal

        active_symbols = set()
        for pos in open_positions:
            p_sym = pos.get("_normalized_symbol") or normalize_symbol(pos.get("symbol", ""))
            p_size = pos.get("_parsed_size") if "_parsed_size" in pos else self.client.parse_position_size(pos)
            p_side = pos.get("_parsed_side") or self.client.parse_position_side(pos)
            if p_size > 0:
                active_symbols.add(p_sym)
                if p_sym == clean_sym:
                    return False, (
                        f"Active position already exists for {clean_sym} "
                        f"({p_side}, position_size={p_size}; requested {target_pos_side})."
                    ), signal

        for oo in open_orders:
            if not oo.get("reduce_only"):
                o_sym = normalize_symbol(oo.get("symbol", ""))
                active_symbols.add(o_sym)
                if o_sym == clean_sym:
                    return False, (
                        f"Pending non-reduce-only {oo.get('order_type')} entry order already open for {clean_sym} "
                        f"(order_id={oo.get('order_id')})."
                    ), signal

        for res in trade_db.list_active_reservations():
            active_symbols.add(normalize_symbol(res.get("symbol", "")))
            if normalize_symbol(res.get("symbol", "")) == clean_sym:
                return False, f"Concurrent reservation lock already active for {clean_sym}.", signal

        if len(active_symbols) >= int(config.MAX_OPEN_POSITIONS):
            return False, (
                f"Max concurrent exposure cap reached ({len(active_symbols)}/{config.MAX_OPEN_POSITIONS}: "
                f"{sorted(active_symbols)})."
            ), signal

        # 7. Calculate execution quantity from stop distance and permitted equity loss (Priority 5)
        sizing = self.client.calculate_quantity_from_risk(
            symbol=pair,
            entry_price=entry_ref_price,
            stop_loss=sl,
            equity_usdt=equity_usdt,
            available_usdt=available_usdt,
            risk_pct=config.RISK_PER_TRADE_PCT,
            leverage=effective_leverage,
            entry_order_type=order_type,
        )
        qty = float(sizing.get("qty") or 0)
        if qty <= 0:
            return False, f"Risk-based sizing rejected {pair}: {sizing.get('reason')}", signal

        self.record_api_success()
        signal["quantity"] = qty
        signal["risk_usdt"] = round(float(sizing.get("risk_usdt") or 0), 6)
        signal["equity_usdt"] = round(equity_usdt, 4)
        signal["maker_fee_rate"] = sizing.get("maker_fee_rate")
        signal["taker_fee_rate"] = sizing.get("taker_fee_rate")
        signal["margin_inr"] = round(
            float(sizing.get("required_margin_usdt") or 0) * float(config.INR_TO_USDT_RATE), 2
        )

        return True, "Approved", signal
