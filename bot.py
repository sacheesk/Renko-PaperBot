import csv
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import config
import scanner

PORTFOLIO_PATH = Path(config.PORTFOLIO_FILE)
JOURNAL_PATH = Path(config.JOURNAL_FILE)
DASHBOARD_PATH = Path("index.html")

IST = timezone(timedelta(hours=5, minutes=30))


def now_ist_str():
    return datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S")


def load_portfolio():
    if PORTFOLIO_PATH.exists():
        return json.loads(PORTFOLIO_PATH.read_text(encoding="utf-8"))
    return {
        "cash": config.INITIAL_CAPITAL,
        "peak_equity": config.INITIAL_CAPITAL,
        "positions": [],
    }


def save_portfolio(state):
    PORTFOLIO_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def log_journal(action, symbol, qty, price, pnl, reason):
    exists = JOURNAL_PATH.exists()
    with open(JOURNAL_PATH, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not exists:
            writer.writerow(["timestamp", "action", "symbol", "qty", "price", "net_pnl", "reason"])
        writer.writerow([
            now_ist_str(),
            action,
            symbol,
            qty,
            round(price, 2),
            round(pnl, 2),
            reason,
        ])


def send_telegram(message: str):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram skipped: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not set.")
        return

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        resp = requests.post(url, json=payload, timeout=15)
        resp.raise_for_status()
        print("Telegram alert sent.")
    except Exception as e:
        print(f"Telegram alert failed: {e}")


def generate_dashboard(state, nifty_ltp, nifty_ema, bullish, equity, executed_buys, executed_sells):
    positions = state.get("positions", [])
    open_count = len(positions)
    free_slots = max(0, config.MAX_SLOTS - open_count)
    peak = state.get("peak_equity", equity)
    dd_pct = ((equity - peak) / peak * 100.0) if peak > 0 else 0.0
    updated_at = datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")

    regime_label = "BULLISH" if bullish else "BEARISH"
    regime_color = "#089981" if bullish else "#f23645"

    rows_html = ""
    for p in positions:
        sym = p.get("symbol", "-")
        qty = int(p.get("qty", 0))
        entry = float(p.get("entry_price", 0.0))
        ltp = float(p.get("ltp", entry))
        pnl_pct = ((ltp - entry) / entry * 100.0) if entry > 0 else 0.0
        pnl_inr = (ltp - entry) * qty
        cls = "pos" if pnl_inr >= 0 else "neg"
        sign = "+" if pnl_inr >= 0 else ""
        rows_html += f"""
        <tr>
          <td class="sym">{sym}</td>
          <td>{qty}</td>
          <td>₹{entry:,.2f}</td>
          <td>₹{ltp:,.2f}</td>
          <td class="{cls}">{sign}₹{pnl_inr:,.0f} ({sign}{pnl_pct:.2f}%)</td>
        </tr>"""

    if not rows_html:
        rows_html = '<tr><td colspan="5" class="empty">No open positions right now.</td></tr>'

    buy_badges = "".join(f'<span class="badge buy">{b}</span>' for b in executed_buys) or '<span class="muted">None</span>'
    sell_badges = "".join(f'<span class="badge sell">{s}</span>' for s in executed_sells) or '<span class="muted">None</span>'

    # Recent journal rows (last 12)
    recent_rows = ""
    if JOURNAL_PATH.exists():
        with open(JOURNAL_PATH, "r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        for r in reversed(rows[-12:]):
            act = r.get("action", "")
            cls = "pos" if "BUY" in act else ("neg" if float(r.get("net_pnl", 0) or 0) < 0 else "pos")
            recent_rows += f"""
            <tr>
              <td class="muted">{r.get('timestamp', '')}</td>
              <td>{act}</td>
              <td class="sym">{r.get('symbol', '')}</td>
              <td>₹{float(r.get('price', 0) or 0):,.2f}</td>
              <td class="{cls}">₹{float(r.get('net_pnl', 0) or 0):,.0f}</td>
            </tr>"""
    if not recent_rows:
        recent_rows = '<tr><td colspan="5" class="empty">No journal entries yet.</td></tr>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Renko-PaperBot Board</title>
<style>
  :root {{
    --bg: #131722; --card: #1e222d; --border: #2a2e39;
    --text: #d1d4dc; --muted: #787b86; --green: #089981; --red: #f23645;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
  body {{ background: var(--bg); color: var(--text); padding: 16px; max-width: 980px; margin: auto; }}
  header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 16px; border-bottom: 1px solid var(--border); padding-bottom: 12px; }}
  h1 {{ font-size: 1.15rem; font-weight: 600; color: #fff; }}
  .sub {{ font-size: 0.8rem; color: var(--muted); }}
  .regime {{ padding: 3px 9px; border-radius: 4px; font-size: 0.78rem; font-weight: 700; color: #fff; background: {regime_color}; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 16px; }}
  .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 6px; padding: 12px 14px; }}
  .kpi-label {{ font-size: 0.72rem; color: var(--muted); margin-bottom: 4px; text-transform: uppercase; letter-spacing: 0.4px; }}
  .kpi-val {{ font-size: 1.2rem; font-weight: 600; color: #fff; }}
  .panel {{ background: var(--card); border: 1px solid var(--border); border-radius: 6px; padding: 14px; margin-bottom: 16px; overflow-x: auto; }}
  .panel h2 {{ font-size: 0.82rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.4px; margin-bottom: 10px; }}
  .signals {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 6px; }}
  .badge {{ padding: 4px 10px; border-radius: 4px; font-size: 0.8rem; font-weight: 600; }}
  .badge.buy {{ background: rgba(8,153,129,0.18); color: var(--green); border: 1px solid rgba(8,153,129,0.4); }}
  .badge.sell {{ background: rgba(242,54,69,0.18); color: var(--red); border: 1px solid rgba(242,54,69,0.4); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; min-width: 520px; }}
  th {{ text-align: left; color: var(--muted); font-weight: 500; font-size: 0.74rem; padding: 8px 6px; border-bottom: 1px solid var(--border); text-transform: uppercase; }}
  td {{ padding: 9px 6px; border-bottom: 1px solid var(--border); }}
  .sym {{ font-weight: 600; color: #fff; }}
  .pos {{ color: var(--green); font-weight: 600; }}
  .neg {{ color: var(--red); font-weight: 600; }}
  .muted, .empty {{ color: var(--muted); font-size: 0.84rem; }}
</style>
</head>
<body>
  <header>
    <div>
      <h1>Renko-PaperBot Board</h1>
      <div class="sub">Nifty 50: ₹{nifty_ltp:,.2f} | 200 EMA: ₹{nifty_ema:,.2f} | Updated: {updated_at}</div>
    </div>
    <span class="regime">{regime_label}</span>
  </header>

  <div class="grid">
    <div class="kpi"><div class="kpi-label">Equity</div><div class="kpi-val">₹{equity:,.0f}</div></div>
    <div class="kpi"><div class="kpi-label">Cash</div><div class="kpi-val">₹{state['cash']:,.0f}</div></div>
    <div class="kpi"><div class="kpi-label">Open Slots</div><div class="kpi-val">{open_count} / {config.MAX_SLOTS} ({free_slots} free)</div></div>
    <div class="kpi"><div class="kpi-label">From Peak</div><div class="kpi-val" style="color:{'#089981' if dd_pct >= 0 else '#f23645'}">{dd_pct:.2f}%</div></div>
  </div>

  <div class="panel">
    <h2>Executed Today</h2>
    <div class="signals"><span class="muted">BUYS:</span> {buy_badges}</div>
    <div class="signals"><span class="muted">EXITS:</span> {sell_badges}</div>
  </div>

  <div class="panel">
    <h2>Open Positions</h2>
    <table>
      <thead><tr><th>Symbol</th><th>Qty</th><th>Entry</th><th>LTP</th><th>Unrealized P&amp;L</th></tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>

  <div class="panel">
    <h2>Recent Journal</h2>
    <table>
      <thead><tr><th>Time (IST)</th><th>Action</th><th>Symbol</th><th>Price</th><th>Net P&amp;L</th></tr></thead>
      <tbody>{recent_rows}</tbody>
    </table>
  </div>
</body>
</html>"""

    DASHBOARD_PATH.write_text(html, encoding="utf-8")


def run_bot():
    print("\n" + "=" * 60)
    print(f"RENKO 2% PAPER BOT RUN | {now_ist_str()} IST")
    print("=" * 60)

    state = load_portfolio()
    bullish, nifty_ltp, nifty_ema = scanner.check_nifty_regime()
    print(f"Nifty 50: ₹{nifty_ltp:,.2f} | 200 EMA: ₹{nifty_ema:,.2f} | Regime Bullish: {bullish}")

    buy_signals, exit_symbols, latest_prices = scanner.scan_signals()

    executed_sells = []
    executed_buys = []
    today_ist = datetime.now(IST).strftime("%Y-%m-%d")

    # 1. Process exits first (with same-day IST guard)
    remaining = []
    for pos in state["positions"]:
        sym = pos["symbol"]
        ltp = latest_prices.get(sym, pos.get("ltp", pos["entry_price"]))
        pos["ltp"] = ltp

        if pos.get("entry_date") == today_ist:
            remaining.append(pos)
            continue

        if sym in exit_symbols:
            gross_proceeds = pos["qty"] * ltp
            net_proceeds = gross_proceeds * (1.0 - config.ROUND_TRIP_COST_PCT)
            cost_basis = pos["qty"] * pos["entry_price"]
            net_pnl = net_proceeds - cost_basis
            state["cash"] += net_proceeds
            log_journal("SELL_PAPER", sym, pos["qty"], ltp, net_pnl, "Weekly Close < HMA 55")
            executed_sells.append(f"{sym} (₹{net_pnl:+,.0f})")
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
                "entry_date": today_ist,
            })
            reason = f"2% Renko Bull + W-HMA55 Cross (Mom={c['mom_score']})"
            log_journal("BUY_PAPER", c["symbol"], qty, c["price"], 0.0, reason)
            executed_buys.append(f"{c['symbol']} @{c['price']:.0f}")
            print(f"PAPER BUY : {c['symbol']} | Qty: {qty} @ ₹{c['price']:.2f} | Cost: ₹{cost:,.2f}")
    elif not bullish:
        print("Nifty 50 is below 200 EMA — skipping new entries today.")
    else:
        print(f"All {config.MAX_SLOTS} slots filled — no new entries today.")

    pos_val = sum(p["qty"] * p.get("ltp", p["entry_price"]) for p in state["positions"])
    equity = state["cash"] + pos_val
    if equity > state["peak_equity"]:
        state["peak_equity"] = equity

    save_portfolio(state)
    generate_dashboard(state, nifty_ltp, nifty_ema, bullish, equity, executed_buys, executed_sells)

    msg = (
        f"📊 <b>Renko-PaperBot</b> ({'BULL' if bullish else 'BEAR'})\n"
        f"Equity: <b>₹{equity:,.0f}</b> | Cash: ₹{state['cash']:,.0f}\n"
        f"Open: {len(state['positions'])}/{config.MAX_SLOTS}\n"
        f"✅ Buys: {', '.join(executed_buys) if executed_buys else 'None'}\n"
        f"🛑 Exits: {', '.join(executed_sells) if executed_sells else 'None'}"
    )
    send_telegram(msg)

    print("-" * 60)
    print(f"Equity: ₹{equity:,.2f} | Cash: ₹{state['cash']:,.2f} | Open Positions: {len(state['positions'])}/{config.MAX_SLOTS}")
    print("=" * 60)


if __name__ == "__main__":
    run_bot()
