# expert_bot/execute_signal.py
"""Interactive CLI and Command Runner to place trades directly from Expert Calls.
Usage:
  1. Interactive mode (prompts for details):
     python expert_bot/execute_signal.py

  2. Direct command mode:
     python expert_bot/execute_signal.py --expert "MarketWind" --symbol SOL --side BUY --tp 108.5 --sl 104.0
"""

import argparse
import sys
from executor import execute_expert_call


def interactive_mode():
    print("\n" + "=" * 60)
    print(" 🎯 COINDCX EXPERT PICKS 1-CLICK TRADE EXECUTOR")
    print(" Enforcing: Margin = ₹100 INR | Leverage <= 10x")
    print("=" * 60)

    expert = input("Enter Expert Name (default: MarketWind): ").strip() or "MarketWind"
    symbol = input("Enter Crypto Symbol (e.g., SOL, BTC, ETH): ").strip()
    if not symbol:
        print("Error: Symbol cannot be empty.")
        return

    side = input("Enter Direction [BUY (Long) / SELL (Short)]: ").strip().upper()
    if side not in ["BUY", "SELL", "LONG", "SHORT"]:
        print("Error: Direction must be BUY or SELL.")
        return

    tp_str = input("Enter Take Profit (TP) price (optional, press Enter to skip): ").strip()
    tp = float(tp_str) if tp_str else None

    sl_str = input("Enter Stop Loss (SL) price (optional, press Enter to skip): ").strip()
    sl = float(sl_str) if sl_str else None

    lev_str = input("Enter Leverage (default: 10, max capped at 10): ").strip()
    lev = int(lev_str) if lev_str else 10

    notes = input("Enter any notes/strategy tags (optional): ").strip() or None

    execute_expert_call(
        expert_name=expert,
        symbol=symbol,
        side=side,
        tp_price=tp,
        sl_price=sl,
        leverage=lev,
        notes=notes
    )


def main():
    parser = argparse.ArgumentParser(description="CoinDCX Expert Picks Trade Executor")
    parser.add_argument("--expert", type=str, default="MarketWind", help="Name of expert/analyst")
    parser.add_argument("--symbol", type=str, help="Coin symbol (e.g. SOL, BTC)")
    parser.add_argument("--side", type=str, choices=["BUY", "SELL", "buy", "sell", "LONG", "SHORT", "long", "short"], help="Direction")
    parser.add_argument("--entry", type=float, default=None, help="Entry price (optional, defaults to market price)")
    parser.add_argument("--tp", type=float, default=None, help="Take-Profit price")
    parser.add_argument("--sl", type=float, default=None, help="Stop-Loss price")
    parser.add_argument("--leverage", type=int, default=10, help="Leverage (capped at 10x max)")
    parser.add_argument("--notes", type=str, default=None, help="Strategy / notes")

    args = parser.parse_args()

    if not args.symbol or not args.side:
        interactive_mode()
    else:
        execute_expert_call(
            expert_name=args.expert,
            symbol=args.symbol,
            side=args.side,
            entry_price=args.entry,
            tp_price=args.tp,
            sl_price=args.sl,
            leverage=args.leverage,
            notes=args.notes
        )

if __name__ == "__main__":
    main()
