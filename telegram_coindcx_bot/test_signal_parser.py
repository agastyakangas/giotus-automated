# telegram_coindcx_bot/test_signal_parser.py
"""Unit tests for SignalParser across various Telegram signal formats."""

import sys
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from signal_parser import SignalParser

def test_signals():
    cases = [
        # Format 1: VIP style
        (
            """#SOL/USDT
Signal Type: Long 🟢
Leverage: Cross 10x
Entry: 152.5 - 154.0
Targets:
1) 157.0
2) 160.0
3) 165.0
Stoploss: 148.0""",
            True, "SOL", "B-SOL_USDT", "buy", 10, 148.0, 157.0
        ),
        # Format 2: Short form with CMP
        (
            """BTC/USDT SHORT 🔴
Leverage: 15x
Entry: CMP
TP1: 88500
TP2: 87000
SL: 92000""",
            True, "BTC", "B-BTC_USDT", "sell", 15, 92000.0, 88500.0
        ),
        # Format 3: Cornix / Binance Killer style
        (
            """Coin: #ETH/USDT
Direction: BUY / LONG
Entry Targets: 3100, 3150
Take-Profit Targets:
1) 3250
2) 3400
Stop Targets:
1) 2980""",
            True, "ETH", "B-ETH_USDT", "buy", None, 2980.0, 3250.0
        ),
        # Format 4: Quick inline message
        (
            """BUY SOL CMP 153.2
TP 160
SL 149""",
            True, "SOL", "B-SOL_USDT", "buy", None, 149.0, 160.0
        ),
        # Format 5: Spam / Recap message (must be rejected!)
        (
            """Target 1 achieved! +45% profit booked 🚀🔥
VIP accuracy this week is 94%!
Join VIP now with 20% discount.""",
            False, None, None, None, None, None, None
        ),
        # Format 6: General chat message (must be rejected!)
        (
            """Guys is BTC going to dump or pump today? What do you think?""",
            False, None, None, None, None, None, None
        )
    ]

    all_passed = True
    print("\n================ TESTING SIGNAL PARSER ================")
    for i, (msg, exp_valid, exp_coin, exp_pair, exp_side, exp_lev, exp_sl, exp_tp) in enumerate(cases, 1):
        res = SignalParser.parse(msg)
        is_ok = res["is_valid"] == exp_valid
        if exp_valid:
            is_ok = is_ok and (res.get("coin") == exp_coin) and (res.get("side") == exp_side)
        
        status = "✅ PASS" if is_ok else "❌ FAIL"
        if not is_ok:
            all_passed = False
        print(f"Test {i}: {status} | Valid: {res['is_valid']} | Coin: {res.get('coin')} | Side: {res.get('side')} | TP1: {res.get('primary_tp')} | SL: {res.get('stop_loss')}")
        if not is_ok:
            print(f"   Expected: valid={exp_valid}, coin={exp_coin}, side={exp_side}")
            print(f"   Got: {res}")

    print("=======================================================")
    if all_passed:
        print("🎉 ALL TEST CASES PASSED SUCCESSFULLY!\n")
    else:
        print("⚠️ SOME TESTS FAILED!\n")
        exit(1)

if __name__ == "__main__":
    test_signals()
