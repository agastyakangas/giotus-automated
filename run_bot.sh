#!/bin/bash

# Configuration
BOT_DIR="/opt/trading_bot"
LOG_DIR="$BOT_DIR/logs"
DATE_STR=$(date '+%Y-%m-%d')
LOG_FILE="$LOG_DIR/bot_$DATE_STR.log"

mkdir -p "$LOG_DIR"

echo "==========================================" >> "$LOG_FILE"
echo "Starting bot run at: $(date)" >> "$LOG_FILE"
echo "==========================================" >> "$LOG_FILE"

cd "$BOT_DIR"
source venv/bin/activate

# Execute the trading bot and append all output to log
python3 crypto_bot/main.py >> "$LOG_FILE" 2>&1
EXIT_CODE=$?

echo "Bot finished at $(date) with exit code: $EXIT_CODE" >> "$LOG_FILE"

# Run position check to record final state
echo "--- Post-run Order & Position Check ---" >> "$LOG_FILE"
python3 crypto_bot/check_position.py >> "$LOG_FILE" 2>&1

exit $EXIT_CODE
