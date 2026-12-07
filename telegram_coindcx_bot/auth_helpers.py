# telegram_coindcx_bot/auth_helpers.py
"""Interactive Telegram Authentication Helpers for Generating Headless Session Strings."""

import asyncio
from telethon import TelegramClient
from telethon.sessions import StringSession
import config


async def request_otp(phone: str):
    """Initiates login and sends verification code to user's Telegram."""
    client = TelegramClient(StringSession(), config.TELEGRAM_API_ID, config.TELEGRAM_API_HASH)
    await client.connect()
    result = await client.send_code_request(phone)
    phone_code_hash = result.phone_code_hash
    session_str = client.session.save()
    await client.disconnect()
    return phone_code_hash, session_str


async def complete_login(phone: str, code: str, phone_code_hash: str, initial_session: str, password: str = None):
    """Completes login using verification code and returns permanent StringSession."""
    client = TelegramClient(StringSession(initial_session), config.TELEGRAM_API_ID, config.TELEGRAM_API_HASH)
    await client.connect()
    try:
        await client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash)
    except Exception as e:
        if "Two-steps verification" in str(e) or "password" in str(e).lower():
            if password:
                await client.sign_in(password=password)
            else:
                raise ValueError("2FA password required.")
        else:
            raise e

    final_session = client.session.save()
    await client.disconnect()
    return final_session
