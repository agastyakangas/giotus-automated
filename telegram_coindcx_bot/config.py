# telegram_coindcx_bot/config.py
"""Centralized Configuration for Telegram to CoinSwitch Trading Bot."""

import os
from decimal import Decimal
from dotenv import load_dotenv

# Load .env file from project root or local folder
load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

# -----------------------------------------------------------------------------
# Exchange (CoinSwitch PRO) Settings
# -----------------------------------------------------------------------------
EXCHANGE = os.getenv("EXCHANGE", "coinswitch").lower()

# CoinSwitch Ed25519 Keys
COINSWITCH_API_KEY = os.getenv("COINSWITCH_API_KEY") or os.getenv("API_KEY", "")
COINSWITCH_SECRET_KEY = os.getenv("COINSWITCH_SECRET_KEY") or os.getenv("API_SECRET", "")

# CoinDCX fallback keys if ever toggled
COINDCX_API_KEY = os.getenv("COINDCX_API_KEY", "")
COINDCX_API_SECRET = os.getenv("COINDCX_API_SECRET", "")

LIVE = os.getenv("LIVE", "false").lower() == "true"
MARKET_TYPE = os.getenv("MARKET_TYPE", "futures").lower()  # "futures" or "spot"
MARGIN_CURRENCY = os.getenv("MARGIN_CURRENCY", "INR").upper()

# Risk, Order Execution & Sizing
ENTRY_ORDER_TYPE = os.getenv("ENTRY_ORDER_TYPE", "LIMIT").upper()       # Strict default: "LIMIT" (never silently falls back to MARKET)
LIMIT_ORDER_TIMEOUT_SECONDS = int(os.getenv("LIMIT_ORDER_TIMEOUT_SECONDS", "90"))
LIMIT_POLL_INTERVAL_SECONDS = float(os.getenv("LIMIT_POLL_INTERVAL_SECONDS", "3.0"))

DEFAULT_MARGIN_INR = Decimal(os.getenv("DEFAULT_MARGIN_INR", "300"))    # Legacy reference / fallback display only
BTC_MARGIN_INR = Decimal(os.getenv("BTC_MARGIN_INR", "500"))
MAX_LEVERAGE = int(os.getenv("MAX_LEVERAGE", "2"))                      # Testing cap: 1-2x leverage
DEFAULT_LEVERAGE = int(os.getenv("DEFAULT_LEVERAGE", "2"))
INR_TO_USDT_RATE = Decimal(os.getenv("INR_TO_USDT_RATE", "102"))        # Used only to compare INR-denominated display fees
MAX_OPEN_POSITIONS = int(os.getenv("MAX_OPEN_POSITIONS", "2"))          # Testing cap: 1-2 simultaneous positions
RISK_PER_TRADE_PCT = Decimal(os.getenv("RISK_PER_TRADE_PCT", "0.5"))    # 0.25-0.5% of account equity per trade
DAILY_LOSS_LIMIT_PCT = Decimal(os.getenv("DAILY_LOSS_LIMIT_PCT", "2.0"))# 1-2% daily equity drawdown halt
MAX_CONSECUTIVE_API_ERRORS = int(os.getenv("MAX_CONSECUTIVE_API_ERRORS", "3"))
ESTIMATED_TAX_RATE = Decimal(os.getenv("ESTIMATED_TAX_RATE", "0.18"))   # 18% GST estimate on exchange commissions
SANDBOX_STARTING_EQUITY_USDT = Decimal(os.getenv("SANDBOX_STARTING_EQUITY_USDT", "20.0"))
POSITION_RESERVATION_TTL_SECONDS = int(os.getenv("POSITION_RESERVATION_TTL_SECONDS", "300"))
EMERGENCY_CLOSE_IF_SL_FAILS = os.getenv("EMERGENCY_CLOSE_IF_SL_FAILS", "true").lower() == "true"

MAX_SLIPPAGE_PCT = float(os.getenv("MAX_SLIPPAGE_PCT", "1.5"))          # Max % deviation from signal entry
DEFAULT_TP_INDEX = int(os.getenv("DEFAULT_TP_INDEX", "1"))              # Default target (1 = TP1, 2 = TP2, etc.)

# -----------------------------------------------------------------------------
# Telegram Settings
# -----------------------------------------------------------------------------
# Mode: "user" (Telethon client for listening to any public/private channel via your personal account)
#       or "bot" (Telegram Bot API token, if bot is added to channel/chat as admin)
TELEGRAM_MODE = os.getenv("TELEGRAM_MODE", "user").lower()

# For User Mode (Telethon - needed for VIP/private channels where you cannot add a bot)
# Get api_id & api_hash from https://my.telegram.org
TELEGRAM_API_ID = int(os.getenv("TELEGRAM_API_ID", "0")) if os.getenv("TELEGRAM_API_ID") else 0
TELEGRAM_API_HASH = os.getenv("TELEGRAM_API_HASH", "")
TELEGRAM_PHONE = os.getenv("TELEGRAM_PHONE", "")
TELEGRAM_SESSION_STRING = os.getenv("TELEGRAM_SESSION_STRING", "")  # Used for headless / 24/7 GitHub Actions!

# For Bot Mode (Standard Bot API token from @BotFather)
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")

# Target Telegram Channel to monitor
TELEGRAM_CHANNEL = os.getenv("TELEGRAM_CHANNEL", "@giottusprimesignals")

# User chat ID to receive trade alerts & execution reports
NOTIFICATION_CHAT_ID = os.getenv("NOTIFICATION_CHAT_ID", "")

# -----------------------------------------------------------------------------
# Database & Runner Settings
# -----------------------------------------------------------------------------
DB_PATH = os.getenv("DB_PATH", os.path.join(os.path.dirname(__file__), "trades.db"))
RUN_DURATION_MINUTES = int(os.getenv("RUN_DURATION_MINUTES", "0"))  # 0 = run indefinitely, >0 = exit after N mins (for GH Actions runner)
