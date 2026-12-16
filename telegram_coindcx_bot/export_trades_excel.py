# telegram_coindcx_bot/export_trades_excel.py
"""Generates a professional Excel (.xlsx) report from the trading bot's database.
Calculates profit/loss targets, fees, leverage, margins, risk-to-reward ratios, and execution metrics.
"""

import os
import sys

if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

import sqlite3
import pandas as pd
from datetime import datetime
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

sys.path.insert(0, os.path.dirname(__file__))
import config

DB_PATH = config.DB_PATH
REPORT_PATH = os.path.join(os.path.dirname(__file__), "trading_report.xlsx")
ROOT_REPORT_PATH = os.path.join(os.path.dirname(__file__), "..", "trading_report.xlsx")


def generate_excel_report(output_file: str = REPORT_PATH) -> str:
    """Read trades from SQLite database, compute financial metrics, and format an Excel workbook."""
    if not os.path.exists(DB_PATH):
        raise FileNotFoundError(f"Database not found at {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    trades_df = pd.read_sql_query("SELECT * FROM trades ORDER BY id ASC", conn)
    conn.close()

    if trades_df.empty:
        print("[Notice] No trades recorded in database yet.")
        return ""

    # Process and compute columns
    records = []
    rejections = []

    default_taker_rate = 0.00065  # CoinSwitch EXCHANGE_2 USDT perpetual taker fallback
    default_maker_rate = 0.00024  # CoinSwitch EXCHANGE_2 USDT perpetual maker fallback
    tax_mult = 1.0 + float(config.ESTIMATED_TAX_RATE)
    inr_rate = float(config.INR_TO_USDT_RATE)

    def _f(row_obj, key, default=0.0):
        return float(row_obj[key]) if key in row_obj and pd.notna(row_obj[key]) else default

    for _, row in trades_df.iterrows():
        tid = row["id"]
        pair = row["pair"]
        side = str(row["side"]).upper()
        status = row["status"]
        order_type = str(row["order_type"]).upper() if "order_type" in row and pd.notna(row["order_type"]) else "MARKET"
        entry = row["entry_price"]
        tp = row["take_profit"]
        tp2 = row["take_profit_2"] if "take_profit_2" in row and pd.notna(row["take_profit_2"]) else None
        sl = row["stop_loss"]
        lev = row["leverage"] or config.DEFAULT_LEVERAGE
        margin_inr = row["margin_inr"] or 0.0
        qty = _f(row, "exec_quantity") or _f(row, "quantity")
        order_id = row["order_id"] or "N/A"
        reason = row["reject_reason"] or ""
        created_at = row["created_at"]
        strategy = row["strategy"] if "strategy" in row and pd.notna(row["strategy"]) else ("Reduce-Only LIMIT TP" if tp2 else "Single TP")

        # Parse timestamp
        try:
            dt = datetime.strptime(str(created_at).split(".")[0], "%Y-%m-%d %H:%M:%S")
            time_str = dt.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            time_str = str(created_at)

        if status in ("REJECTED", "FAILED", "CANCELLED"):
            rejections.append({
                "Trade ID": tid,
                "Time": time_str,
                "Pair": pair,
                "Side": side,
                "Status": status,
                "Order Type": order_type,
                "Signal Entry": entry,
                "TP": tp,
                "SL": sl,
                "Leverage": f"{lev}x",
                "Rejection / Cancel Reason": reason,
                "Raw Signal": str(row["raw_text"])[:100] + "..." if row["raw_text"] else ""
            })
            continue

        # Priority 4 Financial Calculations (USDT-denominated instrument rates + ledger fees/funding/tax/slippage)
        notional_usdt = round(qty * entry, 4) if entry and qty else 0.0
        maker_rate = _f(row, "maker_fee_rate", default_maker_rate)
        taker_rate = _f(row, "taker_fee_rate", default_taker_rate)
        applied_entry_rate = maker_rate if order_type == "LIMIT" else taker_rate

        entry_fee_usdt = _f(row, "entry_fee_usdt")
        if entry_fee_usdt <= 0 and notional_usdt > 0:
            entry_fee_usdt = notional_usdt * applied_entry_rate * tax_mult
        exit_fee_usdt = _f(row, "exit_fee_usdt")
        funding_fee_usdt = _f(row, "funding_fee_usdt")
        slippage_usdt = _f(row, "slippage_usdt")
        gross_pnl_usdt = _f(row, "gross_pnl_usdt")
        total_fee_usdt = round(entry_fee_usdt + exit_fee_usdt, 6)
        net_pnl_usdt = _f(row, "net_pnl_usdt") if _f(row, "gross_pnl_usdt") != 0 else round(gross_pnl_usdt - total_fee_usdt - funding_fee_usdt, 6)
        fee_usdt = total_fee_usdt
        fee_inr = round(total_fee_usdt * inr_rate, 2)

        profit_usdt = 0.0
        profit_inr = 0.0
        profit_pct = 0.0
        profit_tp1_inr = 0.0
        profit_tp2_inr = 0.0
        loss_usdt = 0.0
        loss_inr = 0.0
        loss_pct = 0.0
        rr_ratio = 0.0

        if entry and qty:
            qty_half = qty / 2.0 if tp2 else qty
            if side == "BUY" or side == "LONG":
                if tp:
                    p1_u = (tp - entry) * qty_half
                    profit_tp1_inr = round(p1_u * inr_rate, 2)
                    profit_usdt += p1_u
                if tp2:
                    p2_u = (tp2 - entry) * qty_half
                    profit_tp2_inr = round(p2_u * inr_rate, 2)
                    profit_usdt += p2_u

                profit_inr = round(profit_usdt * inr_rate, 2)
                profit_pct = round((profit_inr / margin_inr) * 100, 1) if margin_inr else 0.0

                if sl:
                    loss_usdt = round((entry - sl) * qty, 4)
                    loss_inr = round(loss_usdt * inr_rate, 2)
                    loss_pct = round((loss_inr / margin_inr) * 100, 1) if margin_inr else 0.0

            elif side == "SELL" or side == "SHORT":
                if tp:
                    p1_u = (entry - tp) * qty_half
                    profit_tp1_inr = round(p1_u * inr_rate, 2)
                    profit_usdt += p1_u
                if tp2:
                    p2_u = (entry - tp2) * qty_half
                    profit_tp2_inr = round(p2_u * inr_rate, 2)
                    profit_usdt += p2_u

                profit_inr = round(profit_usdt * inr_rate, 2)
                profit_pct = round((profit_inr / margin_inr) * 100, 1) if margin_inr else 0.0

                if sl:
                    loss_usdt = round((sl - entry) * qty, 4)
                    loss_inr = round(loss_usdt * inr_rate, 2)
                    loss_pct = round((loss_inr / margin_inr) * 100, 1) if margin_inr else 0.0

            if loss_usdt > 0:
                rr_ratio = round(profit_usdt / loss_usdt, 2)

        records.append({
            "Trade ID": tid,
            "Date / Time": time_str,
            "Pair": pair,
            "Side": side,
            "Order Type": order_type,
            "Strategy": strategy,
            "Status": status,
            "Leverage": f"{lev}x",
            "Margin (INR)": margin_inr,
            "Notional Value (USDT)": notional_usdt,
            "Quantity": qty,
            "Entry Price ($)": entry,
            "Take Profit 1 ($)": tp,
            "Take Profit 2 ($)": tp2 or "N/A",
            "Stop Loss ($)": sl,
            "Entry Fee (USDT)": round(entry_fee_usdt, 6),
            "Exit Fee (USDT)": round(exit_fee_usdt, 6),
            "Funding (USDT)": round(funding_fee_usdt, 6),
            "Slippage (USDT)": round(slippage_usdt, 6),
            "Total Fee (USDT)": fee_usdt,
            "Est. Fee (INR)": fee_inr,
            "Gross PnL (USDT)": round(gross_pnl_usdt, 6),
            "Net PnL (USDT)": round(net_pnl_usdt, 6),
            "Fee Source": row["fee_source"] if "fee_source" in row and pd.notna(row["fee_source"]) else "INSTRUMENT_RATE",
            "TP1 Profit 50% (INR)": profit_tp1_inr if tp2 else "N/A",
            "TP2 Profit 50% (INR)": profit_tp2_inr if tp2 else "N/A",
            "Total Target Profit (INR)": profit_inr,
            "Target Return (%)": f"+{profit_pct}%" if profit_pct > 0 else "0%",
            "Max Risk (INR)": f"-{loss_inr}",
            "Risk %": f"-{loss_pct}%" if loss_pct > 0 else "0%",
            "Risk:Reward": f"1:{rr_ratio}" if rr_ratio > 0 else "N/A",
            "Order ID": order_id
        })

    # Create Excel Writer with styling
    with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
        # Sheet 1: Executed Trades
        if records:
            df_exec = pd.DataFrame(records)
            df_exec.to_excel(writer, sheet_name="Executed Trades", index=False)
        else:
            pd.DataFrame([{"Message": "No executed trades yet"}]).to_excel(writer, sheet_name="Executed Trades", index=False)

        # Sheet 2: Rejections & Skipped Signals
        if rejections:
            df_rej = pd.DataFrame(rejections)
            df_rej.to_excel(writer, sheet_name="Skipped Signals", index=False)

        # Sheet 3: Performance Summary
        if records:
            total_trades = len(records)
            total_margin = sum(r["Margin (INR)"] for r in records)
            total_fee = sum(r["Est. Fee (INR)"] for r in records)
            total_pot_profit = sum(r.get("Total Target Profit (INR)", 0) for r in records)
            summary_data = [
                {"Metric": "Exchange", "Value": config.EXCHANGE.upper()},
                {"Metric": "Trading Mode", "Value": "LIVE" if config.LIVE else "PAPER (Simulation)"},
                {"Metric": "Total Orders Placed", "Value": total_trades},
                {"Metric": "Total Margin Deployed (INR)", "Value": f"₹{total_margin:,.2f}"},
                {"Metric": "Total Est. Exchange Fees (INR)", "Value": f"₹{total_fee:,.2f}"},
                {"Metric": "Total Potential Target Profit (INR)", "Value": f"₹{total_pot_profit:,.2f}"},
                {"Metric": "Average Leverage", "Value": f"{config.MAX_LEVERAGE}x"},
                {"Metric": "Signals Skipped by Risk Guard", "Value": len(rejections)}
            ]
            pd.DataFrame(summary_data).to_excel(writer, sheet_name="Performance Summary", index=False)

    # Apply professional styling via openpyxl
    import openpyxl
    wb = openpyxl.load_workbook(output_file)

    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
    cell_font = Font(name="Segoe UI", size=10)
    thin_border = Border(
        left=Side(style='thin', color='D9D9D9'),
        right=Side(style='thin', color='D9D9D9'),
        top=Side(style='thin', color='D9D9D9'),
        bottom=Side(style='thin', color='D9D9D9')
    )

    for ws in wb.worksheets:
        ws.views.sheetView[0].showGridLines = True
        for col_idx, col in enumerate(ws.columns, 1):
            max_len = 0
            for row_idx, cell in enumerate(col, 1):
                cell.font = cell_font
                cell.border = thin_border
                if row_idx == 1:
                    cell.fill = header_fill
                    cell.font = header_font
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                val_str = str(cell.value or "")
                if len(val_str) > max_len:
                    max_len = len(val_str)
            col_letter = get_column_letter(col_idx)
            ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

    wb.save(output_file)
    wb.save(ROOT_REPORT_PATH)
    print(f"✅ Excel report generated successfully at: {output_file}")
    return output_file


if __name__ == "__main__":
    out = generate_excel_report()
    print(f"Report path: {out}")
