"""
Стратегии и фильтры качества сигналов.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
import pandas as pd

from config import (
    ADX_MIN,
    EMA_FAST,
    EMA_SLOW,
    EMA_TREND,
    MIN_CONFLUENCE,
    RSI_OVERBOUGHT,
    RSI_OVERSOLD,
    VOLUME_MA_PERIOD,
)


@dataclass
class SignalResult:
    symbol: str
    timeframe: str
    side: str  # LONG / SHORT
    entry: float
    sl: Optional[float] = None
    tp1: Optional[float] = None
    tp2: Optional[float] = None
    confidence: int = 0
    strategies: List[str] = field(default_factory=list)
    should_signal: bool = False
    reason: str = ""


def calc_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0.0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def calc_ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def calc_macd(series: pd.Series):
    ema12 = calc_ema(series, 12)
    ema26 = calc_ema(series, 26)
    macd = ema12 - ema26
    signal = calc_ema(macd, 9)
    hist = macd - signal
    return macd, signal, hist


def calc_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    tr = pd.concat(
        [
            high - low,
            (high - close.shift()).abs(),
            (low - close.shift()).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.rolling(period).mean()


def calc_adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    plus_dm = high.diff()
    minus_dm = -low.diff()
    plus_dm = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0.0)
    minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0.0)
    tr = calc_atr(df, 1)
    atr = tr.rolling(period).mean()
    plus_di = 100 * (plus_dm.rolling(period).mean() / atr)
    minus_di = 100 * (minus_dm.rolling(period).mean() / atr)
    dx = (abs(plus_di - minus_di) / (plus_di + minus_di).replace(0, np.nan)) * 100
    return dx.rolling(period).mean()


def calc_supertrend(df: pd.DataFrame, period: int = 10, multiplier: float = 3.0):
    atr = calc_atr(df, period)
    hl2 = (df["high"] + df["low"]) / 2
    upper = hl2 + multiplier * atr
    lower = hl2 - multiplier * atr
    st = pd.Series(index=df.index, dtype=float)
    direction = pd.Series(index=df.index, dtype=int)
    st.iloc[0] = upper.iloc[0]
    direction.iloc[0] = 1
    for i in range(1, len(df)):
        if df["close"].iloc[i] > st.iloc[i - 1]:
            direction.iloc[i] = 1
        elif df["close"].iloc[i] < st.iloc[i - 1]:
            direction.iloc[i] = -1
        else:
            direction.iloc[i] = direction.iloc[i - 1]
        if direction.iloc[i] == 1:
            st.iloc[i] = max(lower.iloc[i], st.iloc[i - 1]) if direction.iloc[i - 1] == 1 else lower.iloc[i]
        else:
            st.iloc[i] = min(upper.iloc[i], st.iloc[i - 1]) if direction.iloc[i - 1] == -1 else upper.iloc[i]
    return st, direction


def analyze_market(ohlcv: list, symbol: str, timeframe: str) -> Optional[SignalResult]:
    if not ohlcv or len(ohlcv) < 60:
        return None
    df = pd.DataFrame(ohlcv, columns=["ts", "open", "high", "low", "close", "volume"])
    close = df["close"]
    volume = df["volume"]

    ema_fast = calc_ema(close, EMA_FAST)
    ema_slow = calc_ema(close, EMA_SLOW)
    ema_trend = calc_ema(close, EMA_TREND)
    rsi = calc_rsi(close)
    macd, macd_sig, macd_hist = calc_macd(close)
    atr = calc_atr(df)
    adx = calc_adx(df)
    st, st_dir = calc_supertrend(df)
    vol_ma = volume.rolling(VOLUME_MA_PERIOD).mean()

    i = -1
    price = float(close.iloc[i])
    atr_val = float(atr.iloc[i]) if not np.isnan(atr.iloc[i]) else price * 0.01
    adx_val = float(adx.iloc[i]) if not np.isnan(adx.iloc[i]) else 0
    rsi_val = float(rsi.iloc[i]) if not np.isnan(rsi.iloc[i]) else 50
    vol_ok = float(volume.iloc[i]) > float(vol_ma.iloc[i]) * 0.8 if not np.isnan(vol_ma.iloc[i]) else True

    long_votes = []
    short_votes = []

    # 1. EMA crossover
    if ema_fast.iloc[i] > ema_slow.iloc[i] and ema_fast.iloc[i - 1] <= ema_slow.iloc[i - 1]:
        long_votes.append("EMA_cross")
    if ema_fast.iloc[i] < ema_slow.iloc[i] and ema_fast.iloc[i - 1] >= ema_slow.iloc[i - 1]:
        short_votes.append("EMA_cross")

    # 2. RSI + MACD
    if rsi_val < RSI_OVERSOLD and macd_hist.iloc[i] > 0 and macd_hist.iloc[i - 1] <= 0:
        long_votes.append("RSI_MACD")
    if rsi_val > RSI_OVERBOUGHT and macd_hist.iloc[i] < 0 and macd_hist.iloc[i - 1] >= 0:
        short_votes.append("RSI_MACD")

    # 3. Supertrend flip
    if st_dir.iloc[i] == 1 and st_dir.iloc[i - 1] == -1:
        long_votes.append("Supertrend")
    if st_dir.iloc[i] == -1 and st_dir.iloc[i - 1] == 1:
        short_votes.append("Supertrend")

    # 4. EMA + RSI trend pullback
    if price > ema_trend.iloc[i] and ema_fast.iloc[i] > ema_slow.iloc[i] and 40 < rsi_val < 55:
        long_votes.append("EMA_RSI")
    if price < ema_trend.iloc[i] and ema_fast.iloc[i] < ema_slow.iloc[i] and 45 < rsi_val < 60:
        short_votes.append("EMA_RSI")

    # Trend filter
    trend_long_ok = price > float(ema_trend.iloc[i])
    trend_short_ok = price < float(ema_trend.iloc[i])

    # ADX filter (avoid flat)
    adx_ok = adx_val >= ADX_MIN

    side = None
    votes = []
    if len(long_votes) >= MIN_CONFLUENCE and trend_long_ok and adx_ok and vol_ok:
        side = "LONG"
        votes = long_votes
    elif len(short_votes) >= MIN_CONFLUENCE and trend_short_ok and adx_ok and vol_ok:
        side = "SHORT"
        votes = short_votes

    if not side:
        return SignalResult(
            symbol=symbol,
            timeframe=timeframe,
            side="",
            entry=price,
            should_signal=False,
            reason="no confluence / filters",
        )

    # SL / TP via ATR
    if side == "LONG":
        sl = price - 1.5 * atr_val
        tp1 = price + 2.0 * atr_val
        tp2 = price + 3.5 * atr_val
    else:
        sl = price + 1.5 * atr_val
        tp1 = price - 2.0 * atr_val
        tp2 = price - 3.5 * atr_val

    confidence = min(4, len(votes) + (1 if adx_val > 25 else 0))

    return SignalResult(
        symbol=symbol,
        timeframe=timeframe,
        side=side,
        entry=round(price, 4 if price < 1000 else 2),
        sl=round(sl, 4 if price < 1000 else 2),
        tp1=round(tp1, 4 if price < 1000 else 2),
        tp2=round(tp2, 4 if price < 1000 else 2),
        confidence=confidence,
        strategies=votes,
        should_signal=True,
        reason="confluence ok",
    )
