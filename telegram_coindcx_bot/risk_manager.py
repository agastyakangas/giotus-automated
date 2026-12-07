# telegram_coindcx_bot/risk_manager.py
"""Risk Manager for Telegram Crypto Calls.
Enforces leverage caps, margin limits, position count, slippage controls, and trade direction sanity.
"""

from typing import Dict, Any, Tuple, Optional
from decimal import Decimal
import config


class RiskManager:
    """Evaluates trades against pre-configured risk parameters before execution."""

    def __init__(self, client: Any):
        self.client = client

    def validate_and_adjust_signal(self, signal: Dict[str, Any]) -> Tuple[bool, str, Dict[str, Any]]:
        """Validate signal and adjust parameters (leverage, margin, entry) for safe execution.
        Returns:
            (is_approved, rejection_reason, adjusted_signal_dict)
        """
        pair = signal.get("pair")
        side = signal.get("side", "").lower()

        # 1. Fetch live market price
        try:
            ticker = self.client.fetch_ticker(pair)
            current_price = ticker["last"]
        except Exception as e:
            return False, f"Could not fetch current market price for {pair}: {e}", signal

        # 2. Leverage capping
        raw_leverage = signal.get("leverage") or config.DEFAULT_LEVERAGE
        effective_leverage = min(int(raw_leverage), config.MAX_LEVERAGE)
        if effective_leverage < 1:
            effective_leverage = 1
        signal["leverage"] = effective_leverage

        # 3. Entry price & Slippage validation
        entry_targets = signal.get("entry_targets", [])
        if entry_targets:
            # If explicit range given [min, max]
            min_entry = min(entry_targets)
            max_entry = max(entry_targets)

            # Check if current price is too far away from signal entry (slippage check)
            if side == "buy":
                # For Long, buying way above max entry is bad FOMO
                slippage_pct = ((current_price - max_entry) / max_entry) * 100
                if slippage_pct > config.MAX_SLIPPAGE_PCT:
                    return False, f"Current price ({current_price}) is {slippage_pct:.2f}% higher than entry range ({min_entry}-{max_entry}). Slippage limit exceeded.", signal
            elif side == "sell":
                # For Short, selling way below min entry is bad FOMO
                slippage_pct = ((min_entry - current_price) / min_entry) * 100
                if slippage_pct > config.MAX_SLIPPAGE_PCT:
                    return False, f"Current price ({current_price}) is {slippage_pct:.2f}% lower than entry range ({min_entry}-{max_entry}). Slippage limit exceeded.", signal
        else:
            signal["entry_price"] = current_price

        # 4. Take Profit & Stop Loss Directional Sanity Check
        tps = signal.get("take_profits", [])
        tp = tps[0] if tps else signal.get("primary_tp")
        tp2 = tps[1] if len(tps) > 1 else None
        sl = signal.get("stop_loss")

        signal["primary_tp"] = tp
        signal["take_profit_2"] = tp2

        if side == "buy":
            if tp and tp <= current_price:
                return False, f"Invalid TP for LONG: TP ({tp}) must be above current price ({current_price}).", signal
            if sl and sl >= current_price:
                return False, f"Invalid SL for LONG: SL ({sl}) must be below current price ({current_price}).", signal
        elif side == "sell":
            if tp and tp >= current_price:
                return False, f"Invalid TP for SHORT: TP ({tp}) must be below current price ({current_price}).", signal
            if sl and sl <= current_price:
                return False, f"Invalid SL for SHORT: SL ({sl}) must be above current price ({current_price}).", signal

        # 5. Check if an active position already exists for this pair on CoinDCX
        existing_pos = self.client.get_futures_position(pair, config.MARGIN_CURRENCY)
        if existing_pos and float(existing_pos.get("active_pos", 0)) != 0:
            return False, f"Active position already exists on CoinDCX for {pair} (size: {existing_pos.get('active_pos')}).", signal

        # 6. Calculate execution quantity
        margin_inr = config.DEFAULT_MARGIN_INR
        qty = self.client.calculate_quantity(pair, current_price, margin_inr, effective_leverage)
        signal["quantity"] = qty
        signal["margin_inr"] = float(margin_inr)
        signal["execution_price"] = current_price

        return True, "Approved", signal
