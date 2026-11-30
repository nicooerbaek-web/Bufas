# config.py
"""
Central konfiguration for Dual Trading Bot v1.0.
Alle risikogrænser er absolutte lofter.
"""

LIVE_TRADING_ENABLED = False
PAPER_TRADING_MODE = True

INITIAL_CAPITAL_DKK = 10000.0
MAX_RISK_PER_TRADE_DKK = 200.0
MAX_OPEN_POSITIONS = 2
DAILY_LOSS_LIMIT_DKK = 300.0
MAX_DRAWDOWN_LIMIT_DKK = 2000.0

ALLOW_LEVERAGE = False
ALLOW_SHORTING = False
ALLOW_FRACTIONAL_SHARES = True

FX_RATES_TO_DKK = {
    "DKK": 1.0,
    "EUR": 7.46,
    "USD": 6.95,
}

COSTS = {
    "CRYPTO": {
        "fee_pct": 0.0026,
        "slippage_pct": 0.0010,
        "fx_fee_pct": 0.0015,
        "min_fee_dkk": 0.0,
    },
    "STOCK": {
        "fee_pct": 0.0005,
        "slippage_pct": 0.0005,
        "fx_fee_pct": 0.0015,
        "min_fee_dkk": 7.0,
    },
}

CRYPTO_PAIRS = {
    "BTC/EUR": "XXBTZEUR",
    "ETH/EUR": "XETHZEUR",
    "SOL/EUR": "SOLEUR",
    "XRP/EUR": "XXRPZEUR",
    "ADA/EUR": "ADAEUR",
}

STOCK_SYMBOLS = [
    "AAPL",   "AMZN", "GOOGL",
    "META",  "JPM", "V", "COST"
]

SMA_FAST = 50
SMA_SLOW = 200
RSI_PERIOD = 14
ATR_PERIOD = 14
VOL_SMA_PERIOD = 20

RSI_BUY_MIN = 40.0
RSI_BUY_MAX = 65.0
ATR_STOP_MULTIPLIER = 2.5
ATR_TAKE_PROFIT_MULTIPLIER = 3.0

DB_PATH = "trading_bot.db"
