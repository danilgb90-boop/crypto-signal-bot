"""
Strategies + hard filters + confluence (multiple strategies agree).
"""

from __future__ import annotations
import pandas as pd
import pandas_ta as ta
from typing import Optional, Dict, Any, List, Tuple
import config


def prepare_dataframe(ohlcv: list) -> pd.DataFrame:
    df = pd.DataFrame(
        ohlcv,
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df = df.set_index("timestamp")

    df["ema_fast"] = ta.ema(df["close"], length=config.EMA_FAST)
    df["ema_slow"] = ta.ema(df["close"], length=config.EMA_SLOW)
    df["ema_trend"] = ta.ema(df["close"], length=config.EMA_TREND)
    df["rsi"] = ta.rsi(df["close"], length=config.RSI_PERIOD)

    macd = ta.macd(
        df["close"],
        fast=config.MACD_FAST,
        slow=config.MACD_SLOW,
        signal=config.MACD_SIGNAL,
    )
    if macd is not None:
        df = df.join(macd)

    st = ta.supertrend(
        df["high"], df["low"], df["close"],
        length=config.SUPERTREND_PERIOD,
        multiplier=config.SUPERTREND_MULTIPLIER,
    )
    if st is not None:
        df = df.join(st)

    df["atr"] = ta.atr(df["high"], df["low"], df["close"], length=config.ATR_PERIOD)

    adx = ta.adx(df["high"], df["low"], df["close"], length=config.ADX_PERIOD)
    if adx is not None:
        df = df.join(adx)

    df["vol_ma"] = df["volume"].rolling(20).mean()
    return df.dropna(subset=["ema_fast", "ema_slow", "rsi", "atr"])


def _last_two(df: pd.DataFrame):
    if len(df) < 2:
        return None, None
    return df.iloc[-2], df.iloc[-1]


def get_market_regime(df: pd.DataFrame) -> str:
    if len(df) < 5:
        return "flat"
    curr = df.iloc[-1]
    adx_col = next((c for c in df.columns if str(c).startswith("ADX_")), None)
    adx = float(curr[adx_col]) if adx_col and pd.notna(curr.get(adx_col)) else 0
    price = float(curr["close"])
    ema200 = float(curr["ema_trend"]) if pd.notna(curr.get("ema_trend")) else price

    if adx < config.ADX_TREND_MIN:
        return "flat"
    if price > ema200:
        return "trend_up"
    return "trend_down"


def get_adx_value(df: pd.DataFrame) -> float:
    if len(df) < 1:
        return 0.0
    adx_col = next((c for c in df.columns if str(c).startswith("ADX_")), None)
    if not adx_col:
        return 0.0
    val = df.iloc[-1].get(adx_col)
    return float(val) if pd.notna(val) else 0.0


def passes_quality_filters(df: pd.DataFrame, side: str) -> Tuple[bool, str]:
    if len(df) < 5:
        return False, "malo dannyh"

    curr = df.iloc[-1]
    regime = get_market_regime(df)
    adx = get_adx_value(df)

    if config.SKIP_FLAT_MARKET and regime == "flat":
        return False, "flat (ADX low)"

    if config.REQUIRE_TREND_FILTER:
        if side == "LONG" and regime != "trend_up":
            return False, "no bullish trend"
        if side == "SHORT" and regime != "trend_down":
            return False, "no bearish trend"

    if config.MIN_VOLUME_RATIO > 0:
        vol = float(curr["volume"])
        vol_ma = float(curr["vol_ma"]) if pd.notna(curr.get("vol_ma")) else 0
        if vol_ma > 0 and vol < vol_ma * config.MIN_VOLUME_RATIO:
            return False, "weak volume"

    if config.HIGH_CONFIDENCE_ONLY and adx < config.ADX_STRONG:
        return False, f"ADX {adx:.0f} < {config.ADX_STRONG}"

    return True, ""


def signal_ema_crossover(df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    prev, curr = _last_two(df)
    if prev is None:
        return None
    fp, sp = prev["ema_fast"], prev["ema_slow"]
    fc, sc = curr["ema_fast"], curr["ema_slow"]
    if fp <= sp and fc > sc:
        return {
            "strategy": "EMA Crossover",
            "side": "LONG",
            "price": float(curr["close"]),
            "reason": f"EMA{config.EMA_FAST} crossed EMA{config.EMA_SLOW} up",
            "extra": {"ema_fast": round(float(fc), 2), "ema_slow": round(float(sc), 2)},
        }
    if fp >= sp and fc < sc:
        return {
            "strategy": "EMA Crossover",
            "side": "SHORT",
            "price": float(curr["close"]),
            "reason": f"EMA{config.EMA_FAST} crossed EMA{config.EMA_SLOW} down",
            "extra": {"ema_fast": round(float(fc), 2), "ema_slow": round(float(sc), 2)},
        }
    return None


def signal_rsi_macd(df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    prev, curr = _last_two(df)
    if prev is None:
        return None
    hist_col = next((c for c in df.columns if str(c).startswith("MACDh_")), None)
    if hist_col is None:
        return None
    rp, rc = float(prev["rsi"]), float(curr["rsi"])
    hp, hc = float(prev[hist_col]), float(curr[hist_col])
    if rp < config.RSI_OVERSOLD and rc >= config.RSI_OVERSOLD and hc > hp:
        return {
            "strategy": "RSI + MACD",
            "side": "LONG",
            "price": float(curr["close"]),
            "reason": f"RSI from oversold ({rc:.1f}) + MACD up",
            "extra": {"rsi": round(rc, 1), "macd_hist": round(hc, 4)},
        }
    if rp > config.RSI_OVERBOUGHT and rc <= config.RSI_OVERBOUGHT and hc < hp:
        return {
            "strategy": "RSI + MACD",
            "side": "SHORT",
            "price": float(curr["close"]),
            "reason": f"RSI from overbought ({rc:.1f}) + MACD down",
            "extra": {"rsi": round(rc, 1), "macd_hist": round(hc, 4)},
        }
    return None


def signal_supertrend(df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    prev, curr = _last_two(df)
    if prev is None:
        return None
    dir_col = next((c for c in df.columns if str(c).startswith("SUPERTd_")), None)
    if dir_col is None:
        return None
    dp, dc = int(prev[dir_col]), int(curr[dir_col])
    if dp == -1 and dc == 1:
        return {
            "strategy": "Supertrend",
            "side": "LONG",
            "price": float(curr["close"]),
            "reason": "Supertrend bullish",
            "extra": {"supertrend_dir": dc},
        }
    if dp == 1 and dc == -1:
        return {
            "strategy": "Supertrend",
            "side": "SHORT",
            "price": float(curr["close"]),
            "reason": "Supertrend bearish",
            "extra": {"supertrend_dir": dc},
        }
    return None


def signal_ema_rsi_combo(df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    prev, curr = _last_two(df)
    if prev is None:
        return None
    price = float(curr["close"])
    ef, es = float(curr["ema_fast"]), float(curr["ema_slow"])
    rp, rc = float(prev["rsi"]), float(curr["rsi"])
    if price > ef > es and rp <= 50 < rc:
        return {
            "strategy": "EMA + RSI Combo",
            "side": "LONG",
            "price": price,
            "reason": "Price above EMA9/21 + RSI crossed 50 up",
            "extra": {"rsi": round(rc, 1), "ema_fast": round(ef, 2)},
        }
    if price < ef < es and rp >= 50 > rc:
        return {
            "strategy": "EMA + RSI Combo",
            "side": "SHORT",
            "price": price,
            "reason": "Price below EMA9/21 + RSI crossed 50 down",
            "extra": {"rsi": round(rc, 1), "ema_fast": round(ef, 2)},
        }
    return None


def _collect_raw(df: pd.DataFrame) -> List[Dict[str, Any]]:
    raw = []
    for enabler, fn in [
        ("ema_crossover", signal_ema_crossover),
        ("rsi_macd", signal_rsi_macd),
        ("supertrend", signal_supertrend),
        ("ema_rsi_combo", signal_ema_rsi_combo),
    ]:
        if config.STRATEGIES.get(enabler):
            s = fn(df)
            if s:
                raw.append(s)
    return raw


def get_all_signals(df: pd.DataFrame) -> List[Dict[str, Any]]:
    raw = _collect_raw(df)
    if not raw:
        return []

    atr_val = None
    if "atr" in df.columns and len(df) > 0:
        try:
            atr_val = float(df["atr"].iloc[-1])
        except Exception:
            pass

    regime = get_market_regime(df)
    adx = get_adx_value(df)

    long_sigs = [s for s in raw if s["side"] == "LONG"]
    short_sigs = [s for s in raw if s["side"] == "SHORT"]

    candidates: List[Dict[str, Any]] = []

    def build_confluence(side_sigs: List[Dict], side: str) -> Optional[Dict]:
        if len(side_sigs) < config.MIN_STRATEGIES_AGREE:
            return None
        ok, why = passes_quality_filters(df, side)
        if not ok:
            return None
        names = [s["strategy"] for s in side_sigs]
        reasons = [s["reason"] for s in side_sigs]
        strength = "STRONG" if len(side_sigs) >= 3 or adx >= config.ADX_STRONG else "MEDIUM"
        if config.HIGH_CONFIDENCE_ONLY and strength != "STRONG" and len(side_sigs) < 3:
            if not (len(side_sigs) >= 2 and adx >= config.ADX_STRONG):
                return None
            strength = "STRONG"
        extra = {}
        for s in side_sigs:
            extra.update(s.get("extra") or {})
        extra["strategies_count"] = len(side_sigs)
        extra["adx"] = round(adx, 1)
        return {
            "strategy": " + ".join(names),
            "side": side,
            "price": float(side_sigs[0]["price"]),
            "reason": " | ".join(reasons),
            "extra": extra,
            "atr": atr_val,
            "regime": regime,
            "strength": "СИЛЬНЫЙ" if strength == "STRONG" else "СРЕДНИЙ",
            "confluence": len(side_sigs),
        }

    for group, side in ((long_sigs, "LONG"), (short_sigs, "SHORT")):
        c = build_confluence(group, side)
        if c:
            candidates.append(c)

    if config.MIN_STRATEGIES_AGREE <= 1 and not candidates:
        for s in raw:
            ok, _ = passes_quality_filters(df, s["side"])
            if not ok:
                continue
            if atr_val:
                s["atr"] = atr_val
            s["regime"] = regime
            s["strength"] = "СРЕДНИЙ"
            s["confluence"] = 1
            candidates.append(s)

    return candidates


def get_trend_bias(df_htf: pd.DataFrame) -> Optional[str]:
    regime = get_market_regime(df_htf)
    if regime == "trend_up":
        return "LONG"
    if regime == "trend_down":
        return "SHORT"
    return None
