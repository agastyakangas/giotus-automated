# telegram_coindcx_bot/simulate_signal.py
"""Simulate Telegram Signal Execution.
Allows testing signal parsing, risk checking, and CoinDCX paper execution without waiting for live Telegram messages.
"""

import os
import sys
import asyncio

# Ensure UTF-8 output on Windows
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

sys.path.insert(0, os.path.dirname(__file__))

from bot_runner import TradingBotCoordinator
import trade_db

SAMPLE_MESSAGES = [
    """New Scalp Alert🔔
Long:XAG/USDT - scalp
Entry : 43.50 to 43.90
Take profit 1 - 44.50
Take profit 2 - 45.20
Stop loss : 42.80
Lev : 10x"""
]

async def run_simulation():
    bot = TradingBotCoordinator()
    print("\n" + "=" * 65)
    print("🧪 RUNNING TELEGRAM SIGNAL SIMULATION SUITE")
    print("=" * 65)

    for i, msg in enumerate(SAMPLE_MESSAGES, 1):
        print(f"\n--- Simulation Case {i} ---")
        print(f"Incoming Telegram Message:\n{msg}\n")
        await bot.process_incoming_message(msg, channel="VIP_Crypto_Signals", message_id=1000 + i)
        await asyncio.sleep(0.5)

    print("\n" + "=" * 65)
    print("📊 RECENT TRADES IN DATABASE:")
    print("=" * 65)
    trades = trade_db.get_recent_trades(limit=5)
    for t in trades:
        print(f"ID #{t['id']} | Pair: {t['pair']} | Side: {t['side']} | Status: {t['status']} | OrderID: {t['order_id']} | Reason: {t['reject_reason']}")
    print("=" * 65 + "\n")

if __name__ == "__main__":
    asyncio.run(run_simulation())
