# ==============================
# RENKO PAPER TRADING CONFIG
# ==============================
INITIAL_CAPITAL = 100000.0      # Starting paper capital (₹1,00,000)
MAX_SLOTS = 10                  # Max concurrent positions
BRICK_PCT = 0.02                # 2% Close-only Renko brick size
WEEKLY_HMA_LEN = 55             # Weekly HMA length for entry & exit
EMA_FILTER_LEN = 200            # Dual 200 EMA filter (Nifty 50 & Stock)
ROUND_TRIP_COST_PCT = 0.0025    # ~0.25% approx brokerage + STT/charges per trade

# File paths
UNIVERSE_FILE = "nifty500.csv"
PORTFOLIO_FILE = "portfolio.json"
JOURNAL_FILE = "journal.csv"
