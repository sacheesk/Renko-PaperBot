import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import yfinance as yf

import config

IST = timezone(timedelta(hours=5, minutes=30))


def calc_wma(series, length):
    weights = np.arange(1, length + 1, dtype=float)
    w_sum = weights.sum()
    return series.rolling(length).apply(lambda x: np.dot(x, weights) / w_sum, raw=True)


def calc_hma(series, length=55):
    half_len = max(1, int(length / 2))
    sqrt_len = max(1, int(math.sqrt(length)))
    wma_half = calc_wma(series, half_len)
    wma_full = calc_wma(series, length)
    raw = 2.0 * wma_half - wma_full
    return calc_wma(raw, sqrt_len)


def get_completed_weekly_close(close_series: pd.Series) -> pd.Series:
    """
    Resamples daily closes to Friday weekly closes (W-FRI) and drops the
    current week's bar if it hasn't actually closed yet (Mon-Thu, or Fri before 3:35 PM IST).
    Uses IST explicitly so it works identically on both Windows laptop and GitHub Actions (UTC).
    """
    weekly = close_series.resample("W-FRI").last().dropna()
    if weekly.empty:
        return weekly

    last_bar_date = pd.to_datetime(close_series.index[-1]).date()
    last_weekly_label = pd.to_datetime(weekly.index[-1]).date()
    now_ist = datetime.now(IST)

    week_still_open = (
        (last_weekly_label > last_bar_date)
        or (
            last_bar_date == last_weekly_label
            and now_ist.date() == last_weekly_label
            and (now_ist.hour < 15 or (now_ist.hour == 15 and now_ist.minute < 35))
        )
    )

    if week_still_open:
        weekly = weekly.iloc[:-1]

    return weekly


def build_close_renko_state(closes, brick_pct=0.02):
    """Returns +1 (bullish/green brick) or -1 (bearish/red brick) strictly from Close prices."""
    n = len(closes)
    if n == 0:
        return 0
    anchor = float(closes.iloc[0])
    direction = 0
    for i in range(n):
        price = float(closes.iloc[i])
        if direction == 0:
            if price >= anchor * (1.0 + brick_pct):
                while price >= anchor * (1.0 + brick_pct):
                    anchor *= (1.0 + brick_pct)
                direction = 1
            elif price <= anchor * (1.0 - brick_pct):
                while price <= anchor * (1.0 - brick_pct):
                    anchor *= (1.0 - brick_pct)
                direction = -1
        elif direction == 1:
            if price >= anchor * (1.0 + brick_pct):
                while price >= anchor * (1.0 + brick_pct):
                    anchor *= (1.0 + brick_pct)
            elif price <= anchor * ((1.0 - brick_pct) ** 2):
                anchor *= (1.0 - brick_pct)
                while price <= anchor * (1.0 - brick_pct):
                    anchor *= (1.0 - brick_pct)
                direction = -1
        else:
            if price <= anchor * (1.0 - brick_pct):
                while price <= anchor * (1.0 - brick_pct):
                    anchor *= (1.0 - brick_pct)
            elif price >= anchor * ((1.0 + brick_pct) ** 2):
                anchor *= (1.0 + brick_pct)
                while price >= anchor * (1.0 + brick_pct):
                    anchor *= (1.0 + brick_pct)
                direction = 1
    return direction


def check_nifty_regime():
    """Checks if Nifty 50 (^NSEI) is above its 200 EMA."""
    df = yf.download("^NSEI", period="2y", interval="1d", progress=False)
    if df.empty:
        return False, 0.0, 0.0
    if isinstance(df.columns, pd.MultiIndex):
        df = df.droplevel(1, axis=1)
    close = df["Close"].dropna()
    ema200 = close.ewm(span=config.EMA_FILTER_LEN, adjust=False).mean()
    ltp = float(close.iloc[-1])
    ema_val = float(ema200.iloc[-1])
    return (ltp > ema_val), ltp, ema_val


def scan_signals():
    """Scans Nifty 500 for 2% Close-Renko + completed Weekly HMA 55 entries and exits."""
    symbols = pd.read_csv(config.UNIVERSE_FILE)["Symbol"].dropna().unique().tolist()
    tickers = [f"{s}.NS" for s in symbols]
    print(f"Downloading 2y daily data for {len(tickers)} Nifty 500 stocks...")
    data = yf.download(tickers, period="2y", interval="1d", group_by="ticker", progress=False)

    buy_signals = []
    exit_symbols = set()
    latest_prices = {}

    for s in symbols:
        t = f"{s}.NS"
        try:
            df = data[t][["Close"]].dropna().copy()
            if len(df) < 320:
                continue
            df.index = pd.to_datetime(df.index).tz_localize(None)
            close = df["Close"]
            ltp = float(close.iloc[-1])
            latest_prices[s] = ltp

            ema200 = float(close.ewm(span=config.EMA_FILTER_LEN, adjust=False).mean().iloc[-1])
            renko_dir = build_close_renko_state(close, brick_pct=config.BRICK_PCT)

            # Completed Friday closes only (prevents mid-week / same-day false exits)
            weekly = get_completed_weekly_close(close)
            if len(weekly) < config.WEEKLY_HMA_LEN + 5:
                continue
            w_hma = calc_hma(weekly, length=config.WEEKLY_HMA_LEN)
            w_close_now = float(weekly.iloc[-1])
            w_close_prev = float(weekly.iloc[-2])
            w_hma_now = float(w_hma.iloc[-1])
            w_hma_prev = float(w_hma.iloc[-2])

            # Exit condition: Completed weekly close below Weekly HMA 55
            if w_close_now < w_hma_now:
                exit_symbols.add(s)

            # Entry condition: Fresh completed Weekly HMA 55 cross up + green 2% Renko + Stock > 200 EMA + Positive Momentum
            cross_up = (w_close_prev <= w_hma_prev) and (w_close_now > w_hma_now)
            if cross_up and renko_dir == 1 and ltp > ema200:
                ret_12m = (close.iloc[-1] / close.iloc[-252]) - 1.0
                vol_ann = close.pct_change().rolling(252).std().iloc[-1] * np.sqrt(252)
                mom_score = float(ret_12m / vol_ann) if vol_ann and vol_ann > 0 else 0.0
                if mom_score <= 0:
                    continue
                buy_signals.append({
                    "symbol": s,
                    "price": round(ltp, 2),
                    "ema200": round(ema200, 2),
                    "w_hma55": round(w_hma_now, 2),
                    "mom_score": round(mom_score, 3),
                })
        except Exception:
            continue

    buy_signals.sort(key=lambda x: x["mom_score"], reverse=True)
    return buy_signals, exit_symbols, latest_prices


if __name__ == "__main__":
    bullish, nifty_ltp, nifty_ema = check_nifty_regime()
    print(f"Nifty 50: ₹{nifty_ltp:,.2f} | 200 EMA: ₹{nifty_ema:,.2f} | Bullish: {bullish}")
    buys, exits, _ = scan_signals()
    print(f"\nFound {len(buys)} BUY signals (showing top 10):")
    for b in buys[:10]:
        print(f"  {b['symbol']:<12} | ₹{b['price']:<9} | W-HMA55: ₹{b['w_hma55']:<9} | Mom: {b['mom_score']}")
