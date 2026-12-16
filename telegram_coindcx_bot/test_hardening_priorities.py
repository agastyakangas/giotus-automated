# telegram_coindcx_bot/test_hardening_priorities.py
"""Comprehensive tests covering Priorities 1-5 hardening of Bot 2."""

import os
import sys
import asyncio
import tempfile
import unittest
from decimal import Decimal
from unittest.mock import patch

if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.dirname(__file__))

import config
import trade_db
from coinswitch_client import CoinSwitchClient
from risk_manager import RiskManager
from bot_runner import TradingBotCoordinator


class FakeExchangeClient(CoinSwitchClient):
    """Deterministic fake client exercising live code paths without hitting CoinSwitch HTTP."""

    def __init__(self, equity=200.0, available=200.0, ticker_price=100.0):
        super().__init__(api_key="00" * 32, secret_key="11" * 32, sandbox=False)
        self._instrument_cache = {
            "XRPUSDT": {
                "min_base_quantity": "10.0",
                "base_quantity_step_size": "0.1",
                "quantity_precision": 1,
                "price_precision": 4,
                "quote_asset_precision": 4,
                "min_leverage": "1",
                "max_leverage": "100",
                "maker_fee_rate": "0.00024",
                "taker_fee_rate": "0.00065",
            },
            "BTCUSDT": {
                "min_base_quantity": "0.001",
                "base_quantity_step_size": "0.001",
                "quantity_precision": 3,
                "price_precision": 2,
                "quote_asset_precision": 1,
                "min_leverage": "1",
                "max_leverage": "150",
                "maker_fee_rate": "0.00024",
                "taker_fee_rate": "0.00065",
            },
            "SOLUSDT": {
                "min_base_quantity": "0.1",
                "base_quantity_step_size": "0.1",
                "quantity_precision": 1,
                "price_precision": 3,
                "quote_asset_precision": 3,
                "min_leverage": "1",
                "max_leverage": "100",
                "maker_fee_rate": "0.00024",
                "taker_fee_rate": "0.00065",
            },
        }
        self.fake_equity = equity
        self.fake_available = available
        self.fake_price = ticker_price
        self.fake_positions = []
        self.fake_orders = {}
        self.fake_closed = []
        self.fake_txns = []
        self.requests_log = []
        self.fail_positions = False
        self.return_mismatched_order_type = None
        self.fail_sl_order = False
        self.partial_fill_qty = None
        self.unfilled_timeout = False

    def fetch_ticker(self, symbol):
        return {"last": self.fake_price}

    def _request(self, method, endpoint, params=None, json_body=None):
        self.requests_log.append((method, endpoint, params, json_body))
        if endpoint == "/trade/api/v2/futures/wallet_balance":
            return {
                "data": {
                    "base_asset_balances": [{
                        "base_asset": "USDT",
                        "balances": {
                            "total_balance": str(self.fake_equity),
                            "total_available_balance": str(self.fake_available),
                            "total_blocked_balance": str(max(0.0, self.fake_equity - self.fake_available)),
                        },
                    }]
                }
            }
        if endpoint == "/trade/api/v2/futures/positions":
            if self.fail_positions:
                raise RuntimeError("Simulated 503 positions outage")
            return {"data": list(self.fake_positions)}
        if endpoint == "/trade/api/v2/futures/leverage":
            return {"data": {"ok": True}}
        if endpoint == "/trade/api/v2/futures/order":
            if method == "POST":
                o_type = json_body["order_type"]
                if self.fail_sl_order and o_type == "STOP_MARKET":
                    raise RuntimeError("Simulated SL rejection")
                if not json_body.get("reduce_only") and self.return_mismatched_order_type:
                    returned_type = self.return_mismatched_order_type
                else:
                    returned_type = o_type
                oid = f"ord-{len(self.fake_orders) + 1}"
                qty = float(json_body["quantity"])
                if not json_body.get("reduce_only"):
                    if self.unfilled_timeout:
                        status, exec_qty = "RAISED", 0.0
                    elif self.partial_fill_qty is not None:
                        status, exec_qty = "PARTIALLY_EXECUTED", float(self.partial_fill_qty)
                    else:
                        status, exec_qty = "EXECUTED", qty
                    fill_px = float(json_body.get("price") or self.fake_price)
                    if exec_qty > 0:
                        self.fake_positions.append({
                            "symbol": json_body["symbol"],
                            "position_side": "LONG" if json_body["side"] == "BUY" else "SHORT",
                            "position_size": str(exec_qty),
                            "avg_entry_price": str(fill_px),
                            "unrealised_pnl": "0",
                        })
                else:
                    status, exec_qty = "RAISED", 0.0
                    fill_px = 0.0
                    if o_type == "MARKET":
                        # Emergency close clears position
                        self.fake_positions = [p for p in self.fake_positions if p["symbol"] != json_body["symbol"]]
                        status, exec_qty = "EXECUTED", qty

                order_rec = {
                    "order_id": oid,
                    "symbol": json_body["symbol"],
                    "side": json_body["side"],
                    "order_type": returned_type,
                    "status": status,
                    "quantity": str(qty),
                    "exec_quantity": str(exec_qty),
                    "price": str(json_body.get("price") or 0),
                    "trigger_price": str(json_body.get("trigger_price") or 0),
                    "avg_execution_price": str(fill_px),
                    "execution_fee": "2.50",  # INR-scaled string from EXCHANGE_2
                    "reduce_only": bool(json_body.get("reduce_only")),
                }
                self.fake_orders[oid] = order_rec
                return {"data": {"order_id": oid, "order": order_rec}}
            if method == "GET":
                oid = params["order_id"]
                return {"data": {"order": dict(self.fake_orders[oid])}}
            if method == "DELETE":
                oid = json_body["order_id"]
                if oid in self.fake_orders:
                    self.fake_orders[oid]["status"] = "CANCELLED"
                return {"data": {"order_id": oid, "status": "CANCELLED"}}
        if endpoint == "/trade/api/v2/futures/orders/open":
            sym = (json_body or {}).get("symbol")
            ords = [
                dict(o) for o in self.fake_orders.values()
                if o["status"] in ("RAISED", "PARTIALLY_EXECUTED")
                and (not sym or o["symbol"] == sym)
            ]
            return {"data": {"orders": ords}}
        if endpoint == "/trade/api/v2/futures/orders/closed":
            sym = (json_body or {}).get("symbol")
            return {"data": {"orders": [o for o in self.fake_closed if o["symbol"] == sym]}}
        if endpoint == "/trade/api/v2/futures/transactions":
            return {"data": list(self.fake_txns)}
        raise AssertionError(f"Unexpected endpoint in test: {method} {endpoint}")


class HardeningPriorityTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.orig_db = config.DB_PATH
        self.orig_live = config.LIVE
        self.orig_order_type = config.ENTRY_ORDER_TYPE
        self.orig_timeout = config.LIMIT_ORDER_TIMEOUT_SECONDS
        self.orig_poll = config.LIMIT_POLL_INTERVAL_SECONDS
        self.orig_max_pos = config.MAX_OPEN_POSITIONS
        self.orig_max_lev = config.MAX_LEVERAGE
        self.orig_risk_pct = config.RISK_PER_TRADE_PCT
        self.orig_daily_loss = config.DAILY_LOSS_LIMIT_PCT

        config.DB_PATH = os.path.join(self.tmpdir.name, "test_trades.db")
        config.LIVE = True
        config.ENTRY_ORDER_TYPE = "LIMIT"
        config.LIMIT_ORDER_TIMEOUT_SECONDS = 0
        config.LIMIT_POLL_INTERVAL_SECONDS = 0.01
        config.MAX_OPEN_POSITIONS = 2
        config.MAX_LEVERAGE = 2
        config.RISK_PER_TRADE_PCT = Decimal("0.5")
        config.DAILY_LOSS_LIMIT_PCT = Decimal("2.0")
        trade_db.init_db()

    def tearDown(self):
        config.DB_PATH = self.orig_db
        config.LIVE = self.orig_live
        config.ENTRY_ORDER_TYPE = self.orig_order_type
        config.LIMIT_ORDER_TIMEOUT_SECONDS = self.orig_timeout
        config.LIMIT_POLL_INTERVAL_SECONDS = self.orig_poll
        config.MAX_OPEN_POSITIONS = self.orig_max_pos
        config.MAX_LEVERAGE = self.orig_max_lev
        config.RISK_PER_TRADE_PCT = self.orig_risk_pct
        config.DAILY_LOSS_LIMIT_PCT = self.orig_daily_loss
        self.tmpdir.cleanup()

    # --- PRIORITY 1 TESTS ---
    def test_p1_rejects_cmp_signal_without_market_fallback(self):
        client = FakeExchangeClient(equity=500.0, available=500.0, ticker_price=50.0)
        rm = RiskManager(client)
        approved, reason, _ = rm.validate_and_adjust_signal({
            "pair": "SOL/USDT",
            "side": "buy",
            "entry_targets": [],
            "take_profits": [52.0],
            "stop_loss": 49.0,
            "leverage": 10,
        })
        self.assertFalse(approved)
        self.assertIn("refusing MARKET fallback", reason)
        order_calls = [r for r in client.requests_log if "/futures/order" in r[1]]
        self.assertEqual(len(order_calls), 0)

    def test_p2_concurrent_asyncio_duplicate_signals(self):
        client = FakeExchangeClient(equity=1000.0, available=1000.0, ticker_price=50.0)
        bot = TradingBotCoordinator(client=client)
        msg1 = "SOL/USDT LONG\nEntry: 50.0\nTP1: 52.0\nSL: 47.0\nLev: 2x"
        msg2 = "SOL/USDT LONG #signal2\nEntry: 50.0\nTP1: 52.0\nSL: 47.0\nLev: 2x"

        async def _fire():
            await asyncio.gather(
                bot.process_incoming_message(msg1, "ch", 10),
                bot.process_incoming_message(msg2, "ch", 11),
            )

        with patch("telegram_listener.TelegramAlertManager.send_alert"):
            asyncio.run(_fire())
        rows = trade_db.get_recent_trades(10)
        executed = [r for r in rows if r["status"] == "EXECUTED"]
        rejected = [r for r in rows if r["status"] == "REJECTED"]
        self.assertEqual(len(executed), 1)
        self.assertEqual(len(rejected), 1)

    def test_p3_and_p4_reconcile_partial_then_full_close_and_excel(self):
        client = FakeExchangeClient(equity=1000.0, available=1000.0, ticker_price=50.0)
        bot = TradingBotCoordinator(client=client)
        msg = "SOL/USDT LONG\nEntry: 50.0\nTP1: 52.0\nTP2: 54.0\nSL: 47.0\nLev: 2x"
        with patch("telegram_listener.TelegramAlertManager.send_alert"):
            asyncio.run(bot.process_incoming_message(msg, "ch", 20))

        # Simulate TP1 partial close: live position drops from 1.6 to 0.8 while STOP_MARKET remains
        client.fake_positions[0]["position_size"] = "0.8"
        s_part = bot.reconcile_positions_and_ledger()
        self.assertEqual(s_part["mismatches"], [])
        row_part = trade_db.get_recent_trades(1)[0]
        self.assertAlmostEqual(row_part["exec_quantity"], 0.8)

        # Simulate TP2 full close + ledger funding fee
        client.fake_positions = []
        client.fake_closed = [{
            "order_id": "exit-tp2",
            "symbol": "SOLUSDT",
            "side": "SELL",
            "status": "EXECUTED",
            "order_type": "LIMIT",
            "exec_quantity": "0.8",
            "avg_execution_price": "54.0",
            "execution_fee": "1.25",
            "realised_pnl": "3.20",
            "reduce_only": True,
            "updated_at": 9999999999,
        }]
        client.fake_txns = [
            {"symbol": "SOLUSDT", "type": "FUNDING_FEE", "quote_asset": "USDT", "amount": "0.01"}
        ]
        s_closed = bot.reconcile_positions_and_ledger()
        self.assertEqual(s_closed["closed_reconciled"], 1)
        row_closed = trade_db.get_recent_trades(1)[0]
        self.assertEqual(row_closed["status"], "CLOSED")
        self.assertAlmostEqual(row_closed["gross_pnl_usdt"], 3.20)
        self.assertGreater(row_closed["entry_fee_usdt"], 0)
        self.assertGreater(row_closed["exit_fee_usdt"], 0)
        self.assertAlmostEqual(row_closed["funding_fee_usdt"], 0.01)
        self.assertLess(row_closed["net_pnl_usdt"], 3.20)
        self.assertEqual(len(trade_db.list_active_reservations()), 0)

        import export_trades_excel
        out_xlsx = os.path.join(self.tmpdir.name, "test_report.xlsx")
        export_trades_excel.DB_PATH = config.DB_PATH
        export_trades_excel.ROOT_REPORT_PATH = os.path.join(self.tmpdir.name, "root_report.xlsx")
        res_path = export_trades_excel.generate_excel_report(out_xlsx)
        self.assertTrue(os.path.exists(res_path))

    def test_p1_rejects_invalid_limit_price_in_client(self):
        client = FakeExchangeClient()
        with self.assertRaises(ValueError):
            client.create_futures_order("SOLUSDT", "BUY", 1.0, leverage=2, order_type="LIMIT", price=None)

    def test_p1_verifies_returned_order_type_and_rejects_mismatch(self):
        client = FakeExchangeClient()
        client.return_mismatched_order_type = "MARKET"
        with self.assertRaises(RuntimeError) as ctx:
            client.create_futures_order("SOLUSDT", "BUY", 1.0, leverage=2, order_type="LIMIT", price=50.0)
        self.assertIn("ORDER_TYPE_MISMATCH", str(ctx.exception))

    def test_p1_unfilled_limit_cancelled_never_places_tpsl(self):
        client = FakeExchangeClient(equity=1000.0, available=1000.0, ticker_price=50.0)
        client.unfilled_timeout = True
        bot = TradingBotCoordinator(client=client)
        msg = "SOL/USDT LONG\nLev: 10x\nEntry: 49.8\nTP1: 52.0\nTP2: 54.0\nSL: 48.0"
        with patch("telegram_listener.TelegramAlertManager.send_alert"):
            asyncio.run(bot.process_incoming_message(msg, "ch", 1))
        rows = trade_db.get_recent_trades(5)
        self.assertEqual(rows[0]["status"], "CANCELLED")
        self.assertEqual(rows[0]["exec_quantity"], 0.0)
        self.assertEqual(len(trade_db.list_active_reservations()), 0)

    def test_p1_and_p3_partial_fill_protects_only_filled_qty_with_limit_tps_and_full_sl(self):
        client = FakeExchangeClient(equity=1000.0, available=1000.0, ticker_price=50.0)
        client.partial_fill_qty = 0.8
        bot = TradingBotCoordinator(client=client)
        msg = "SOL/USDT LONG\nLev: 10x\nEntry: 50.0\nTP1: 52.0\nTP2: 54.0\nSL: 47.0"
        with patch("telegram_listener.TelegramAlertManager.send_alert"):
            asyncio.run(bot.process_incoming_message(msg, "ch", 2))
        rows = trade_db.get_recent_trades(5)
        self.assertEqual(rows[0]["status"], "PARTIALLY_FILLED_CANCELLED")
        self.assertAlmostEqual(rows[0]["exec_quantity"], 0.8)
        self.assertEqual(rows[0]["leverage"], 2)  # capped at MAX_LEVERAGE=2

        # Verify exit orders: STOP_MARKET for full 0.8 + reduce_only LIMIT for 0.4 + 0.4, ZERO TAKE_PROFIT_MARKET!
        posted_exits = [
            b for m, ep, _, b in client.requests_log
            if m == "POST" and ep == "/trade/api/v2/futures/order" and b.get("reduce_only")
        ]
        types = [b["order_type"] for b in posted_exits]
        self.assertNotIn("TAKE_PROFIT_MARKET", types)
        self.assertEqual(types, ["STOP_MARKET", "LIMIT", "LIMIT"])
        self.assertAlmostEqual(posted_exits[0]["quantity"], 0.8)
        self.assertAlmostEqual(posted_exits[1]["quantity"], 0.4)
        self.assertAlmostEqual(posted_exits[2]["quantity"], 0.4)

    # --- PRIORITY 2 TESTS ---
    def test_p2_parses_position_size_and_blocks_duplicate_and_api_outage_fails_closed(self):
        client = FakeExchangeClient(equity=500.0, available=500.0, ticker_price=50.0)
        client.fake_positions = [{"symbol": "SOLUSDT", "position_side": "LONG", "position_size": "1.5"}]
        rm = RiskManager(client)
        ok, reason, _ = rm.validate_and_adjust_signal({
            "pair": "SOL/USDT", "side": "buy", "entry_targets": [50.0], "take_profits": [52.0], "stop_loss": 48.0
        })
        self.assertFalse(ok)
        self.assertIn("position_size=1.5", reason)

        # Fail closed when /futures/positions throws!
        client.fake_positions = []
        client.fail_positions = True
        ok2, reason2, _ = rm.validate_and_adjust_signal({
            "pair": "SOL/USDT", "side": "buy", "entry_targets": [50.0], "take_profits": [52.0], "stop_loss": 48.0
        })
        self.assertFalse(ok2)
        self.assertIn("Could not verify exchange positions", reason2)

    def test_p2_atomic_reservation_blocks_concurrent_duplicate_signals(self):
        ok1, _ = trade_db.acquire_position_reservation("SOLUSDT", "BUY", "tok1", max_reservations=2)
        ok2, reason2 = trade_db.acquire_position_reservation("SOLUSDT", "BUY", "tok2", max_reservations=2)
        self.assertTrue(ok1)
        self.assertFalse(ok2)
        self.assertIn("Atomic DB lock active", reason2)

    # --- PRIORITY 3 & 5 CIRCUIT BREAKER ---
    def test_p3_sl_failure_triggers_emergency_close_and_circuit_breaker(self):
        client = FakeExchangeClient(equity=1000.0, available=1000.0, ticker_price=50.0)
        client.fail_sl_order = True
        bot = TradingBotCoordinator(client=client)
        msg = "SOL/USDT LONG\nEntry: 50.0\nTP1: 52.0\nSL: 47.0\nLev: 2x"
        with patch("telegram_listener.TelegramAlertManager.send_alert"):
            asyncio.run(bot.process_incoming_message(msg, "ch", 3))
        rows = trade_db.get_recent_trades(5)
        self.assertEqual(rows[0]["status"], "EMERGENCY_CLOSED")
        self.assertEqual(len(client.fake_positions), 0)  # Flattened!
        tripped, _ = RiskManager.is_circuit_breaker_tripped()
        self.assertTrue(tripped)

    # --- PRIORITY 4 FEE ACCOUNTING ---
    def test_p4_instrument_fee_rates_and_inr_execution_fee_sanity(self):
        client = FakeExchangeClient()
        acct = client.compute_fill_accounting(
            symbol="SOLUSDT",
            side="BUY",
            exec_qty=1.0,
            fill_price=100.5,
            intended_price=100.0,
            order_type="LIMIT",
            raw_order_execution_fee="2.50",  # EXCHANGE_2 INR-scaled string
        )
        # Maker rate from instrument_info = 0.00024 -> 100.5 * 0.00024 * 1.18 = 0.0284616 USDT (NOT 2.50 USDT!)
        self.assertAlmostEqual(acct["maker_fee_rate"], 0.00024)
        self.assertAlmostEqual(acct["fee_usdt"], 100.5 * 0.00024 * 1.18, places=6)
        self.assertAlmostEqual(acct["slippage_usdt"], 0.5, places=6)
        self.assertAlmostEqual(acct["api_exec_fee_as_inr_converted_usdt"], 2.50 / 102.0, places=5)

    # --- PRIORITY 5 EQUITY SIZING & DAILY LOSS LIMIT ---
    def test_p5_strict_equity_risk_sizing_rejects_oversized_min_lot(self):
        # At $18.61 equity and 0.5% risk ($0.093), BTC min_qty=0.001 ($42.63 notional) MUST be rejected!
        client = FakeExchangeClient(equity=18.61, available=15.67, ticker_price=42628.0)
        rm = RiskManager(client)
        ok, reason, _ = rm.validate_and_adjust_signal({
            "pair": "BTC/USDT", "side": "buy", "entry_targets": [42628.0], "take_profits": [43200.0], "stop_loss": 42000.0
        })
        self.assertFalse(ok)
        self.assertIn("Risk-based sizing rejected", reason)

    def test_p5_daily_loss_limit_halts_trading(self):
        client = FakeExchangeClient(equity=100.0, available=100.0, ticker_price=50.0)
        trade_db.get_or_init_daily_risk_state(100.0)
        client.fake_equity = 97.5  # 2.5% drawdown >= 2.0% DAILY_LOSS_LIMIT_PCT
        client.fake_available = 97.5
        rm = RiskManager(client)
        ok, reason, _ = rm.validate_and_adjust_signal({
            "pair": "SOL/USDT", "side": "buy", "entry_targets": [50.0], "take_profits": [52.0], "stop_loss": 48.0
        })
        self.assertFalse(ok)
        self.assertIn("Daily loss limit", reason)


if __name__ == "__main__":
    unittest.main(verbosity=2)
