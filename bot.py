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

