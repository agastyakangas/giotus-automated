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

# Risk & Order Sizing
DEFAULT_MARGIN_INR = Decimal(os.getenv("DEFAULT_MARGIN_INR", "300"))  # INR margin per trade
BTC_MARGIN_INR = Decimal(os.getenv("BTC_MARGIN_INR", "500"))          # Higher margin for BTC min lot size
MAX_LEVERAGE = int(os.getenv("MAX_LEVERAGE", "10"))                  # Max allowed leverage
DEFAULT_LEVERAGE = int(os.getenv("DEFAULT_LEVERAGE", "10"))          # Fallback leverage if signal omits
INR_TO_USDT_RATE = Decimal(os.getenv("INR_TO_USDT_RATE", "102"))     # INR to USDT conversion rate approx
MAX_OPEN_POSITIONS = int(os.getenv("MAX_OPEN_POSITIONS", "10"))       # Maximum concurrent open trades
MAX_SLIPPAGE_PCT = float(os.getenv("MAX_SLIPPAGE_PCT", "1.5"))       # Max % deviation from signal entry
DEFAULT_TP_INDEX = int(os.getenv("DEFAULT_TP_INDEX", "1"))           # Default target (1 = TP1, 2 = TP2, etc.)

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
