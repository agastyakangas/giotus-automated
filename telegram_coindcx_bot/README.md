# 🤖 24/7 Telegram to CoinDCX Automated Trading Bot

An institutional-grade automated crypto trading bot that listens to trading calls on any Telegram channel, parses signals, validates strict risk parameters, and executes orders automatically on **CoinDCX** (Futures & Spot) with bracket **Take-Profit (TP)** and **Stop-Loss (SL)**.

Designed to run **24/7 for free** using **GitHub Actions**, Docker, or your local machine.

---

## 🏗️ Architecture & Pipeline

```mermaid
flowchart LR
    A["Telegram Channel\n(VIP or Public)"] --> B["Telegram Listener\n(User Mode / Bot Mode)"]
    B --> C["Signal Parser\n(NLP & Regex)"]
    C --> D["Risk Manager\n(Leverage, Margin, Slippage)"]
    D --> E["CoinDCX API\n(Futures / Spot)"]
    E --> F["Bracket TP / SL\nOrder Placement"]
    F --> G["SQLite Persistence\n(trades.db)"]
    F --> H["Telegram Alerts\n(Instant Push Notifications)"]
```

---

## 🌟 Key Features

1. **Dual Telegram Listening Modes**:
   - **User Mode (Telethon)**: Allows you to listen to **ANY** third-party VIP, paid, or private trading signal channel that you join with your personal Telegram account (no bot admin rights required).
   - **Bot Mode (Telegram Bot API)**: For channels/groups where your custom bot is added as an admin.
2. **Universal Signal Parser**:
   - Parses diverse signal formats (VIP channels, Cornix format, CMP market orders, limit orders, TP1-TP5 ladders, Stop-Loss, leverage).
   - Automatically rejects marketing spam, "target achieved" recaps, and normal chat chatter.
3. **Strict Risk Controls**:
   - Fixed Margin per trade (Default: ₹100 INR, customizable).
   - Hard Leverage Cap (Default: max 10x, never exceeded).
   - Anti-FOMO Slippage Filter (skips trades if price has moved too far past the entry).
   - Sanity checks (verifies TP is above and SL is below entry for Longs, and vice versa for Shorts).
   - Duplicate prevention (never places multiple simultaneous orders on the same coin).
4. **24/7 Automated GitHub Actions Engine**:
   - Runs continuously on GitHub's cloud runners.
   - Auto-chaining mechanism: runs for 5.5 hours, then triggers the next cycle seamlessly before timeout.
   - Built-in cron watchdog (`0 */5 * * *`) ensures it never stays stopped.
5. **Instant Telegram Alerts**:
   - Sends real-time notifications to your phone whenever an order is executed, rejected, or updated.

---

## 📁 Project Directory Structure

```
trading bot/
├── .github/
│   └── workflows/
│       └── telegram_trading_bot.yml   # 24/7 GitHub Actions workflow
├── telegram_coindcx_bot/
│   ├── config.py                      # Centralized configuration & environment loader
│   ├── signal_parser.py               # Universal crypto signal regex & NLP parser
│   ├── coindcx_client.py              # CoinDCX API client (Spot & Futures)
│   ├── risk_manager.py                # Margin sizing, leverage cap & slippage filter
│   ├── trade_db.py                    # SQLite persistence & duplicate message tracker
│   ├── telegram_listener.py           # Real-time message listener & alert dispatcher
│   ├── bot_runner.py                  # Master bot execution loop
│   ├── generate_session.py            # Generates headless Telegram StringSession
│   ├── test_signal_parser.py          # Unit test suite for signal parsing
│   ├── test_coindcx.py                # CoinDCX credential & balance connectivity test
│   ├── simulate_signal.py             # Paper-trading end-to-end signal simulator
│   └── .env.example                   # Environment configuration template
├── requirements.txt                   # Project dependencies
└── README.md                          # Quick start documentation
```

---

## 🚀 Quick Start Guide

