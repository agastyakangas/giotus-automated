# telegram_coindcx_bot/signal_parser.py
"""Advanced Signal Parser for Telegram Crypto Trading Calls.
Supports wide range of signal formats (Cornix, VIP groups, quick calls, CMP/Limit).
Filters out spam, target-achieved updates, and marketing posts.
"""

import re
from typing import Dict, Any, List, Optional


class SignalParser:
    """Parses text messages from Telegram into structured crypto trading signals."""

    INVALID_PHRASES = [
        "target achieved", "target 1 achieved", "target 2 achieved", "target 3 achieved",
        "take-profit target 1", "take-profit target 2", "take-profit target 3",
        "tp hit", "all targets achieved", "both targets done",
        "trade closed", "stop loss hit", "closed at cost", "price came back to entry",
        "move your stop loss", "book 50% profit", "profit booked", "already booked",
        "congratulations", "vip result", "results of the week",
        "daily recap", "pnl", "accuracy", "discount", "join vip", "lifetime access",
        "market update", "funding rate", "fear and greed", "giveaway"
    ]

    NON_COIN_WORDS = {
        "FUTURE", "FUTURES", "SPOT", "SIGNAL", "VIP", "CRYPTO", "DAILY",
        "ENTRY", "ENTRIES", "NOW", "ALL", "CALL", "TARGET", "TARGETS",
        "LEVERAGE", "LEV", "STOP", "STOPLOSS", "PROFIT", "BUY", "SELL",
        "LONG", "SHORT", "UPDATE", "CLOSED", "ALERT", "TRADE", "FREE"
    }

    @classmethod
    def clean_text(cls, text: str) -> str:
        """Strip emojis, formatting markdown/HTML tags and normalize numbers/whitespace."""
        cleaned = re.sub(r"[🟢🔴🚀🔥⚡🎯✅❌‼️]", " ", text)
        cleaned = re.sub(r"[\*\_`]", "", cleaned)
        # Remove thousands-separator commas inside numbers (e.g. 60,554 -> 60554, 1,689.9 -> 1689.9)
        cleaned = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", cleaned)
        return cleaned

    @classmethod
    def parse(cls, text: str) -> Dict[str, Any]:
        """Parse raw Telegram message text."""
        if not text or len(text.strip()) < 8:
            return {"is_valid": False, "reason": "Message is empty or too short."}

        cleaned = cls.clean_text(text)
        lower_cleaned = cleaned.lower()

        # 1. Filter out spam / target achieved / trade closure / recap updates
        for phrase in cls.INVALID_PHRASES:
            if phrase in lower_cleaned:
                return {"is_valid": False, "reason": f"Filtered status/update message ('{phrase}')."}

        # 2. Detect Trade Direction (BUY / LONG vs SELL / SHORT)
        side = None
        if re.search(r"\b(long|buy|call)\b", lower_cleaned):
            side = "buy"
        elif re.search(r"\b(short|sell|put)\b", lower_cleaned):
            side = "sell"

        if not side:
            return {"is_valid": False, "reason": "Could not determine trade direction (BUY/LONG or SELL/SHORT)."}

        # 3. Detect Coin / Symbol & Quote
        coin = None
        quote = "USDT"

        m_dcx = re.search(r"\bB-([A-Z0-9]+)_([A-Z]+)\b", cleaned, re.IGNORECASE)
        m_slash = re.search(r"(?:#)?([A-Z0-9]{2,10})[/_](USDT|INR|BUSD|USDC)\b", cleaned, re.IGNORECASE)
        m_concat = re.search(r"\b([A-Z0-9]{2,10})(USDT|INR|BUSD|USDC)\b", cleaned, re.IGNORECASE)
        m_label = re.search(r"(?:pair|coin|symbol)\s*[:=\-]\s*#?([A-Z0-9]{2,10})(?:[/_]([A-Z]+))?", cleaned, re.IGNORECASE)
        m_hash = re.search(r"#([A-Z0-9]{2,10})\b", cleaned)
        m_dir1 = re.search(r"\b(?:BUY|LONG|SELL|SHORT)\s+#?([A-Z0-9]{2,10})\b", cleaned, re.IGNORECASE)
        m_dir2 = re.search(r"\b#?([A-Z0-9]{2,10})\s+(?:BUY|LONG|SELL|SHORT)\b", cleaned, re.IGNORECASE)

        if m_dcx:
            coin = m_dcx.group(1).upper()
            quote = m_dcx.group(2).upper()
        elif m_slash:
            coin = m_slash.group(1).upper()
            quote = m_slash.group(2).upper()
        elif m_concat:
            coin = m_concat.group(1).upper()
            quote = m_concat.group(2).upper()
        elif m_label:
            coin = m_label.group(1).upper()
            if m_label.lastindex and m_label.lastindex >= 2 and m_label.group(2):
                quote = m_label.group(2).upper()
        elif m_hash:
            coin = m_hash.group(1).upper()
        elif m_dir2 and m_dir2.group(1).upper() not in cls.NON_COIN_WORDS:
            coin = m_dir2.group(1).upper()
        elif m_dir1 and m_dir1.group(1).upper() not in cls.NON_COIN_WORDS:
            coin = m_dir1.group(1).upper()

        if not coin or coin in cls.NON_COIN_WORDS:
            return {"is_valid": False, "reason": f"Could not determine valid crypto symbol (found: {coin})."}

        for sfx in ["USDT", "INR", "BUSD", "PERP"]:
            if coin.endswith(sfx) and len(coin) > len(sfx):
                coin = coin[:-len(sfx)]
                quote = sfx if sfx in ["USDT", "INR"] else quote

        try:
            import config
        except ImportError:
            from telegram_coindcx_bot import config

        if getattr(config, "EXCHANGE", "coinswitch") == "coinswitch":
            pair = f"{coin}/{quote}"
        else:
            pair = f"B-{coin}_{quote}"

        # 4. Detect Entry Price
        entry_targets: List[float] = []
        is_market = False

        if re.search(r"\b(cmp|market|current\s*price|at\s*market)\b", lower_cleaned):
            is_market = True

        entry_match = re.search(r"(?:entry\s*range|entry\s*zone|entry\s*targets|entries|entry)\s*[:=\-]?\s*([^\r\n]+)", cleaned, re.IGNORECASE)
        if entry_match:
            first_line = entry_match.group(1).split("\n")[0]
            entry_nums = re.findall(r"\b\d+(?:\.\d+)?\b", first_line)
            entry_targets = [float(x) for x in entry_nums]

        if not entry_targets and is_market:
            cmp_num = re.search(r"(?:cmp|market)\s*[:=\-]?\s*(\d+(?:\.\d+)?)", cleaned, re.IGNORECASE)
            if cmp_num:
                entry_targets = [float(cmp_num.group(1))]

        # 5. Detect Take Profit (TP) Targets
        take_profits: List[float] = []
        lines = [line.strip() for line in cleaned.split("\n") if line.strip()]

        in_tp_section = False
        for line in lines:
            # Check section header
            if re.search(r"^(?:take[\s\-]profit\s*targets?|targets?|tps?)\s*[:=\-]?$", line, re.IGNORECASE):
                in_tp_section = True
                continue
            if in_tp_section and re.search(r"^(?:stop|stoploss|entry|leverage)\b", line, re.IGNORECASE):
                in_tp_section = False

            # Pattern A: Numbered list line inside TP section or starting with 1), 2), etc.
            numbered_match = re.search(r"^\d+\)\s*[:=\-]?\s*(\d+(?:\.\d+)?)", line)
            if numbered_match and in_tp_section:
                val = float(numbered_match.group(1))
                if val not in take_profits:
                    take_profits.append(val)
                continue

            # Pattern B: Explicit TP index: TP1: 155, TP1 155, TP 1: 155, Target 1: 155, Take Profit 1: 155
            tp_explicit = (
                re.search(r"^(?:tp|target|take\s*profit)([1-9]|10)\s*[:=\-]?\s*(\d+(?:\.\d+)?)", line, re.IGNORECASE)
                or re.search(r"^(?:tp|target|take\s*profit)\s+([1-9]|10)\s*[:=\-]\s*(\d+(?:\.\d+)?)", line, re.IGNORECASE)
            )
            if tp_explicit:
                val = float(tp_explicit.group(2))
                if val not in take_profits:
                    take_profits.append(val)
                continue

            # Pattern C: Generic TP line with one or more values: TP: 160 or TP 160 or Targets: 160, 165
            tp_generic = re.search(r"^(?:tp|target|targets|take\s*profits?)\s*[:=\-]?\s*([0-9\.,\s\-\/]+)$", line, re.IGNORECASE)
            if tp_generic:
                tp_nums = re.findall(r"\b\d+(?:\.\d+)?\b", tp_generic.group(1))
                for n in tp_nums:
                    val = float(n)
                    if val not in take_profits:
                        take_profits.append(val)

        # 6. Detect Stop Loss (SL)
        stop_loss: Optional[float] = None
        in_sl_section = False
        for line in lines:
            if re.search(r"^(?:stop\s*loss|stoploss|stop\s*targets?|sl)\s*[:=\-]?$", line, re.IGNORECASE):
                in_sl_section = True
                continue
            if in_sl_section and re.search(r"^(?:tp|targets|entry|leverage)\b", line, re.IGNORECASE):
                in_sl_section = False

            # Inside SL section: e.g. "1) 2980" or "2980"
            if in_sl_section:
                sl_val_m = re.search(r"^(?:\d+\)\s*)?(\d+(?:\.\d+)?)", line)
                if sl_val_m:
                    stop_loss = float(sl_val_m.group(1))
                    in_sl_section = False
                    continue

            # Inline SL: e.g. "SL: 145" or "Stoploss: 145" or "SL 145"
            sl_inline = re.search(r"^(?:stop\s*loss|stoploss|sl|stop)\s*[:=\-]?\s*(\d+(?:\.\d+)?)", line, re.IGNORECASE)
            if sl_inline:
                stop_loss = float(sl_inline.group(1))

        # Fallback for inline SL anywhere in text if not found yet
        if stop_loss is None:
            sl_fallback = re.search(r"\b(?:stop\s*loss|stoploss|sl)\s*[:=\-]?\s*(\d+(?:\.\d+)?)", cleaned, re.IGNORECASE)
            if sl_fallback:
                stop_loss = float(sl_fallback.group(1))

        # 7. Detect Leverage
        leverage = None
        lev_match = re.search(r"(?:leverage|lev)\s*[:=\-]?\s*(?:cross|isolated)?\s*(\d+)x?", cleaned, re.IGNORECASE)
        if lev_match:
            try:
                leverage = int(lev_match.group(1))
            except ValueError:
                pass
        else:
            standalone_lev = re.search(r"\b(\d{1,2})x\b", cleaned, re.IGNORECASE)
            if standalone_lev:
                try:
                    leverage = int(standalone_lev.group(1))
                except ValueError:
                    pass

        entry_price = entry_targets[0] if entry_targets else None

        if not take_profits and not stop_loss and not entry_targets and not is_market:
            return {"is_valid": False, "reason": "No entry, TP, or SL price levels found."}

        return {
            "is_valid": True,
            "coin": coin,
            "pair": pair,
            "side": side,
            "entry_type": "market" if is_market or not entry_targets else "limit",
            "entry_targets": entry_targets,
            "entry_price": entry_price,
            "take_profits": take_profits,
            "primary_tp": take_profits[0] if take_profits else None,
            "stop_loss": stop_loss,
            "leverage": leverage,
            "raw_text": text.strip()
        }
