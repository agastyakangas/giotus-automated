# telegram_coindcx_bot/bot_runner.py
"""Master Orchestrator for Telegram Automated Trading Bot.
Supports CoinSwitch PRO & CoinDCX.
Listens to Telegram -> Parses Signal -> Validates Risk -> Places Order -> Sets TP/SL -> Logs to SQLite -> Sends Telegram Alert.
"""

import os
import sys
import time
import asyncio
from typing import Optional

# Ensure local imports work properly
sys.path.insert(0, os.path.dirname(__file__))

import config
import trade_db
from signal_parser import SignalParser
from risk_manager import RiskManager
from telegram_listener import TelegramListener, TelegramAlertManager

if config.EXCHANGE == "coinswitch":
    from coinswitch_client import CoinSwitchClient as ExchangeClient
else:
    from coindcx_client import CoinDCXClient as ExchangeClient


class TradingBotCoordinator:
    """Coordinates signal parsing, risk checking, execution, and reporting."""

    def __init__(self):
        trade_db.init_db()
        self.client = ExchangeClient(sandbox=not config.LIVE)
        self.risk_manager = RiskManager(self.client)
        self.listener = TelegramListener(on_message_callback=self.process_incoming_message)

    async def process_incoming_message(self, text: str, channel: str, message_id: Optional[int]):
        """Callback invoked when a new Telegram message arrives."""
        # 1. Deduplication Check
        if trade_db.is_message_already_processed(channel, text):
            print(f"[Duplicate Filter] Message from {channel} already processed. Skipping.")
            return

        trade_db.mark_message_processed(channel, text)

        # 2. Parse Signal
        parsed = SignalParser.parse(text)
        if not parsed["is_valid"]:
            print(f"[Signal Parser Ignored] {parsed['reason']}")
            return

        parsed["telegram_msg_id"] = str(message_id)
        pair = parsed["pair"]
        side = parsed["side"].upper()

        print("\n" + "=" * 65)
        print(f"🎯 VALID TRADING SIGNAL DETECTED FROM {channel.upper()}")
        print(f"   Coin/Pair: {pair} | Side: {side}")
        print(f"   Entry: {parsed.get('entry_price') or 'CMP'} | TP: {parsed.get('primary_tp')} | SL: {parsed.get('stop_loss')}")
        print(f"   Leverage Requested: {parsed.get('leverage') or 'Default'}")
        print("=" * 65)

        # 3. Risk Management & Validation
        is_approved, reason, validated = self.risk_manager.validate_and_adjust_signal(parsed)
        if not is_approved:
            print(f"❌ [Risk Check Rejected] {reason}")
            trade_db.record_trade({
                "telegram_msg_id": message_id,
                "pair": pair,
                "side": side,
                "entry_price": parsed.get("entry_price"),
                "primary_tp": parsed.get("primary_tp"),
                "stop_loss": parsed.get("stop_loss"),
                "leverage": parsed.get("leverage"),
                "margin_inr": config.DEFAULT_MARGIN_INR,
                "quantity": 0,
                "order_id": None,
                "status": "REJECTED",
                "reject_reason": reason,
                "raw_text": text
            })
            TelegramAlertManager.send_alert(
                f"⚠️ *Signal Skipped for {pair}*\n"
                f"*Side*: {side}\n"
                f"*Reason*: {reason}"
            )
            return

        # 4. Execute Order on Exchange (CoinSwitch or CoinDCX)
        qty = validated["quantity"]
        leverage = validated["leverage"]
        tp_price = validated.get("primary_tp")
        tp2_price = validated.get("take_profit_2")
        sl_price = validated.get("stop_loss")

        print(f"⚡ [Order Execution] Submitting {side} order for {qty} {pair} at {leverage}x leverage on {config.EXCHANGE.upper()}...")
        try:
            if config.MARKET_TYPE == "futures":
                order_res = self.client.create_futures_order(
                    symbol=pair,
                    side=side.lower(),
                    quantity=qty,
                    leverage=leverage,
                    order_type="MARKET"
                )
            else:
                order_res = self.client.create_spot_order(
                    symbol=pair,
                    side=side.lower(),
                    quantity=qty,
                    order_type="market"
                )

            order_id = order_res.get("order_id") or order_res.get("id") or str(order_res)
            print(f"✅ [Order Success] {config.EXCHANGE.upper()} Order ID: {order_id}")

            # 5. Place Live Take-Profit & Stop-Loss Orders (Strategy 1: 50/50 Multi-Target Ladder)
            exit_info = {"sl_order_id": None, "tp1_order_id": None, "tp2_order_id": None, "errors": []}
            if config.MARKET_TYPE == "futures" and hasattr(self.client, "place_futures_exit_orders"):
                exit_info = self.client.place_futures_exit_orders(
                    symbol=pair,
                    entry_side=side,
                    quantity=qty,
                    tp1_price=tp_price,
                    tp2_price=tp2_price,
                    sl_price=sl_price,
                )
                print(
                    f"🛡️ [Exit Orders] SL={exit_info.get('sl_order_id')} | "
                    f"TP1={exit_info.get('tp1_order_id')} | TP2={exit_info.get('tp2_order_id')}"
                )
                if exit_info.get("errors"):
                    print(f"⚠️ [Exit Order Warnings] {exit_info['errors']}")

            # 6. Record in SQLite Database
            trade_db.record_trade({
                "telegram_msg_id": message_id,
                "pair": pair,
                "side": side,
                "entry_price": validated.get("execution_price"),
                "primary_tp": tp_price,
                "take_profit_2": tp2_price,
                "stop_loss": sl_price,
                "leverage": leverage,
                "margin_inr": validated["margin_inr"],
                "quantity": qty,
                "order_id": str(order_id),
                "status": "EXECUTED",
                "strategy": "50/50 Split (TP1 & TP2 + Breakeven)" if tp2_price else "Single TP",
                "reject_reason": None,
                "raw_text": text
            })

            # 7. Send Real-Time Telegram Alert
            mode_tag = "🔴 LIVE" if config.LIVE else "🟡 PAPER (SANDBOX)"
            tp2_line = f"\n• *Take-Profit 2 (50%)*: `{tp2_price}` (Runner)" if tp2_price else ""
            tp1_label = "• *Take-Profit 1 (50%)*" if tp2_price else "• *Take-Profit*"
            TelegramAlertManager.send_alert(
                f"🚀 *TRADE EXECUTED ON {config.EXCHANGE.upper()} ({mode_tag})*\n\n"
                f"• *Strategy*: `50/50 Multi-Target Split`\n"
                f"• *Pair*: `{pair}`\n"
                f"• *Side*: `{side}`\n"
                f"• *Entry Price*: ~`{validated.get('execution_price')} USDT`\n"
                f"• *Quantity*: `{qty}` (50% TP1 / 50% TP2)\n"
                f"• *Leverage*: `{leverage}x`\n"
                f"• *Margin*: `₹{validated['margin_inr']} {config.MARGIN_CURRENCY}`\n"
                f"{tp1_label}: `{tp_price or 'None'}` (Locks in Profit)"
                f"{tp2_line}\n"
                f"• *Stop-Loss*: `{sl_price or 'None'}` (Trails to Breakeven @ TP1)\n"
                f"• *Order ID*: `{order_id}`"
            )

        except Exception as e:
            print(f"❌ [Execution Error] Failed to place order on {config.EXCHANGE.upper()}: {e}")
            trade_db.record_trade({
                "telegram_msg_id": message_id,
                "pair": pair,
                "side": side,
                "entry_price": validated.get("execution_price"),
                "primary_tp": tp_price,
                "stop_loss": sl_price,
                "leverage": leverage,
                "margin_inr": validated["margin_inr"],
                "quantity": qty,
                "order_id": None,
                "status": "FAILED",
                "reject_reason": str(e),
                "raw_text": text
            })
            TelegramAlertManager.send_alert(
                f"❌ *Trade Execution Failed for {pair} on {config.EXCHANGE.upper()}*\n"
                f"*Error*: {e}"
            )

    async def run(self):
        """Start the bot listener."""
        print("\n" + "=" * 65)
        print(f"🤖 TELEGRAM TO {config.EXCHANGE.upper()} 24/7 AUTOMATED TRADING BOT")
        print(f"   Mode: {'🔴 LIVE TRADING' if config.LIVE else '🟡 PAPER TRADING (Safe Sandbox)'}")
        print(f"   Exchange: {config.EXCHANGE.upper()} ({config.MARKET_TYPE.upper()})")
        print(f"   Margin per Trade: ₹{config.DEFAULT_MARGIN_INR} {config.MARGIN_CURRENCY} (BTC: ₹{config.BTC_MARGIN_INR} {config.MARGIN_CURRENCY})")
        print(f"   Max Concurrent Positions: {config.MAX_OPEN_POSITIONS} | Max Leverage: {config.MAX_LEVERAGE}x")
        print(f"   Telegram Listener: {config.TELEGRAM_MODE.upper()} MODE")
        print("=" * 65 + "\n")

        # Duration-limited execution for GitHub Actions runners
        if config.RUN_DURATION_MINUTES > 0:
            print(f"[Timer] Bot will run for {config.RUN_DURATION_MINUTES} minutes before scheduled auto-handoff.")
            try:
                await asyncio.wait_for(
                    self.listener.start_listening(),
                    timeout=config.RUN_DURATION_MINUTES * 60
                )
            except asyncio.TimeoutError:
                print("[Timer] Duration reached. Initiating graceful shutdown for next cycle...")
            return

        await self.listener.start_listening()


def main():
    bot = TradingBotCoordinator()
    asyncio.run(bot.run())


if __name__ == "__main__":
    main()
