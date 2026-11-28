import os
from dotenv import load_dotenv

load_dotenv()

# === Telegram ===
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
TELEGRAM_CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID", "")

# === Рынок ===
EXCHANGE_CANDIDATES = ["okx", "gate", "bybit"]  # fallback по порядку
SYMBOLS = ["BTC/USDT", "ETH/USDT"]
TIMEFRAMES = ["15m", "1h"]

ENTRY_TIMEFRAME = "15m"
TREND_TIMEFRAME = "1h"

CHECK_INTERVAL_SECONDS = 75

# === Стратегии (все включены) ===
STRATEGIES = {
    "ema_crossover": True,
    "rsi_macd": True,
    "supertrend": True,
    "ema_rsi_combo": True,
    "bollinger": True,
    "stoch_rsi": True,
    "volume_momentum": True,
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
ADX_TREND_MIN = 22
ADX_STRONG = 28

ATR_PERIOD = 14
ATR_SL_MULT = 1.5
ATR_TP1_MULT = 2.0
ATR_TP2_MULT = 3.2

BB_PERIOD = 20
BB_STD = 2.0

STOCH_RSI_PERIOD = 14
STOCH_OVERSOLD = 20
STOCH_OVERBOUGHT = 80

OHLCV_LIMIT = 260

# === Фильтры качества ===
REQUIRE_MTF_CONFIRM = True
REQUIRE_TREND_FILTER = True
SKIP_FLAT_MARKET = True
MIN_VOLUME_RATIO = 0.95
MIN_STRATEGIES_AGREE = 2
HIGH_CONFIDENCE_ONLY = True

# === Риск ===
RISK_PERCENT = 0.75
DEFAULT_DEPOSIT_USDT = 1000
MAX_LEVERAGE_HINT = 5
SIGNAL_COOLDOWN_MINUTES = 45
MAX_SIGNALS_PER_DAY = 4
MAX_SIGNALS_PER_SYMBOL_DAY = 2

STATS_FILE = "signal_stats.json"
