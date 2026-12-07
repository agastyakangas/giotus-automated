# expert_bot/analytics.py
"""7-Day Rolling Performance Analytics & Expert Leaderboard.
Generates comprehensive analysis over any 7-day period:
- Win Rate & Accuracy (%)
- Total Calls vs Executed Calls
- Net Profit / Loss (INR)
- Risk / Reward analysis
- Best and worst trades per expert
"""

import datetime
import db


def display_7day_analytics():
    stats = db.get_expert_stats_7d()
    print("\n" + "=" * 80)
    print(" [REPORT] 7-DAY EXPERT CALLS ACCURACY & PERFORMANCE REPORT")
    print("=" * 80)
    
    if not stats:
        print("  No expert trades recorded in the last 7 days yet.")
        print("  Execute expert calls via `execute_signal.py` to begin data collection.")
        print("=" * 80 + "\n")
        return

    header = f"{'Expert Name':<16} | {'Calls':<6} | {'Wins':<5} | {'Loss':<5} | {'Active':<6} | {'Accuracy':<9} | {'Net PnL (INR)':<13} | {'Avg ROI'}"
    print(header)
    print("-" * 80)

    total_calls_all = 0
    total_wins_all = 0
    total_losses_all = 0
    total_net_pnl = 0.0

    for s in stats:
        expert = s["expert_name"]
        calls = s["total_calls"]
        wins = s["wins"]
        losses = s["losses"]
        active = s["active"]
        acc = f"{s['win_rate']}%"
        pnl = f"INR {s['net_pnl_inr']:+.2f}"
        roi = f"{s['avg_roi_pct']:+.1f}%"

        total_calls_all += calls
        total_wins_all += wins
        total_losses_all += losses
        total_net_pnl += s["net_pnl_inr"]

        print(f"{expert:<16} | {calls:<6} | {wins:<5} | {losses:<5} | {active:<6} | {acc:<9} | {pnl:<13} | {roi}")

    print("-" * 80)
    overall_closed = total_wins_all + total_losses_all
    overall_acc = round((total_wins_all / overall_closed * 100), 2) if overall_closed > 0 else 0.0
    print(f"{'OVERALL TOTALS':<16} | {total_calls_all:<6} | {total_wins_all:<5} | {total_losses_all:<5} | {'--':<6} | {overall_acc}%{'':<3} | INR {total_net_pnl:+.2f}")
    print("=" * 80)

    # Detailed Expert Breakdown
    print("\n[INSIGHTS] DETAILED EXPERT INSIGHTS:")
    for s in stats:
        print(f"\n  -> Expert: {s['expert_name']}")
        print(f"     Total Trades: {s['total_calls']} (Active: {s['active']}, Closed: {s['wins'] + s['losses']})")
        print(f"     Accuracy / Win Rate: {s['win_rate']}%")
        print(f"     Net Realized Profit/Loss: INR {s['net_pnl_inr']}")
        print(f"     Best Trade: INR {s.get('best_trade_pnl') or 0.0:+.2f} | Worst Trade: INR {s.get('worst_trade_pnl') or 0.0:+.2f}")
    print("\n" + "=" * 80 + "\n")


def display_recent_trades(limit=10):
    conn = db.get_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT id, timestamp, expert_name, symbol, side, entry_price, exit_price, status, pnl_inr, roi_pct
    FROM trades
    ORDER BY id DESC
    LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()

    print("\n" + "=" * 80)
    print(f" [HISTORY] RECENT {limit} EXECUTED EXPERT TRADES")
    print("=" * 80)
    if not rows:
        print("  No trades in history yet.")
        print("=" * 80 + "\n")
        return

    print(f"{'ID':<4} | {'Date/Time':<19} | {'Expert':<12} | {'Symbol':<12} | {'Side':<5} | {'Status':<12} | {'PnL (INR)':<10} | {'ROI'}")
    print("-" * 80)
    for r in rows:
        pnl = f"INR {r['pnl_inr']:+.2f}" if r['pnl_inr'] is not None else "--"
        roi = f"{r['roi_pct']:+.1f}%" if r['roi_pct'] is not None else "--"
        print(f"{r['id']:<4} | {r['timestamp'][:19]:<19} | {r['expert_name']:<12} | {r['symbol']:<12} | {r['side']:<5} | {r['status']:<12} | {pnl:<10} | {roi}")
    print("=" * 80 + "\n")

if __name__ == "__main__":
    display_7day_analytics()
    display_recent_trades()