### Step 1: Install Dependencies
```bash
pip install -r requirements.txt
```

### Step 2: Configure Environment Variables
Copy `.env.example` to `.env`:
```bash
copy telegram_coindcx_bot\.env.example telegram_coindcx_bot\.env
```

Open `.env` and fill in your credentials:
1. **CoinDCX Keys**:
   - `COINDCX_API_KEY`
   - `COINDCX_API_SECRET`
   - Set `LIVE=false` first for paper simulation, then `LIVE=true` when ready.
2. **Telegram Credentials**:
   - If listening to a private/VIP channel with your account:
     - Visit [https://my.telegram.org](https://my.telegram.org) -> API development tools.
     - Copy `api_id` -> `TELEGRAM_API_ID`
     - Copy `api_hash` -> `TELEGRAM_API_HASH`
     - `TELEGRAM_CHANNEL` = `@your_channel` or channel invite link / numeric ID.
   - If using Bot Mode:
     - Get token from `@BotFather` -> `TELEGRAM_BOT_TOKEN`.
   - For real-time alerts to your phone:
     - Enter your numeric Telegram User ID in `NOTIFICATION_CHAT_ID` (obtain it by sending a message to `@userinfobot`).

---

## 🧪 Testing Locally

### 1. Test Signal Parsing
```bash
python telegram_coindcx_bot/test_signal_parser.py
```
*Validates that all sample trading signals are parsed with 100% accuracy and spam is filtered.*

### 2. Test CoinDCX Connectivity
```bash
python telegram_coindcx_bot/test_coindcx.py
```
*Fetches live market prices and tests your CoinDCX API keys and wallet balances.*

### 3. Run Simulated Paper Trading
```bash
python telegram_coindcx_bot/simulate_signal.py
```
*Tests the full pipeline (Parsing -> Risk Checks -> Paper Order Placement -> TP/SL setting -> SQLite Logging).*

---

## ⚡ 24/7 Automation on GitHub Actions

To run this bot 24/7 in the cloud using your GitHub account without keeping your computer on:

### 1. Generate Headless Telegram StringSession
Run this once on your computer:
```bash
python telegram_coindcx_bot/generate_session.py
```
Follow the prompt to log in with your phone and Telegram OTP. Copy the generated `TELEGRAM_SESSION_STRING`.

### 2. Add GitHub Repository Secrets
On your GitHub repository:
1. Go to **Settings** -> **Secrets and variables** -> **Actions** -> **New repository secret**.
2. Add the following secrets:
   - `COINDCX_API_KEY`: Your CoinDCX API Key
   - `COINDCX_API_SECRET`: Your CoinDCX Secret Key
   - `LIVE`: `false` (for test mode) or `true` (for live trading)
   - `TELEGRAM_MODE`: `user`
   - `TELEGRAM_API_ID`: Your Telegram API ID
   - `TELEGRAM_API_HASH`: Your Telegram API Hash
   - `TELEGRAM_SESSION_STRING`: The string generated in Step 1
   - `TELEGRAM_CHANNEL`: `@your_channel_username` or channel ID
   - `TELEGRAM_BOT_TOKEN`: Your Telegram Bot Token (for alert messages)
   - `NOTIFICATION_CHAT_ID`: Your Telegram Chat ID

### 3. Grant Workflow Permissions
1. In your GitHub repository, go to **Settings** -> **Actions** -> **General**.
2. Scroll to **Workflow permissions**.
3. Select **Read and write permissions**.
4. Check **Allow GitHub Actions to create and approve pull requests**.
5. Click **Save**.

### 4. Start the Bot
1. Go to the **Actions** tab on your GitHub repository.
2. Select **24-7 Telegram CoinDCX Trading Bot** on the left.
3. Click **Run workflow** -> Select `main` branch -> **Run workflow**.

The workflow will start listening immediately. It will execute continuously for 5.5 hours, and then trigger the next cycle automatically, providing true **24/7 continuous operation**!
