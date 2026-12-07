#!/bin/bash
# =============================================================================
# Automated VPS Setup Script for Telegram to CoinDCX 24/7 Trading Bot
# =============================================================================
set -e

echo "=============================================================="
echo " 🚀 Setting up Telegram to CoinDCX 24/7 Trading Bot on VPS"
echo "=============================================================="

# 1. Update system packages
echo "📦 Updating system packages..."
sudo apt-get update && sudo apt-get upgrade -y
sudo apt-get install -y python3 python3-pip python3-venv git curl tzdata

# 2. Set timezone to Asia/Kolkata (IST)
echo "⏰ Setting timezone to Asia/Kolkata (IST)..."
sudo timedatectl set-timezone Asia/Kolkata
echo "Current VPS time: $(date)"

# 3. Setup working directory
INSTALL_DIR="/opt/telegram_trading_bot"
echo "📂 Setting up installation directory at $INSTALL_DIR..."
sudo mkdir -p "$INSTALL_DIR"
sudo chown -R "$USER":"$USER" "$INSTALL_DIR"

# 4. Copy files if run from local folder or clone repo
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PARENT_DIR="$(dirname "$SCRIPT_DIR")"

if [ -f "$PARENT_DIR/requirements.txt" ]; then
    echo "📋 Copying bot files from current directory..."
    cp -r "$PARENT_DIR"/* "$INSTALL_DIR/"
fi

cd "$INSTALL_DIR"

# 5. Create Python Virtual Environment
echo "🐍 Creating Python virtual environment..."
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# 6. Setup systemd auto-restart service (24/7 daemon)
SERVICE_FILE="/etc/systemd/system/telegram-trading-bot.service"
echo "⚙️ Creating systemd 24/7 daemon service at $SERVICE_FILE..."

sudo bash -c "cat <<EOF > $SERVICE_FILE
[Unit]
Description=Telegram to CoinDCX 24/7 Trading Bot
After=network.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$INSTALL_DIR
Environment=PYTHONUNBUFFERED=1
ExecStart=$INSTALL_DIR/venv/bin/python $INSTALL_DIR/telegram_coindcx_bot/bot_runner.py
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF"

sudo systemctl daemon-reload
sudo systemctl enable telegram-trading-bot.service

# 7. Print VPS Public Static IP for CoinDCX Whitelisting
VPS_IP=$(curl -s https://ifconfig.me || curl -s https://api.ipify.org || echo "Could not detect automatically")

echo ""
echo "=============================================================="
echo " 🎉 INSTALLATION COMPLETED SUCCESSFULLY!"
echo "=============================================================="
echo "📌 YOUR VPS STATIC PUBLIC IP IS:"
echo "   👉  $VPS_IP  👈"
echo ""
echo "🔑 IMPORTANT NEXT STEPS:"
echo "1. Log in to CoinDCX ➔ Profile ➔ API Management"
echo "   Add the IP above ($VPS_IP) to your API key's whitelist!"
echo ""
echo "2. Edit your credentials in: $INSTALL_DIR/.env"
echo "   nano $INSTALL_DIR/.env"
echo ""
echo "3. Start the bot service:"
echo "   sudo systemctl start telegram-trading-bot"
echo ""
echo "4. View live real-time bot logs:"
echo "   sudo journalctl -u telegram-trading-bot -f"
echo "=============================================================="
