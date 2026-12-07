# telegram_coindcx_bot/test_coindcx.py
"""Test CoinDCX API Connectivity, Account Balances, and Ticker Prices."""

import os
import sys

# Ensure UTF-8 output on Windows
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

sys.path.insert(0, os.path.dirname(__file__))

import config
from coindcx_client import CoinDCXClient

def test_connectivity():
    print("\n" + "=" * 60)
    print(" 🔍 COINDCX API CREDENTIALS & CONNECTIVITY TEST")
    print("=" * 60)

    print(f"API_KEY configured: {'✅ Yes' if config.API_KEY else '❌ Missing'}")
    print(f"API_SECRET configured: {'✅ Yes' if config.API_SECRET else '❌ Missing'}")
    print(f"Trading Mode: {'🔴 LIVE TRADING' if config.LIVE else '🟡 PAPER TRADING (Sandbox)'}")

    client = CoinDCXClient(sandbox=not config.LIVE)

    # 1. Test Public Ticker
    print("\n1. Testing Public Market Data...")
    for sym in ["B-SOL_USDT", "B-BTC_USDT", "B-ETH_USDT"]:
        try:
            ticker = client.fetch_ticker(sym)
            print(f"   • {sym}: ${ticker['last']:,.2f} USDT")
        except Exception as e:
            print(f"   • {sym}: Error ({e})")

    # 2. Test Private Balances if API keys provided
    if config.API_KEY and config.API_SECRET:
        print("\n2. Testing Authenticated Private Endpoints...")
        try:
            wallets = client.get_futures_wallets()
            print("   • Futures Wallets:")
            for w in wallets:
                curr = w.get("currency_short_name")
                bal = w.get("balance", 0)
                locked = w.get("locked_balance", 0)
                print(f"     - {curr}: Balance = {bal} (Locked: {locked})")
        except Exception as e:
            print(f"   ❌ Private Futures Auth Failed: {e}")
    else:
        print("\n2. Authenticated Endpoints: Skipped (no API keys provided in .env yet).")

    print("\n" + "=" * 60)
    print(" Connectivity check finished.")
    print("=" * 60 + "\n")

if __name__ == "__main__":
    test_connectivity()
