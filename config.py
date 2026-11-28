import os
from dotenv import load_dotenv

load_dotenv()

# === Telegram ===
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
TELEGRAM_CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID", "")

# === Рынок ===
EXCHANGE_ID = "okx"  # okx / bybit / gate / binance
SYMBOLS = ["BTC/USDT", "ETH/USDT"]
TIMEFRAMES = ["15m", "1h"]

ENTRY_TIMEFRAME = "15m"
TREND_TIMEFRAME = "1h"

CHECK_INTERVAL_SECONDS = 60

# === Стратегии ===
STRATEGIES = {
    "ema_crossover": True,
    "rsi_macd": True,
    "supertrend": True,
    "ema_rsi_combo": True,
}

# === Индикаторы ===
EMA_FAST = 9
EMA_SLOW = 21
EMA_TREND = 200

RSI_PERIOD = 14
RSI_OVERSOLD = 30
RSI_OVERBOUGHT = 70

MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9

SUPERTREND_PERIOD = 10
SUPERTREND_MULTIPLIER = 3.0

ADX_PERIOD = 14
ADX_TREND_MIN = 25       # жёстче: ниже 25 = флэт
ADX_STRONG = 30

ATR_PERIOD = 14
ATR_SL_MULT = 1.5
ATR_TP1_MULT = 2.0
ATR_TP2_MULT = 3.0

OHLCV_LIMIT = 250

# === Фильтры качества (максимально жёсткие) ===
REQUIRE_MTF_CONFIRM = True
REQUIRE_TREND_FILTER = True
SKIP_FLAT_MARKET = True
MIN_VOLUME_RATIO = 1.0           # объём >= средней
MIN_STRATEGIES_AGREE = 2         # минимум 2 стратегии в одну сторону
HIGH_CONFIDENCE_ONLY = True      # только сильные сигналы

# === Риск ===
RISK_PERCENT = 0.75              # чуть консервативнее
DEFAULT_DEPOSIT_USDT = 1000
MAX_LEVERAGE_HINT = 5
SIGNAL_COOLDOWN_MINUTES = 60
MAX_SIGNALS_PER_DAY = 3
MAX_SIGNALS_PER_SYMBOL_DAY = 1

STATS_FILE = "signal_stats.json"
