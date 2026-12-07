# CoinDCX Expert Picks Trade Bot & Analytics

An automated trading and performance tracking system for CoinDCX **Expert Picks** (MarketWind).

---

## 🛡️ Core Rules Enforced

1. **Fixed Margin**: Exactly **₹100 INR** per trade.
2. **Strict Leverage Cap**: **Capped at <= 10x max** (if an expert recommends 20x or 50x, the bot automatically limits it to 10x).
3. **Automated Risk Brackets**: Automatically attaches Take-Profit (TP) and Stop-Loss (SL) to the CoinDCX position.
4. **Persistent SQLite Database**: Stores all executed calls, expert names, entry/exit prices, timestamps, and realized PnL.
5. **7-Day Rolling Analytics**: Generates win rates, accuracy %, net profits, and performance rankings per expert over any 7-day window.

---

## 🚀 How to Execute a Trade from an Expert Pick

Whenever you open CoinDCX and see an Expert Pick in the Home tab:

### Option 1: Interactive Prompt (Easiest)
Run:
```bash
python expert_bot/execute_signal.py
```
It will guide you with prompts:
- Expert Name (default: `MarketWind`)
- Symbol (e.g. `SOL`, `BTC`, `ETH`)
- Direction (`BUY` or `SELL`)
- Take-Profit price (TP)
- Stop-Loss price (SL)
- Leverage (press Enter for default `10x`)

---

### Option 2: 1-Line Command
```bash
python expert_bot/execute_signal.py --expert "MarketWind" --symbol SOL --side BUY --tp 108.5 --sl 104.0
```

---

## 📊 Viewing 7-Day Performance & Accuracy

To see the accuracy, win rate, and total profit/loss of each expert over the last 7 days:
```bash
python expert_bot/analytics.py
```

It outputs a clean leaderboard:
```text
================================================================================
 [REPORT] 7-DAY EXPERT CALLS ACCURACY & PERFORMANCE REPORT
================================================================================
Expert Name      | Calls  | Wins  | Loss  | Active | Accuracy  | Net PnL (INR) | Avg ROI
--------------------------------------------------------------------------------
MarketWind       | 8      | 6     | 2     | 0      | 75.0%     | INR +340.50   | +14.2%
AlphaTrader      | 4      | 3     | 1     | 0      | 75.0%     | INR +180.20   | +11.8%
--------------------------------------------------------------------------------
OVERALL TOTALS   | 12     | 9     | 3     | --     | 75.0%     | INR +520.70
================================================================================
```

---

## 🔄 Tracking Active Trades

To check if active trades hit their Take-Profit or Stop-Loss, run:
```bash
python expert_bot/monitor.py
```
This updates the database automatically with final exit prices and profit/loss.
