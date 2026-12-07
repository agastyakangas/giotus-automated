# telegram_coindcx_bot/generate_session.py
"""Helper utility to generate a Telethon StringSession.
Run this ONCE on your local machine to obtain a reusable session string for GitHub Actions / 24/7 headless servers.
You will NOT need to enter OTPs or SMS on GitHub Actions when using this session string.
"""

import sys
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from telethon.sync import TelegramClient
from telethon.sessions import StringSession

def generate():
    print("\n" + "=" * 65)
    print(" 🔑 TELEGRAM STRING SESSION GENERATOR (For 24/7 GitHub Actions)")
    print("=" * 65)
    print("Get your API_ID and API_HASH from https://my.telegram.org (under 'API development tools').")
    print("-" * 65)

    api_id_input = input("Enter your Telegram API_ID: ").strip()
    api_hash = input("Enter your Telegram API_HASH: ").strip()

    if not api_id_input or not api_hash:
        print("❌ Error: API_ID and API_HASH cannot be empty.")
        return

    try:
        api_id = int(api_id_input)
    except ValueError:
        print("❌ Error: API_ID must be a numeric integer.")
        return

    print("\nConnecting to Telegram... (You will be prompted for your phone number and OTP code)")
    with TelegramClient(StringSession(), api_id, api_hash) as client:
        session_str = client.session.save()
        print("\n" + "=" * 65)
        print("🎉 SUCCESS! HERE IS YOUR TELEGRAM_SESSION_STRING:")
        print("=" * 65)
        print(session_str)
        print("=" * 65)
        print("👉 Copy this string and set it in your .env or GitHub Repository Secrets as:")
        print("   TELEGRAM_SESSION_STRING")
        print("=" * 65 + "\n")

if __name__ == "__main__":
    generate()
