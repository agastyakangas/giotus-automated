# telegram_coindcx_bot/bot_runner.py
"""Master Orchestrator for Telegram Automated Trading Bot (Hardened Priorities 1-5).
Supports CoinSwitch PRO & CoinDCX.
Listens to Telegram -> Reconciles Live State -> Parses Signal -> Validates Risk & Equity Sizing
-> Acquires Atomic Lock -> Places Strict LIMIT Order -> Tracks/Cancels Partial & Unfilled Qty
-> Places Verified Full SL + Reduce-Only Partial TP -> Logs Fee/Slippage/PnL Ledger -> Alerts.
"""

import os
import sys
import time
import uuid
import asyncio
from typing import Optional, Dict, Any

sys.path.insert(0, os.path.dirname(__file__))

import config
import trade_db
from signal_parser import SignalParser
from risk_manager import RiskManager
from telegram_listener import TelegramListener, TelegramAlertManager
from coinswitch_client import normalize_symbol

if config.EXCHANGE == "coinswitch":
    from coinswitch_client import CoinSwitchClient as ExchangeClient
else:
    from coindcx_client import CoinDCXClient as ExchangeClient


class TradingBotCoordinator:
    """Coordinates signal parsing, risk checking, atomic locking, execution, and reconciliation."""

    def __init__(self, client: Optional[Any] = None):
        trade_db.init_db()
        self.client = client or ExchangeClient(sandbox=not config.LIVE)
        self.risk_manager = RiskManager(self.client)
        self.listener = TelegramListener(on_message_callback=self.process_incoming_message)
        self._symbol_locks: Dict[str, asyncio.Lock] = {}

    def _get_symbol_lock(self, symbol: str) -> asyncio.Lock:
        norm = normalize_symbol(symbol)
        if norm not in self._symbol_locks:
            self._symbol_locks[norm] = asyncio.Lock()
        return self._symbol_locks[norm]

    def _record_rejection(self, message_id: Optional[int], parsed: Dict[str, Any], reason: str, raw_text: str):
        trade_db.record_trade({
            "telegram_msg_id": message_id,
            "pair": parsed.get("pair", ""),
            "side": str(parsed.get("side", "")).upper(),
            "order_type": config.ENTRY_ORDER_TYPE,
            "entry_price": parsed.get("entry_price"),
            "intended_price": parsed.get("limit_price") or parsed.get("entry_price"),
            "primary_tp": parsed.get("primary_tp"),
            "take_profit_2": parsed.get("take_profit_2"),
            "stop_loss": parsed.get("stop_loss"),
            "leverage": parsed.get("leverage"),
            "margin_inr": parsed.get("margin_inr", 0),
            "risk_usdt": parsed.get("risk_usdt"),
            "quantity": 0,
            "exec_quantity": 0,
            "order_id": None,
            "status": "REJECTED",
            "reject_reason": reason,
            "raw_text": raw_text,
        })

    def reconcile_positions_and_ledger(self) -> Dict[str, Any]:
        """Priority 2, 3, 4 & 5 reconciliation:
        - Re-fetch live /futures/positions + /futures/orders/open + /futures/transactions ledger.
        - Ensure every live position has a verified STOP_MARKET (trip breaker & alert if missing).
        - Reconcile closed trades' realized PnL, commissions, and funding fees in USDT.
        - Release stale DB reservations for flat symbols.
        """
        summary = {"checked_open": 0, "closed_reconciled": 0, "mismatches": []}
        if not hasattr(self.client, "get_futures_positions"):
            return summary

        try:
            live_positions = self.client.get_futures_positions(raise_on_error=True)
            open_orders = self.client.get_open_futures_orders(raise_on_error=True)
            txns = self.client.get_futures_transactions(limit=100, raise_on_error=False)
        except Exception as e:
            count, tripped = self.risk_manager.record_api_error(f"reconcile: {e}")
            msg = f"Reconcile API failure (#{count}): {e}"
            summary["mismatches"].append(msg)
            if tripped:
                TelegramAlertManager.send_alert(f"🛑 *CIRCUIT BREAKER TRIPPED*\n{msg}")
            return summary

        pos_by_sym = {p["_normalized_symbol"]: p for p in live_positions}
        open_orders_by_sym: Dict[str, list] = {}
        for oo in open_orders:
            open_orders_by_sym.setdefault(normalize_symbol(oo.get("symbol", "")), []).append(oo)

        # 1. Verify every active exchange position has a protective STOP_MARKET
        for sym, pos in pos_by_sym.items():
            summary["checked_open"] += 1
            sym_orders = open_orders_by_sym.get(sym, [])
            has_sl = any(str(o.get("order_type") or "").upper() == "STOP_MARKET" for o in sym_orders)
            if not has_sl:
                mismatch = f"Unprotected live position {sym} ({pos['_parsed_side']} {pos['_parsed_size']}) lacks STOP_MARKET."
                summary["mismatches"].append(mismatch)
                self.risk_manager.trip_circuit_breaker(mismatch)
                TelegramAlertManager.send_alert(f"🚨 *POSITION SAFETY ALERT*\n{mismatch}\nNew entries halted.")

        # 2. Check locally tracked open trades vs live exchange positions
        tracked_open = trade_db.get_open_tracked_trades()
        tx_by_sym: Dict[str, Dict[str, float]] = {}
        for t in txns:
            t_sym = normalize_symbol(t.get("symbol", ""))
            bucket = tx_by_sym.setdefault(t_sym, {"PNL": 0.0, "COMMISSION": 0.0, "FUNDING_FEE": 0.0})
            typ = str(t.get("type") or "").upper()
            if typ in bucket:
                bucket[typ] += float(t.get("amount") or 0)

        for tr in tracked_open:
            sym = normalize_symbol(tr.get("symbol") or tr.get("pair", ""))
            live_p = pos_by_sym.get(sym)
            tracked_qty = float(tr.get("exec_quantity") or tr.get("quantity") or 0)

            if live_p is not None:
                live_qty = float(live_p["_parsed_size"])
                if live_qty > tracked_qty + 1e-9 and tracked_qty > 0:
                    mismatch = f"Position-state mismatch on {sym}: live size {live_qty} > DB tracked {tracked_qty}."
                    summary["mismatches"].append(mismatch)
                    self.risk_manager.trip_circuit_breaker(mismatch)
                    TelegramAlertManager.send_alert(f"🚨 *POSITION MISMATCH ALERT*\n{mismatch}")
                elif live_qty < tracked_qty - 1e-9:
                    # Partial TP executed -> re-verify protection on remaining quantity
                    verify_res = self.client.verify_after_close_or_partial_tp(
                        symbol=sym,
                        tracked_qty=tracked_qty,
                        entry_side=str(tr.get("side") or "BUY"),
                        sl_price=tr.get("stop_loss"),
                    )
                    trade_db.update_trade_fields(tr["id"], {"exec_quantity": live_qty})
                    if not verify_res.get("sl_protected"):
                        mismatch = f"Partial close on {sym} left {live_qty} unprotected without STOP_MARKET."
                        summary["mismatches"].append(mismatch)
                        self.risk_manager.trip_circuit_breaker(mismatch)
                continue

            if live_p is None:
                # Position closed on exchange -> clean up orphan orders, mark CLOSED, release reservation
                if open_orders_by_sym.get(sym):
                    try:
                        self.client.cancel_open_orders_for_symbol(sym)
                    except Exception:
                        pass

                ledger = tx_by_sym.get(sym, {})
                prev_funding = float(trade_db.get_bot_state(f"ledger_funding_{sym}", "0") or "0")
                cur_funding = float(ledger.get("FUNDING_FEE", 0.0))
                funding_delta = max(0.0, cur_funding - prev_funding) if cur_funding >= prev_funding else cur_funding
                trade_db.set_bot_state(f"ledger_funding_{sym}", str(cur_funding))

                exit_pnl = 0.0
                exit_fee = 0.0
                exit_slippage = float(tr.get("slippage_usdt") or 0)
                fee_src = tr.get("fee_source") or "RECONCILED_ORDER_CLOSE"
                try:
                    closed = self.client.get_closed_futures_orders(sym, raise_on_error=False)
                    entry_oid = str(tr.get("order_id") or "")
                    entry_ts = 0
                    for o in closed:
                        if str(o.get("order_id")) == entry_oid:
                            entry_ts = int(o.get("created_at") or 0)
                            break

                    exit_orders = [
                        o for o in closed
                        if o.get("status") == "EXECUTED"
                        and o.get("reduce_only")
                        and int(o.get("updated_at") or 0) >= entry_ts
                    ]
                    for xo in sorted(exit_orders, key=lambda o: int(o.get("updated_at") or 0)):
                        exit_pnl += float(xo.get("realised_pnl") or 0)
                        exit_qty = float(xo.get("exec_quantity") or 0)
                        exit_px = float(xo.get("avg_execution_price") or 0)
                        exit_type = str(xo.get("order_type") or "MARKET")
                        if exit_qty > 0 and exit_px > 0:
                            acct = self.client.compute_fill_accounting(
                                symbol=sym,
                                side=("SELL" if str(tr.get("side")).upper() == "BUY" else "BUY"),
                                exec_qty=exit_qty,
                                fill_price=exit_px,
                                intended_price=tr.get("take_profit") or exit_px,
                                order_type=exit_type,
                                raw_order_execution_fee=xo.get("execution_fee"),
                            )
                            exit_fee += acct["fee_usdt"]
                            exit_slippage += acct["slippage_usdt"]
                            fee_src = "LEDGER_USDT+INSTRUMENT_RATE"
                except Exception:
                    pass

                entry_fee = float(tr.get("entry_fee_usdt") or 0)
                net_pnl = exit_pnl - entry_fee - exit_fee - funding_delta
                trade_db.update_trade_fields(tr["id"], {
                    "status": "CLOSED",
                    "exit_fee_usdt": round(exit_fee, 6),
                    "funding_fee_usdt": round(funding_delta, 6),
                    "slippage_usdt": round(exit_slippage, 6),
                    "gross_pnl_usdt": round(exit_pnl, 6),
                    "net_pnl_usdt": round(net_pnl, 6),
                    "fee_source": fee_src,
                })
                trade_db.update_daily_risk_metrics(
                    realized_pnl_delta=exit_pnl,
                    fees_delta=exit_fee,
                    funding_delta=funding_delta,
                )
                trade_db.release_position_reservation(sym)
                summary["closed_reconciled"] += 1

        # Release stale DB OPEN reservations if symbol no longer has live position OR pending open entry order
        for res in trade_db.list_active_reservations():
            r_sym = normalize_symbol(res.get("symbol", ""))
            if res.get("status") == "OPEN" and r_sym not in pos_by_sym and not any(
                not o.get("reduce_only") for o in open_orders_by_sym.get(r_sym, [])
            ):
                trade_db.release_position_reservation(r_sym)

        self.risk_manager.record_api_success()
        return summary

    async def process_incoming_message(self, text: str, channel: str, message_id: Optional[int]):
        """Callback invoked when a new Telegram message arrives."""
        if trade_db.is_message_already_processed(channel, text):
            print(f"[Duplicate Filter] Message from {channel} already processed. Skipping.")
            return

        trade_db.mark_message_processed(channel, text)

        parsed = SignalParser.parse(text)
        if not parsed["is_valid"]:
            print(f"[Signal Parser Ignored] {parsed['reason']}")
            return

        parsed["telegram_msg_id"] = str(message_id)
        pair = parsed["pair"]
        norm_sym = normalize_symbol(pair)
        side = parsed["side"].upper()

        print("\n" + "=" * 65)
        print(f"🎯 VALID TRADING SIGNAL DETECTED FROM {channel.upper()}")
        print(f"   Coin/Pair: {pair} | Side: {side}")
        print(f"   Entry: {parsed.get('entry_targets') or 'NONE'} | TP: {parsed.get('primary_tp')} | SL: {parsed.get('stop_loss')}")
        print(f"   Leverage Requested: {parsed.get('leverage') or 'Default'}")
        print("=" * 65)

        sym_lock = self._get_symbol_lock(norm_sym)
        async with sym_lock:
            # Periodic state & ledger reconciliation before evaluating a new signal
            if config.MARKET_TYPE == "futures":
                await asyncio.to_thread(self.reconcile_positions_and_ledger)

            # 3. Risk Management & Validation (Priority 1, 2, 4, 5)
            is_approved, reason, validated = await asyncio.to_thread(
                self.risk_manager.validate_and_adjust_signal, parsed
            )
            if not is_approved:
                print(f"❌ [Risk Check Rejected] {reason}")
                self._record_rejection(message_id, parsed, reason, text)
                TelegramAlertManager.send_alert(
                    f"⚠️ *Signal Skipped for {pair}*\n*Side*: {side}\n*Reason*: {reason}"
                )
                return

            # 4. Acquire Atomic SQLite Position Reservation Lock (Priority 2)
            owner_token = f"{uuid.uuid4().hex[:12]}"
            acquired, lock_reason = trade_db.acquire_position_reservation(
                symbol=norm_sym,
                side=side,
                owner_token=owner_token,
                max_reservations=config.MAX_OPEN_POSITIONS,
            )
            if not acquired:
                print(f"❌ [Atomic Lock Rejected] {lock_reason}")
                self._record_rejection(message_id, validated, lock_reason, text)
                TelegramAlertManager.send_alert(
                    f"⚠️ *Duplicate Signal Blocked for {pair}*\n*Reason*: {lock_reason}"
                )
                return

            order_type = validated["order_type"]
            qty = validated["quantity"]
            leverage = validated["leverage"]
            limit_price = validated.get("limit_price")
            intended_price = validated.get("intended_price")
            tp_price = validated.get("primary_tp")
            tp2_price = validated.get("take_profit_2")
            sl_price = validated.get("stop_loss")

            try:
                # 5. Immediate Pre-Order Re-Check (Priority 2: prevent race right before API call)
                if config.MARKET_TYPE == "futures":
                    existing_pos = await asyncio.to_thread(
                        self.client.get_futures_position, pair, "EXCHANGE_2", True
                    )
                    if existing_pos and existing_pos["_parsed_size"] > 0:
                        msg = (
                            f"Pre-order abort: live position already open for {norm_sym} "
                            f"({existing_pos['_parsed_side']} {existing_pos['_parsed_size']})."
                        )
                        print(f"❌ {msg}")
                        self._record_rejection(message_id, validated, msg, text)
                        trade_db.release_position_reservation(norm_sym, owner_token)
                        return

                    existing_open = await asyncio.to_thread(
                        self.client.get_open_futures_orders, pair, "EXCHANGE_2", True
                    )
                    if any(not o.get("reduce_only") for o in existing_open):
                        msg = f"Pre-order abort: pending entry order already open for {norm_sym}."
                        print(f"❌ {msg}")
                        self._record_rejection(message_id, validated, msg, text)
                        trade_db.release_position_reservation(norm_sym, owner_token)
                        return

                # 6. Submit Strict LIMIT / Configured Order (Priority 1)
                print(
                    f"⚡ [Order Execution] Submitting {order_type} {side} {qty} {pair} "
                    f"@ {limit_price or 'CMP'} ({leverage}x, risk=${validated.get('risk_usdt')})..."
                )
                if config.MARKET_TYPE == "futures":
                    order_res = await asyncio.to_thread(
                        self.client.create_futures_order,
                        symbol=pair,
                        side=side.lower(),
                        quantity=qty,
                        leverage=leverage,
                        order_type=order_type,
                        price=limit_price,
                    )
                    order_id = str(order_res.get("order_id") or order_res.get("id"))
                    trade_db.update_position_reservation(norm_sym, "PENDING_ENTRY", order_id=order_id, owner_token=owner_token)

                    # 7. Track Partial / Full Fills & Cancel Unfilled Remainder cleanly (Priority 1)
                    if order_type == "LIMIT":
                        fill_state = await asyncio.to_thread(
                            self.client.wait_and_reconcile_limit_order,
                            order_id=order_id,
                            symbol=pair,
                            ordered_qty=qty,
                        )
                    else:
                        order_detail = await asyncio.to_thread(self.client.get_futures_order, order_id)
                        exec_q = float(order_detail.get("exec_quantity") or qty)
                        avg_p = float(order_detail.get("avg_execution_price") or intended_price or 0)
                        fill_state = {
                            "outcome": "FILLED",
                            "order": order_detail,
                            "filled_qty": exec_q,
                            "unfilled_qty": max(0.0, qty - exec_q),
                            "avg_fill_price": avg_p,
                        }

                    outcome = fill_state["outcome"]
                    filled_qty = float(fill_state["filled_qty"] or 0)
                    unfilled_qty = float(fill_state["unfilled_qty"] or 0)
                    avg_fill_price = float(fill_state["avg_fill_price"] or intended_price or 0)
                    order_obj = fill_state.get("order", {})

                    if filled_qty <= 0 or outcome == "UNFILLED_CANCELLED":
                        print(f"⏱️ [LIMIT Cancelled Unfilled] {pair} {order_id} got 0 fills before timeout.")
                        trade_db.record_trade({
                            "telegram_msg_id": message_id,
                            "pair": pair,
                            "symbol": norm_sym,
                            "side": side,
                            "order_type": order_type,
                            "entry_price": intended_price,
                            "intended_price": intended_price,
                            "avg_fill_price": 0.0,
                            "primary_tp": tp_price,
                            "take_profit_2": tp2_price,
                            "stop_loss": sl_price,
                            "leverage": leverage,
                            "margin_inr": validated.get("margin_inr", 0),
                            "risk_usdt": validated.get("risk_usdt"),
                            "quantity": qty,
                            "exec_quantity": 0.0,
                            "unfilled_quantity": qty,
                            "order_id": order_id,
                            "status": "CANCELLED",
                            "reject_reason": "LIMIT order unfilled before timeout; cancelled cleanly.",
                            "raw_text": text,
                        })
                        trade_db.release_position_reservation(norm_sym, owner_token)
                        TelegramAlertManager.send_alert(
                            f"⏱️ *LIMIT Order Cancelled (Unfilled)*: `{pair}` ({side})\n"
                            f"• Limit Price: `{limit_price}` | Order ID: `{order_id}`"
                        )
                        return

                    # Filled (full or partial): promote DB reservation to OPEN
                    trade_db.update_position_reservation(norm_sym, "OPEN", order_id=order_id, owner_token=owner_token)

                    # Priority 4: Fee & Slippage calculation on actual entry fill
                    entry_acct = self.client.compute_fill_accounting(
                        symbol=pair,
                        side=side,
                        exec_qty=filled_qty,
                        fill_price=avg_fill_price,
                        intended_price=intended_price,
                        order_type=order_type,
                        raw_order_execution_fee=order_obj.get("execution_fee"),
                    )
                    trade_db.update_daily_risk_metrics(fees_delta=entry_acct["fee_usdt"])

                    # Priority 3: Place verified FULL SL + Explicit Reduce-Only LIMIT TPs strictly for filled_qty
                    exit_info = await asyncio.to_thread(
                        self.client.place_futures_exit_orders,
                        symbol=pair,
                        entry_side=side,
                        quantity=filled_qty,
                        tp1_price=tp_price,
                        tp2_price=tp2_price,
                        sl_price=sl_price,
                    )
                    print(
                        f"🛡️ [Exit Orders] Filled={filled_qty} | SL={exit_info.get('sl_order_id')} "
                        f"(verified={exit_info.get('sl_verified')}) | TP1={exit_info.get('tp1_order_id')} "
                        f"| TP2={exit_info.get('tp2_order_id')}"
                    )

                    if exit_info.get("emergency_closed") or not exit_info.get("sl_verified"):
                        err_msg = "; ".join(exit_info.get("errors") or ["Protective stop unverified"])
                        self.risk_manager.trip_circuit_breaker(f"SL protection failure on {norm_sym}: {err_msg}")
                        trade_db.record_trade({
                            "telegram_msg_id": message_id,
                            "pair": pair,
                            "symbol": norm_sym,
                            "side": side,
                            "order_type": order_type,
                            "entry_price": avg_fill_price,
                            "intended_price": intended_price,
                            "avg_fill_price": avg_fill_price,
                            "primary_tp": tp_price,
                            "take_profit_2": tp2_price,
                            "stop_loss": sl_price,
                            "leverage": leverage,
                            "margin_inr": validated.get("margin_inr", 0),
                            "risk_usdt": validated.get("risk_usdt"),
                            "quantity": qty,
                            "exec_quantity": filled_qty,
                            "unfilled_quantity": unfilled_qty,
                            "order_id": order_id,
                            "status": "EMERGENCY_CLOSED" if exit_info.get("emergency_closed") else "UNPROTECTED_HALTED",
                            "reject_reason": err_msg,
                            "raw_text": text,
                            "entry_fee_usdt": entry_acct["fee_usdt"],
                            "tax_usdt": entry_acct["tax_usdt"],
                            "slippage_usdt": entry_acct["slippage_usdt"],
                            "fee_source": entry_acct["fee_source"],
                        })
                        if exit_info.get("emergency_closed"):
                            trade_db.release_position_reservation(norm_sym, owner_token)
                        TelegramAlertManager.send_alert(
                            f"🚨 *PROTECTIVE STOP FAILURE ({pair})*\n"
                            f"Emergency Close: `{exit_info.get('emergency_closed')}`\n"
                            f"Circuit breaker tripped: `{err_msg}`"
                        )
                        return

                    trade_status = "PARTIALLY_FILLED_CANCELLED" if unfilled_qty > 0 else "EXECUTED"
                    trade_db.record_trade({
                        "telegram_msg_id": message_id,
                        "pair": pair,
                        "symbol": norm_sym,
                        "side": side,
                        "order_type": order_type,
                        "entry_price": avg_fill_price,
                        "intended_price": intended_price,
                        "avg_fill_price": avg_fill_price,
                        "primary_tp": tp_price,
                        "take_profit_2": tp2_price,
                        "stop_loss": sl_price,
                        "leverage": leverage,
                        "margin_inr": validated.get("margin_inr", 0),
                        "risk_usdt": validated.get("risk_usdt"),
                        "quantity": qty,
                        "exec_quantity": filled_qty,
                        "unfilled_quantity": unfilled_qty,
                        "order_id": order_id,
                        "sl_order_id": exit_info.get("sl_order_id"),
                        "tp1_order_id": exit_info.get("tp1_order_id"),
                        "tp2_order_id": exit_info.get("tp2_order_id"),
                        "status": trade_status,
                        "strategy": "Reduce-Only LIMIT TP1/TP2 + Verified Full SL" if tp2_price else "Reduce-Only LIMIT TP + Verified Full SL",
                        "maker_fee_rate": entry_acct["maker_fee_rate"],
                        "taker_fee_rate": entry_acct["taker_fee_rate"],
                        "entry_fee_usdt": entry_acct["fee_usdt"],
                        "tax_usdt": entry_acct["tax_usdt"],
                        "slippage_usdt": entry_acct["slippage_usdt"],
                        "fee_source": entry_acct["fee_source"],
                        "raw_text": text,
                    })
                    self.risk_manager.record_api_success()

                    mode_tag = "🔴 LIVE" if config.LIVE else "🟡 PAPER (SANDBOX)"
                    partial_note = f" (Partial: {filled_qty}/{qty})" if unfilled_qty > 0 else ""
                    TelegramAlertManager.send_alert(
                        f"🚀 *TRADE EXECUTED ON {config.EXCHANGE.upper()} ({mode_tag})*\n\n"
                        f"• *Pair*: `{pair}` | *Side*: `{side}` | *Type*: `{order_type}`\n"
                        f"• *Filled Qty*: `{filled_qty}`{partial_note} @ `{avg_fill_price} USDT`\n"
                        f"• *Leverage*: `{leverage}x` | *Max Risk*: `${validated.get('risk_usdt'):.4f} USDT`\n"
                        f"• *Entry Fee (est+tax)*: `${entry_acct['fee_usdt']:.5f} USDT`\n"
                        f"• *Reduce-Only LIMIT TP1*: `{tp_price}`"
                        + (f" | *TP2*: `{tp2_price}`" if tp2_price else "")
                        + f"\n• *Verified Full SL*: `{sl_price}`\n"
                        f"• *Order ID*: `{order_id}`"
                    )

                else:
                    order_res = await asyncio.to_thread(
                        self.client.create_spot_order,
                        symbol=pair,
                        side=side.lower(),
                        quantity=qty,
                        order_type=order_type.lower(),
                        price=limit_price,
                    )
                    order_id = str(order_res.get("order_id") or order_res.get("id"))
                    trade_db.record_trade({
                        "telegram_msg_id": message_id,
                        "pair": pair,
                        "symbol": norm_sym,
                        "side": side,
                        "order_type": order_type,
                        "entry_price": limit_price or validated.get("execution_price"),
                        "intended_price": intended_price,
                        "avg_fill_price": limit_price or validated.get("execution_price"),
                        "primary_tp": tp_price,
                        "stop_loss": sl_price,
                        "leverage": 1,
                        "margin_inr": validated.get("margin_inr", 0),
                        "quantity": qty,
                        "exec_quantity": qty,
                        "order_id": order_id,
                        "status": "EXECUTED",
                        "raw_text": text,
                    })
                    trade_db.release_position_reservation(norm_sym, owner_token)

            except Exception as e:
                print(f"❌ [Execution Error] Failed for {pair}: {e}")
                self.risk_manager.record_api_error(f"execute({norm_sym}): {e}")
                trade_db.release_position_reservation(norm_sym, owner_token)
                trade_db.record_trade({
                    "telegram_msg_id": message_id,
                    "pair": pair,
                    "symbol": norm_sym,
                    "side": side,
                    "order_type": order_type,
                    "entry_price": intended_price,
                    "intended_price": intended_price,
                    "primary_tp": tp_price,
                    "take_profit_2": tp2_price,
                    "stop_loss": sl_price,
                    "leverage": leverage,
                    "margin_inr": validated.get("margin_inr", 0),
                    "risk_usdt": validated.get("risk_usdt"),
                    "quantity": qty,
                    "order_id": None,
                    "status": "FAILED",
                    "reject_reason": str(e),
                    "raw_text": text,
                })
                TelegramAlertManager.send_alert(
                    f"❌ *Trade Execution Failed for {pair}*\n*Error*: {e}"
                )

    async def _reconcile_loop(self):
        while True:
            await asyncio.sleep(45)
            try:
                await asyncio.to_thread(self.reconcile_positions_and_ledger)
            except Exception as e:
                print(f"[Reconcile Loop Warning] {e}")

    async def run(self):
        """Start listener + background position/ledger reconciliation loop."""
        print("\n" + "=" * 65)
        print(f"🤖 TELEGRAM TO {config.EXCHANGE.upper()} 24/7 AUTOMATED TRADING BOT (HARDENED)")
        print(f"   Mode: {'🔴 LIVE TRADING' if config.LIVE else '🟡 PAPER TRADING (Safe Sandbox)'}")
        print(f"   Order Type: {config.ENTRY_ORDER_TYPE} (Timeout: {config.LIMIT_ORDER_TIMEOUT_SECONDS}s, NO MARKET fallback)")
        print(f"   Max Risk/Trade: {config.RISK_PER_TRADE_PCT}% equity | Daily Loss Cap: {config.DAILY_LOSS_LIMIT_PCT}%")
        print(f"   Max Concurrent Positions: {config.MAX_OPEN_POSITIONS} | Max Leverage: {config.MAX_LEVERAGE}x")
        print(f"   Telegram Listener: {config.TELEGRAM_MODE.upper()} MODE")
        print("=" * 65 + "\n")

        await asyncio.to_thread(self.reconcile_positions_and_ledger)
        reconcile_task = asyncio.create_task(self._reconcile_loop())
        try:
            if config.RUN_DURATION_MINUTES > 0:
                print(f"[Timer] Bot will run for {config.RUN_DURATION_MINUTES} minutes before scheduled auto-handoff.")
                try:
                    await asyncio.wait_for(
                        self.listener.start_listening(),
                        timeout=config.RUN_DURATION_MINUTES * 60,
                    )
                except asyncio.TimeoutError:
                    print("[Timer] Duration reached. Initiating graceful shutdown...")
                return

            await self.listener.start_listening()
        finally:
            reconcile_task.cancel()


def main():
    bot = TradingBotCoordinator()
    asyncio.run(bot.run())


if __name__ == "__main__":
    main()
