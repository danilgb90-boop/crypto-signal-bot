"""
Стратегии + жёсткие фильтры + confluence (согласие нескольких стратегий).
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

    bb = ta.bbands(df["close"], length=config.BB_PERIOD, std=config.BB_STD)
    if bb is not None:
        df = df.join(bb)

    stoch = ta.stochrsi(df["close"], length=config.STOCH_RSI_PERIOD)
    if stoch is not None:
        df = df.join(stoch)

    df["vol_ma"] = df["volume"].rolling(20).mean()
    df["mom"] = df["close"].pct_change(5)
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


def passes_quality_filters(df: pd.DataFrame, side: str, strict: bool = False) -> Tuple[bool, str]:
    if len(df) < 5:
        return False, "мало данных"

    curr = df.iloc[-1]
    regime = get_market_regime(df)
    adx = get_adx_value(df)

    if config.SKIP_FLAT_MARKET and regime == "flat":
        return False, "флэт (ADX низкий)"

    if config.REQUIRE_TREND_FILTER or strict:
        if side == "LONG" and regime != "trend_up":
            return False, "нет бычьего тренда"
        if side == "SHORT" and regime != "trend_down":
            return False, "нет медвежьего тренда"

    if config.MIN_VOLUME_RATIO > 0:
        vol = float(curr["volume"])
        vol_ma = float(curr["vol_ma"]) if pd.notna(curr.get("vol_ma")) else 0
        if vol_ma > 0 and vol < vol_ma * config.MIN_VOLUME_RATIO:
            return False, "слабый объём"

    min_adx = config.ADX_STRONG if (config.HIGH_CONFIDENCE_ONLY or strict) else config.ADX_TREND_MIN
    if adx < min_adx:
        return False, f"ADX {adx:.0f} < {min_adx}"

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
            "reason": f"EMA{config.EMA_FAST} пересекла EMA{config.EMA_SLOW} снизу вверх",
            "extra": {"ema_fast": round(float(fc), 2), "ema_slow": round(float(sc), 2)},
        }
    if fp >= sp and fc < sc:
        return {
            "strategy": "EMA Crossover",
            "side": "SHORT",
            "price": float(curr["close"]),
            "reason": f"EMA{config.EMA_FAST} пересекла EMA{config.EMA_SLOW} сверху вниз",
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
            "reason": f"RSI из перепроданности ({rc:.1f}) + MACD вверх",
            "extra": {"rsi": round(rc, 1), "macd_hist": round(hc, 4)},
        }
    if rp > config.RSI_OVERBOUGHT and rc <= config.RSI_OVERBOUGHT and hc < hp:
        return {
            "strategy": "RSI + MACD",
            "side": "SHORT",
            "price": float(curr["close"]),
            "reason": f"RSI из перекупленности ({rc:.1f}) + MACD вниз",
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
            "reason": "Supertrend → бычий",
            "extra": {"supertrend_dir": dc},
        }
    if dp == 1 and dc == -1:
        return {
            "strategy": "Supertrend",
            "side": "SHORT",
            "price": float(curr["close"]),
            "reason": "Supertrend → медвежий",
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
            "reason": "Цена выше EMA9/21 + RSI через 50 вверх",
            "extra": {"rsi": round(rc, 1), "ema_fast": round(ef, 2)},
        }
    if price < ef < es and rp >= 50 > rc:
        return {
            "strategy": "EMA + RSI Combo",
            "side": "SHORT",
            "price": price,
            "reason": "Цена ниже EMA9/21 + RSI через 50 вниз",
            "extra": {"rsi": round(rc, 1), "ema_fast": round(ef, 2)},
        }
    return None


def signal_bollinger(df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    prev, curr = _last_two(df)
    if prev is None:
        return None
    lower = next((c for c in df.columns if str(c).startswith("BBL_")), None)
    upper = next((c for c in df.columns if str(c).startswith("BBU_")), None)
    if not lower or not upper:
        return None
    price_p, price_c = float(prev["close"]), float(curr["close"])
    low_p, low_c = float(prev[lower]), float(curr[lower])
    up_p, up_c = float(prev[upper]), float(curr[upper])
    if price_p <= low_p and price_c > low_c and price_c > price_p:
        return {
            "strategy": "Bollinger Bounce",
            "side": "LONG",
            "price": price_c,
            "reason": "Отбой от нижней полосы Боллинджера",
            "extra": {"bb_lower": round(low_c, 2), "bb_upper": round(up_c, 2)},
        }
    if price_p >= up_p and price_c < up_c and price_c < price_p:
        return {
            "strategy": "Bollinger Bounce",
            "side": "SHORT",
            "price": price_c,
            "reason": "Отбой от верхней полосы Боллинджера",
            "extra": {"bb_lower": round(low_c, 2), "bb_upper": round(up_c, 2)},
        }
    return None


def signal_stoch_rsi(df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    prev, curr = _last_two(df)
    if prev is None:
        return None
    k_col = next((c for c in df.columns if "STOCHRSIk" in str(c) or str(c).startswith("STOCHRSIk")), None)
    if not k_col:
        return None
    kp, kc = float(prev[k_col]), float(curr[k_col])
    if kp < config.STOCH_OVERSOLD and kc > kp and kc >= config.STOCH_OVERSOLD:
        return {
            "strategy": "Stoch RSI",
            "side": "LONG",
            "price": float(curr["close"]),
            "reason": f"StochRSI выход из перепроданности ({kc:.1f})",
            "extra": {"stoch_k": round(kc, 1)},
        }
    if kp > config.STOCH_OVERBOUGHT and kc < kp and kc <= config.STOCH_OVERBOUGHT:
        return {
            "strategy": "Stoch RSI",
            "side": "SHORT",
            "price": float(curr["close"]),
            "reason": f"StochRSI выход из перекупленности ({kc:.1f})",
            "extra": {"stoch_k": round(kc, 1)},
        }
    return None


def signal_volume_momentum(df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    prev, curr = _last_two(df)
    if prev is None or len(df) < 10:
        return None
    vol = float(curr["volume"])
    vol_ma = float(curr["vol_ma"]) if pd.notna(curr.get("vol_ma")) else 0
    mom = float(curr["mom"]) if pd.notna(curr.get("mom")) else 0
    price = float(curr["close"])
    ef = float(curr["ema_fast"])
    if vol_ma <= 0:
        return None
    if vol > vol_ma * 1.4 and mom > 0.004 and price > ef:
        return {
            "strategy": "Volume Momentum",
            "side": "LONG",
            "price": price,
            "reason": f"Всплеск объёма + импульс вверх ({mom*100:.2f}%)",
            "extra": {"vol_ratio": round(vol / vol_ma, 2), "mom_pct": round(mom * 100, 2)},
        }
    if vol > vol_ma * 1.4 and mom < -0.004 and price < ef:
        return {
            "strategy": "Volume Momentum",
            "side": "SHORT",
            "price": price,
            "reason": f"Всплеск объёма + импульс вниз ({mom*100:.2f}%)",
            "extra": {"vol_ratio": round(vol / vol_ma, 2), "mom_pct": round(mom * 100, 2)},
        }
    return None


def _collect_raw(df: pd.DataFrame) -> List[Dict[str, Any]]:
    raw = []
    for enabler, fn in [
        ("ema_crossover", signal_ema_crossover),
        ("rsi_macd", signal_rsi_macd),
        ("supertrend", signal_supertrend),
        ("ema_rsi_combo", signal_ema_rsi_combo),
        ("bollinger", signal_bollinger),
        ("stoch_rsi", signal_stoch_rsi),
        ("volume_momentum", signal_volume_momentum),
    ]:
        if config.STRATEGIES.get(enabler):
            try:
                s = fn(df)
                if s:
                    raw.append(s)
            except Exception:
                continue
    return raw


def get_all_signals(df: pd.DataFrame, strict: bool = False) -> List[Dict[str, Any]]:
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
    min_agree = max(config.MIN_STRATEGIES_AGREE, 3 if strict else config.MIN_STRATEGIES_AGREE)

    long_sigs = [s for s in raw if s["side"] == "LONG"]
    short_sigs = [s for s in raw if s["side"] == "SHORT"]
    candidates: List[Dict[str, Any]] = []

    def build_confluence(side_sigs: List[Dict], side: str) -> Optional[Dict]:
        if len(side_sigs) < min_agree:
            return None
        ok, why = passes_quality_filters(df, side, strict=strict)
        if not ok:
            return None
        names = [s["strategy"] for s in side_sigs]
        reasons = [s["reason"] for s in side_sigs]
        strength = "СИЛЬНЫЙ" if len(side_sigs) >= 3 or adx >= config.ADX_STRONG else "СРЕДНИЙ"
        if (config.HIGH_CONFIDENCE_ONLY or strict) and strength != "СИЛЬНЫЙ":
            if not (len(side_sigs) >= 2 and adx >= config.ADX_STRONG):
                return None
            strength = "СИЛЬНЫЙ"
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
            "strength": strength,
            "confluence": len(side_sigs),
        }

    for group, side in ((long_sigs, "LONG"), (short_sigs, "SHORT")):
        c = build_confluence(group, side)
        if c:
            candidates.append(c)

    if min_agree <= 1 and not candidates:
        for s in raw:
            ok, _ = passes_quality_filters(df, s["side"], strict=strict)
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


def list_strategies() -> List[str]:
    return [k for k, v in config.STRATEGIES.items() if v]
