# 🤖 24/7 Telegram to CoinSwitch Automated Trading Bot

An institutional-grade automated crypto trading bot that listens to trading calls from **Telegram** (`@giottusprimesignals`), parses signals, validates strict risk parameters, and executes orders automatically on **CoinSwitch PRO** (Futures & Spot) with bracket **Take-Profit (TP)** and **Stop-Loss (SL)**.

Designed to run **24/7 completely free on GitHub Actions** without needing any VPS or keeping your home computer on.

---

## 🏗️ Architecture & Pipeline

```mermaid
flowchart LR
    A["Telegram Channel\n(@giottusprimesignals)"] --> B["Telegram Listener\n(Telethon User Mode)"]
    B --> C["Signal Parser\n(NLP & Regex)"]
    C --> D["Risk Manager\n(Leverage, Margin, Slippage)"]
    D --> E["CoinSwitch PRO API\n(Ed25519 Auth)"]
    E --> F["Futures / Spot Order\nExecution"]
    F --> G["SQLite Persistence\n(trades.db)"]
    F --> H["Telegram Alerts\n(Instant Notifications)"]
```

---

## 🌟 Key Features

1. **CoinSwitch PRO Integration**:
   - Uses Ed25519 cryptographic signatures.
   - Supports Perpetual Futures and Spot trading across USDT and INR pairs.
   - **No IP Binding Obstacles**: Works directly from GitHub Actions cloud servers without requiring a dedicated VPS.
2. **Universal Signal Parser**:
   - Handles VIP signals, Cornix formats, CMP market entries, multiple TP targets, and Stop-Loss.
   - Filters out promotional spam and "target achieved" announcements.
3. **Strict Risk Controls**:
   - Fixed Margin per trade (Default: ₹100 INR).
   - Leverage Cap (Default: max 10x).
   - Anti-FOMO Slippage Filter.
4. **24/7 GitHub Actions Cloud Runner**:
   - Runs in continuous 5.5-hour sessions on GitHub Actions.
   - Auto-chains the next cycle seamlessly.
   - Scheduled watchdog cron (`0 */5 * * *`) ensures the bot never stops.

---

## 📁 Repository Structure

```
trading bot/
├── .github/
│   └── workflows/
│       └── telegram_trading_bot.yml   # 24/7 GitHub Actions runner
├── telegram_coindcx_bot/
│   ├── config.py                      # Bot configuration
│   ├── coinswitch_client.py           # CoinSwitch PRO API client (Ed25519)
│   ├── coindcx_client.py              # CoinDCX client (alternative exchange)
│   ├── signal_parser.py               # Crypto signal parser
│   ├── risk_manager.py                # Margin & leverage risk controls
│   ├── trade_db.py                    # SQLite database & duplicate prevention
│   ├── telegram_listener.py           # Real-time Telegram listener
│   ├── bot_runner.py                  # Master bot execution loop
│   ├── generate_session.py            # Generates headless Telegram StringSession
│   ├── test_coinswitch.py             # CoinSwitch credentials & balance test
│   ├── test_signal_parser.py          # Signal parser test suite
│   ├── simulate_signal.py             # End-to-end dry-run paper trading simulator
│   └── .env.example                   # Configuration template
├── requirements.txt                   # Dependencies
└── README.md                          # Documentation
```

---

## ⚡ 24/7 Automation on GitHub Actions (No VPS Required)

### 1. Generate Headless Telegram StringSession
Run this once on your local computer:
```bash
python telegram_coindcx_bot/generate_session.py
```
Log in with your phone and Telegram OTP. Copy the generated `TELEGRAM_SESSION_STRING`.

### 2. Configure GitHub Secrets
On your GitHub repository ([github.com/agastyakangas/trading-bot](https://github.com/agastyakangas/trading-bot)):
1. Navigate to **Settings** ➔ **Secrets and variables** ➔ **Actions** ➔ **New repository secret**.
2. Add:
   - `EXCHANGE`: `coinswitch`
   - `COINSWITCH_API_KEY`: *(Your CoinSwitch PRO API Key)*
   - `COINSWITCH_SECRET_KEY`: *(Your CoinSwitch PRO Secret Key)*
   - `LIVE`: `false` (for paper test) or `true` (for real orders)
   - `MARKET_TYPE`: `futures`
   - `TELEGRAM_MODE`: `user`
   - `TELEGRAM_API_ID`: *(From my.telegram.org)*
   - `TELEGRAM_API_HASH`: *(From my.telegram.org)*
   - `TELEGRAM_SESSION_STRING`: *(From Step 1)*
   - `TELEGRAM_CHANNEL`: `@giottusprimesignals`
   - `DEFAULT_MARGIN_INR`: `100`
   - `MAX_LEVERAGE`: `10`
   - `NOTIFICATION_CHAT_ID`: *(Your numeric chat ID from @userinfobot)*

### 3. Grant Workflow Permissions
1. In your GitHub repository, go to **Settings** ➔ **Actions** ➔ **General**.
2. Under **Workflow permissions**, select **Read and write permissions**.
3. Check **Allow GitHub Actions to create and approve pull requests**.
4. Click **Save**.

### 4. Start the Bot
1. Go to the **Actions** tab on your GitHub repository.
2. Select **24-7 Telegram CoinSwitch Trading Bot**.
3. Click **Run workflow** ➔ Select branch `main` ➔ **Run workflow**.
