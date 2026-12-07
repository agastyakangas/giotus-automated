# telegram_coindcx_bot/telegram_listener.py
"""Telegram Channel Listener and Alert Dispatcher.
Supports both:
1. User Mode (Telethon): Listens to ANY channel (VIP, private, public) using your Telegram account.
2. Bot Mode (Telegram Bot API): Listens to channels/groups where your bot is added.
"""

import asyncio
import requests
from typing import Callable, Optional, Any
import config

try:
    from telethon import TelegramClient, events
    from telethon.sessions import StringSession
    TELETHON_AVAILABLE = True
except ImportError:
    TELETHON_AVAILABLE = False


class TelegramAlertManager:
    """Sends trade execution status updates to user's Telegram."""

    @staticmethod
    def send_alert(message: str):
        """Send message via Telegram Bot API to NOTIFICATION_CHAT_ID."""
        if not config.TELEGRAM_BOT_TOKEN or not config.NOTIFICATION_CHAT_ID:
            print(f"[Alert (Console Only)]: {message}")
            return

        url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": config.NOTIFICATION_CHAT_ID,
            "text": message,
            "parse_mode": "Markdown"
        }
        try:
            requests.post(url, json=payload, timeout=8)
        except Exception as e:
            print(f"[Alert Error] Failed to send Telegram alert: {e}")


class TelegramListener:
    """Unified listener for Telegram messages."""

    def __init__(self, on_message_callback: Callable[[str, str, Optional[int]], Any]):
        """
        Args:
            on_message_callback: Callback func(raw_text, channel_name, message_id)
        """
        self.callback = on_message_callback
        self.mode = config.TELEGRAM_MODE
        self.client = None

    async def start_listening(self):
        """Start listening for incoming messages in real time."""
        if self.mode == "user":
            await self._start_telethon()
        else:
            await self._start_bot_polling()

    async def _start_telethon(self):
        """Start listening using Telethon (User Account mode)."""
        if not TELETHON_AVAILABLE:
            raise ImportError("Telethon is required for user mode. Install it via `pip install telethon`.")

        if not config.TELEGRAM_API_ID or not config.TELEGRAM_API_HASH:
            raise ValueError("TELEGRAM_API_ID and TELEGRAM_API_HASH must be configured for user mode.")

        print("[Telegram Listener] Starting in USER account mode (Telethon)...")

        # Use StringSession if available (ideal for headless / GitHub Actions)
        session = StringSession(config.TELEGRAM_SESSION_STRING) if config.TELEGRAM_SESSION_STRING else "telethon_bot_session"
        self.client = TelegramClient(session, config.TELEGRAM_API_ID, config.TELEGRAM_API_HASH)

        if config.TELEGRAM_SESSION_STRING:
            await self.client.connect()
            if not await self.client.is_user_authorized():
                raise RuntimeError("TELEGRAM_SESSION_STRING is invalid or expired. Please regenerate it.")
        else:
            await self.client.start(phone=config.TELEGRAM_PHONE if config.TELEGRAM_PHONE else None)
        print("[Telegram Listener] Telethon client connected successfully!")

        target_channel = config.TELEGRAM_CHANNEL
        if not target_channel:
            print("[Warning] No specific TELEGRAM_CHANNEL set in .env. Bot will listen to all joined channels.")

        @self.client.on(events.NewMessage)
        async def handler(event):
            sender = await event.get_chat()
            channel_id = str(event.chat_id)
            channel_title = getattr(sender, 'title', getattr(sender, 'username', 'Unknown'))

            # Check if this message is from our target channel
            if target_channel:
                target_str = str(target_channel).lower().replace("@", "").replace("https://t.me/", "")
                sender_username = str(getattr(sender, 'username', '') or '').lower()
                sender_title = str(getattr(sender, 'title', '') or '').lower()

                matches = (
                    target_str in channel_id
                    or target_str == sender_username
                    or target_str in sender_title
                )
                if not matches:
                    return

            text = event.raw_text
            if text:
                print(f"\n[Telegram Received] From '{channel_title}' (ID: {channel_id}):\n{text[:120]}...")
                await self.callback(text, channel_title, event.id)

        print(f"[Telegram Listener] Actively monitoring channel: {target_channel or 'All'} 🚀")
        await self.client.run_until_disconnected()

    async def _start_bot_polling(self):
        """Start listening using Telegram Bot API getUpdates polling."""
        if not config.TELEGRAM_BOT_TOKEN:
            raise ValueError("TELEGRAM_BOT_TOKEN must be configured for bot mode.")

        print("[Telegram Listener] Starting in BOT API mode...")
        offset = None
        base_url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}"

        target_channel = str(config.TELEGRAM_CHANNEL).lower().replace("@", "")

        while True:
            try:
                params = {"timeout": 30}
                if offset:
                    params["offset"] = offset

                resp = requests.get(f"{base_url}/getUpdates", params=params, timeout=35)
                if resp.status_code == 200:
                    data = resp.json()
                    for update in data.get("result", []):
                        offset = update["update_id"] + 1

                        msg = update.get("channel_post") or update.get("message")
                        if not msg:
                            continue

                        chat = msg.get("chat", {})
                        chat_title = chat.get("title", chat.get("username", "Unknown"))
                        chat_id = str(chat.get("id", ""))
                        chat_user = str(chat.get("username", "")).lower()

                        if target_channel:
                            if target_channel not in chat_id and target_channel != chat_user and target_channel not in chat_title.lower():
                                continue

                        text = msg.get("text", "")
                        if text:
                            print(f"\n[Telegram Bot Received] From '{chat_title}' (ID: {chat_id}):\n{text[:120]}...")
                            await self.callback(text, chat_title, msg.get("message_id"))

            except Exception as e:
                print(f"[Telegram Listener Polling Error]: {e}")
                await asyncio.sleep(5)

            await asyncio.sleep(1)
