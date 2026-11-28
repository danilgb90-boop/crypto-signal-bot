"""
Конфигурация Crypto Signal Bot Pro.
"""

# Пары и таймфреймы
PAIRS = ["BTC/USDT", "ETH/USDT"]
TIMEFRAMES = ["15m", "1h"]

# Индикаторы
EMA_FAST = 9
EMA_SLOW = 21
EMA_TREND = 200
RSI_OVERSOLD = 30
RSI_OVERBOUGHT = 70
ADX_MIN = 18
VOLUME_MA_PERIOD = 20
MIN_CONFLUENCE = 2  # минимум стратегий для сигнала

# Риск и лимиты
RISK_PERCENT = 0.75
COOLDOWN_MINUTES = 45
DAILY_SIGNAL_LIMIT = 8
HIGH_CONFIDENCE_ONLY = True
