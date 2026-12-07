# 🌐 Cloud VPS 24/7 Deployment Guide for Telegram CoinDCX Bot

This guide walks you through deploying your Telegram to CoinDCX automated trading bot on a **Cloud VPS with a Dedicated Static IP**.

---

## 💡 Why a Cloud VPS?
Because your CoinDCX API keys have **IP binding enabled**, running on a cloud VPS gives you a **permanent, fixed static IP** that you whitelist once in CoinDCX. Your bot will run 24 hours a day, 7 days a week, with 99.9% uptime and zero reliance on your home computer.

---

## 🖥️ Recommended VPS Providers

Any cheap Linux VPS (Ubuntu 22.04 or 24.04 LTS) works perfectly:
1. **DigitalOcean**: Basic Droplet (~$4/month) - Mumbai / Bangalore datacenter available.
2. **Hetzner Cloud**: CX22 (~€3.50/month) - Ultra-fast and reliable.
3. **AWS Lightsail or EC2 Free Tier**: Free for 12 months (Mumbai region `ap-south-1`).
4. **Oracle Cloud Free Tier**: Always-Free VM instance with static public IP.

---

## 🚀 3-Minute Deployment Steps

### Step 1: Connect to your VPS via SSH
When you create your VPS, you get an IP address and password/SSH key. From PowerShell or Terminal:
```bash
ssh root@YOUR_VPS_IP
```

---

### Step 2: Clone the Repository & Run the Setup Script
Once inside your VPS terminal:
```bash
# Clone your private GitHub repository
git clone https://github.com/agastyakangas/trading-bot.git /opt/telegram_trading_bot
cd /opt/telegram_trading_bot

# Make the setup script executable and run it
chmod +x telegram_coindcx_bot/setup_vps.sh
./telegram_coindcx_bot/setup_vps.sh
```

The script will automatically:
- Update Ubuntu and install Python 3, pip, git, and virtual environment.
- Set the server timezone to **Asia/Kolkata (IST)**.
- Install all dependencies (`telethon`, `requests`, `python-dotenv`, etc.).
- Register a **`systemd` service** that runs the bot 24/7 in the background and restarts automatically if it ever stops.
- Display your **VPS Static Public IP** on screen.

---

### Step 3: Whitelist VPS IP on CoinDCX
1. Copy the **VPS Static IP** displayed by the script.
2. Go to **[CoinDCX.com](https://coindcx.com) ➔ Profile ➔ API Management**.
3. Edit your API key and add the **VPS Static IP** to the IP whitelist.
4. Save the changes.

---

### Step 4: Configure Credentials on the VPS
Edit the `.env` file on your VPS:
```bash
nano /opt/telegram_trading_bot/.env
```
Fill in your credentials:
```env
COINDCX_API_KEY=your_coindcx_api_key_here
COINDCX_API_SECRET=your_coindcx_api_secret_here

LIVE=true
MARKET_TYPE=futures
MARGIN_CURRENCY=INR
DEFAULT_MARGIN_INR=100
MAX_LEVERAGE=10

TELEGRAM_MODE=user
TELEGRAM_API_ID=your_telegram_api_id
TELEGRAM_API_HASH=your_telegram_api_hash
TELEGRAM_CHANNEL=@giottusprimesignals
```
*Press `Ctrl + O` then `Enter` to save, and `Ctrl + X` to exit nano.*

---

### Step 5: Start the Bot Service
```bash
# Start the 24/7 bot daemon
sudo systemctl start telegram-trading-bot

# Check bot status
sudo systemctl status telegram-trading-bot
```

---

## 📊 Useful Management Commands

| Action | Command |
| :--- | :--- |
| **View Live Real-Time Logs** | `sudo journalctl -u telegram-trading-bot -f` |
| **Restart Bot** | `sudo systemctl restart telegram-trading-bot` |
| **Stop Bot** | `sudo systemctl stop telegram-trading-bot` |
| **Check Trade Database** | `sqlite3 /opt/telegram_trading_bot/telegram_coindcx_bot/trades.db "SELECT * FROM trades;"` |
