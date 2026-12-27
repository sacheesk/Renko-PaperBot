import csv
import json
import math
from datetime import datetime
from pathlib import Path

import config
import scanner

PORTFOLIO_PATH = Path(config.PORTFOLIO_FILE)
JOURNAL_PATH = Path(config.JOURNAL_FILE)


def load_portfolio():
    if PORTFOLIO_PATH.exists():
        return json.loads(PORTFOLIO_PATH.read_text())
    return {
        "cash": config.INITIAL_CAPITAL,
        "peak_equity": config.INITIAL_CAPITAL,
        "positions": []
    }


def save_portfolio(state):
    PORTFOLIO_PATH.write_text(json.dumps(state, indent=2))


def log_journal(action, symbol, qty, price, pnl, reason):
    exists = JOURNAL_PATH.exists()
    with open(JOURNAL_PATH, "a", newline="") as f:
        writer = csv.writer(f)
        if not exists:
            writer.writerow(["timestamp", "action", "symbol", "qty", "price", "net_pnl", "reason"])
        writer.writerow([
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            action, symbol, qty, round(price, 2), round(pnl, 2), reason
        ])


def run_bot():
    print("\n" + "=" * 60)
    print(f"RENKO 2% PAPER BOT RUN | {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    state = load_portfolio()
    bullish, nifty_ltp, nifty_ema = scanner.check_nifty_regime()
    print(f"Nifty 50: ₹{nifty_ltp:,.2f} | 200 EMA: ₹{nifty_ema:,.2f} | Regime Bullish: {bullish}")

    buy_signals, exit_symbols, latest_prices = scanner.scan_signals()

    # 1. Process exits first (always run regardless of Nifty regime)
    remaining = []
    for pos in state["positions"]:
        sym = pos["symbol"]
        ltp = latest_prices.get(sym, pos.get("ltp", pos["entry_price"]))
        pos["ltp"] = ltp

        if sym in exit_symbols:
            gross_proceeds = pos["qty"] * ltp
            net_proceeds = gross_proceeds * (1.0 - config.ROUND_TRIP_COST_PCT)
            cost_basis = pos["qty"] * pos["entry_price"]
            net_pnl = net_proceeds - cost_basis
            state["cash"] += net_proceeds
            log_journal("SELL_PAPER", sym, pos["qty"], ltp, net_pnl, "Weekly Close < HMA 55")
            print(f"PAPER SELL: {sym} | Qty: {pos['qty']} @ ₹{ltp:.2f} | Net PnL: ₹{net_pnl:,.2f}")
        else:
            remaining.append(pos)
    state["positions"] = remaining

    # 2. Process new entries if Nifty > 200 EMA and slots are open
    open_slots = config.MAX_SLOTS - len(state["positions"])
    held_symbols = {p["symbol"] for p in state["positions"]}

    if bullish and open_slots > 0:
        cands = [c for c in buy_signals if c["symbol"] not in held_symbols]
        print(f"Qualifying BUY signals: {len(cands)} | Open slots: {open_slots}")

        alloc_per_slot = state["cash"] / open_slots if open_slots > 0 else 0
        for c in cands[:open_slots]:
            qty = math.floor(alloc_per_slot / c["price"])
            cost = qty * c["price"]
            if qty <= 0 or cost > state["cash"]:
                continue

            state["cash"] -= cost
            state["positions"].append({
                "symbol": c["symbol"],
                "qty": qty,
                "entry_price": c["price"],
                "ltp": c["price"],
                "entry_date": datetime.now().strftime("%Y-%m-%d"),
            })
            reason = f"2% Renko Bull + W-HMA55 Cross (Mom={c['mom_score']})"
            log_journal("BUY_PAPER", c["symbol"], qty, c["price"], 0.0, reason)
            print(f"PAPER BUY : {c['symbol']} | Qty: {qty} @ ₹{c['price']:.2f} | Cost: ₹{cost:,.2f}")
    elif not bullish:
        print("Nifty 50 is below 200 EMA — skipping new entries today.")
    else:
        print("All 10 slots filled — no new entries today.")

    pos_val = sum(p["qty"] * p.get("ltp", p["entry_price"]) for p in state["positions"])
    equity = state["cash"] + pos_val
    if equity > state["peak_equity"]:
        state["peak_equity"] = equity

    save_portfolio(state)
    print("-" * 60)
    print(f"Equity: ₹{equity:,.2f} | Cash: ₹{state['cash']:,.2f} | Open Positions: {len(state['positions'])}/{config.MAX_SLOTS}")
    print("=" * 60)


if __name__ == "__main__":
    run_bot()
