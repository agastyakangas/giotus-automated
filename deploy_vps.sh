#!/bin/bash
set -e

echo "=== Setting up Trading Bot on VPS ==="

# 1. Update packages
sudo apt update && sudo apt upgrade -y

# 2. Install Python, pip, virtualenv, and cron
sudo apt install -y python3 python3-pip python3-venv cron tzdata

# 3. Set server timezone to Asia/Kolkata (IST)
sudo timedatectl set-timezone Asia/Kolkata
echo "Current server time: $(date)"

# 4. Create bot directory
APP_DIR="/opt/trading_bot"
sudo mkdir -p "$APP_DIR"
sudo chown -R "$USER":"$USER" "$APP_DIR"

# 5. Create Python virtual environment
cd "$APP_DIR"
python3 -m venv venv
source venv/bin/activate

# 6. Install dependencies
pip install --upgrade pip
if [ -f "requirements.txt" ]; then
    pip install -r requirements.txt
else
    pip install ccxt pydantic pyyaml python-dotenv rich pandas pytz requests
fi

echo "=== Setup Completed Successfully ==="
