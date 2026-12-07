# telegram_coindcx_bot/test_coinswitch.py
"""Test CoinSwitch PRO API Connectivity, Balances, and Ticker Prices."""

import os
import sys

# Ensure UTF-8 output on Windows
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

sys.path.insert(0, os.path.dirname(__file__))

import config
from coinswitch_client import CoinSwitchClient

def test_connectivity():
    print("\n" + "=" * 60)
    print(" 🔍 COINSWITCH PRO API CREDENTIALS & CONNECTIVITY TEST")
    print("=" * 60)

    print(f"COINSWITCH_API_KEY configured: {'✅ Yes' if config.COINSWITCH_API_KEY else '❌ Missing'}")
    print(f"COINSWITCH_SECRET_KEY configured: {'✅ Yes' if config.COINSWITCH_SECRET_KEY else '❌ Missing'}")
    print(f"Trading Mode: {'🔴 LIVE TRADING' if config.LIVE else '🟡 PAPER TRADING (Sandbox)'}")
    print(f"Target Channel: {config.TELEGRAM_CHANNEL}")

    client = CoinSwitchClient(sandbox=not config.LIVE)

    # 1. Test Public Market Tickers
    print("\n1. Testing Public Market Data...")
    for sym in ["SOL/USDT", "BTC/USDT", "ETH/USDT"]:
        try:
            ticker = client.fetch_ticker(sym)
            print(f"   • {sym}: ${ticker['last']:,.2f} USDT")
        except Exception as e:
            print(f"   • {sym}: Error ({e})")

    # 2. Test Private Balances if API keys provided
    if config.COINSWITCH_API_KEY and config.COINSWITCH_SECRET_KEY:
        print("\n2. Testing Authenticated Portfolio Endpoint...")
        try:
            portfolio = client.get_portfolio()
            print("   • Portfolio Response:")
            print(f"     {portfolio}")
        except Exception as e:
            print(f"   ❌ Private Portfolio Auth Failed: {e}")
    else:
        print("\n2. Authenticated Endpoints: Skipped (no CoinSwitch API keys configured in .env yet).")

    print("\n" + "=" * 60)
    print(" Connectivity check finished.")
    print("=" * 60 + "\n")

if __name__ == "__main__":
    test_connectivity()
