"""Chart generation and signal message formatting."""
from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

import config
import user_settings


def create_chart(df: pd.DataFrame, symbol: str, timeframe: str, signal: dict) -> io.BytesIO:
    """График с явным направлением рынка ВВЕРХ / ВНИЗ и точками входа/выхода."""
    plot_df = df.tail(60).copy()
    side = signal.get("side", "LONG")
    is_long = side == "LONG"
    direction_ru = "ВВЕРХ ▲" if is_long else "ВНИЗ ▼"
    direction_color = "#00e676" if is_long else "#ff1744"
    pc = direction_color

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(11, 7.5), gridspec_kw={"height_ratios": [3.2, 1]}, sharex=True
    )
    fig.patch.set_facecolor("#0d0d12")
    ax1.set_facecolor("#0d0d12")
    ax2.set_facecolor("#0d0d12")

    x = list(range(len(plot_df)))
    colors = ["#00c853" if c >= o else "#ff1744" for o, c in zip(plot_df["open"], plot_df["close"])]
    ax1.vlines(x, plot_df["low"], plot_df["high"], color="#555", linewidth=0.8, alpha=0.7)
    ax1.bar(
        x,
        plot_df["close"] - plot_df["open"],
        bottom=plot_df["open"],
        color=colors,
        width=0.7,
        alpha=0.9,
    )

    if "ema_fast" in plot_df.columns:
        ax1.plot(x, plot_df["ema_fast"], color="#ffd600", linewidth=1.2, label=f"EMA{config.EMA_FAST}")
    if "ema_slow" in plot_df.columns:
        ax1.plot(x, plot_df["ema_slow"], color="#2979ff", linewidth=1.2, label=f"EMA{config.EMA_SLOW}")

    price = float(signal["price"])
    atr = signal.get("atr")
    if atr and atr > 0:
        if is_long:
            sl = price - config.ATR_SL_MULT * atr
            tp1 = price + config.ATR_TP1_MULT * atr
            tp2 = price + config.ATR_TP2_MULT * atr
        else:
            sl = price + config.ATR_SL_MULT * atr
            tp1 = price - config.ATR_TP1_MULT * atr
            tp2 = price - config.ATR_TP2_MULT * atr
        ax1.axhline(sl, color="#ff1744", linestyle="--", linewidth=1.2, alpha=0.9, label=f"SL {sl:.0f}")
        ax1.axhline(tp1, color="#00e676", linestyle="--", linewidth=1.2, alpha=0.9, label=f"TP1 {tp1:.0f}")
        ax1.axhline(tp2, color="#69f0ae", linestyle=":", linewidth=1.2, alpha=0.85, label=f"TP2 {tp2:.0f}")
        ax1.annotate(
            "",
            xy=(len(plot_df) - 1, tp1),
            xytext=(len(plot_df) - 1, price),
            arrowprops=dict(arrowstyle="->", color=pc, lw=2.5),
        )

    ax1.axhline(price, color=pc, linestyle="-", linewidth=1.8, alpha=0.95, label=f"Вход {price:.0f}")
    ax1.scatter([len(plot_df) - 1], [price], color=pc, s=120, zorder=5, edgecolors="white", linewidths=1.5)

    ax1.set_title(
        f"{symbol}  {timeframe}   {direction_ru}",
        color=pc,
        fontsize=16,
        fontweight="bold",
        pad=12,
    )
    ax1.legend(loc="upper left", fontsize=8, facecolor="#1a1a22", edgecolor="#333", labelcolor="white")
    ax1.tick_params(colors="#aaa")
    ax1.spines["bottom"].set_color("#333")
    ax1.spines["top"].set_color("#333")
    ax1.spines["left"].set_color("#333")
    ax1.spines["right"].set_color("#333")
    ax1.yaxis.label.set_color("#aaa")
    ax1.grid(True, alpha=0.15, color="#444")

    # Большая метка направления
    ax1.text(
        0.98,
        0.95,
        direction_ru,
        transform=ax1.transAxes,
        fontsize=22,
        fontweight="bold",
        color=pc,
        ha="right",
        va="top",
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#0d0d12", edgecolor=pc, alpha=0.9),
    )

    # RSI
    if "rsi" in plot_df.columns:
        ax2.plot(x, plot_df["rsi"], color="#ab47bc", linewidth=1.3)
        ax2.axhline(70, color="#ff1744", linestyle="--", alpha=0.5, linewidth=0.8)
        ax2.axhline(30, color="#00e676", linestyle="--", alpha=0.5, linewidth=0.8)
        ax2.axhline(50, color="#555", linestyle=":", alpha=0.4)
        ax2.set_ylim(0, 100)
        ax2.set_ylabel("RSI", color="#aaa")
    ax2.tick_params(colors="#aaa")
    for spine in ax2.spines.values():
        spine.set_color("#333")
    ax2.grid(True, alpha=0.15, color="#444")

    plt.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, facecolor=fig.get_facecolor(), edgecolor="none")
    plt.close(fig)
    buf.seek(0)
    return buf


def calc_levels(price: float, side: str, atr: Optional[float] = None):
    """SL / TP1 / TP2 по ATR или % fallback."""
    if atr and atr > 0:
        if side == "LONG":
            sl = price - config.ATR_SL_MULT * atr
            tp1 = price + config.ATR_TP1_MULT * atr
            tp2 = price + config.ATR_TP2_MULT * atr
        else:
            sl = price + config.ATR_SL_MULT * atr
            tp1 = price - config.ATR_TP1_MULT * atr
            tp2 = price - config.ATR_TP2_MULT * atr
        return sl, tp1, tp2, "ATR"
    # fallback %
    pct_sl = 0.012
    pct_tp1 = 0.016
    pct_tp2 = 0.024
    if side == "LONG":
        sl = price * (1 - pct_sl)
        tp1 = price * (1 + pct_tp1)
        tp2 = price * (1 + pct_tp2)
    else:
        sl = price * (1 + pct_sl)
        tp1 = price * (1 - pct_tp1)
        tp2 = price * (1 - pct_tp2)
    return sl, tp1, tp2, "%"


def calc_position_size(price: float, sl: float) -> dict:
    us = user_settings.load()
    deposit = float(us.get("deposit", config.DEFAULT_DEPOSIT_USDT))
    risk_pct = float(us.get("risk_percent", config.RISK_PERCENT))
    risk_usd = deposit * (risk_pct / 100.0)
    dist = abs(price - sl)
    if dist <= 0:
        size_coins = 0.0
    else:
        size_coins = risk_usd / dist
    size_usd = size_coins * price
    return {
        "deposit": deposit,
        "risk_percent": risk_pct,
        "risk_usd": round(risk_usd, 2),
        "size_usd": round(size_usd, 2),
        "size_coins": round(size_coins, 6),
    }


def format_signal(symbol: str, timeframe: str, signal: dict) -> str:
    """Красивый текст сигнала с точками входа/выхода."""
    side = signal.get("side", "LONG")
    is_long = side == "LONG"
    price = float(signal["price"])
    strategy = signal.get("strategy", "?")
    reason = signal.get("reason", "")
    mtf = signal.get("mtf")
    regime = signal.get("regime")
    strength = signal.get("strength", "СРЕДНИЙ")
    confluence = signal.get("confluence", 1)

    header = "🟢  LONG  ·  ПОКУПКА" if is_long else "🔴  SHORT  ·  ПРОДАЖА"
    action = "Buy / Купить" if is_long else "Sell / Продать"
    arrow = "▲" if is_long else "▼"
    direction_ru = "ВВЕРХ ▲" if is_long else "ВНИЗ ▼"
    strength_icon = "🔥" if strength == "СИЛЬНЫЙ" else "⚡"

    atr = signal.get("atr")
    sl, tp1, tp2, method = calc_levels(price, side, atr)
    risk_pct = abs(price - sl) / price * 100
    tp1_pct = abs(tp1 - price) / price * 100
    tp2_pct = abs(tp2 - price) / price * 100
    pos = calc_position_size(price, sl)

    extras = "\n".join(f"  {k}:  <code>{v}</code>" for k, v in (signal.get("extra") or {}).items())
    quality_bits = [f"{strength_icon} {strength}", f"согласны: {confluence}"]
    if mtf:
        quality_bits.append("MTF ✓")
    if regime:
        quality_bits.append(regime)
    quality_str = " · ".join(quality_bits)
    now = datetime.now(timezone.utc).strftime("%d.%m.%Y  %H:%M UTC")

    exit_hint = (
        "Выход в прибыль: частично на TP1, остаток на TP2.\n"
        "Если цена идёт против — выход по Stop-Loss (ограничение убытка)."
    )

    return f"""<b>{header}</b>

{arrow}  <b>{symbol}</b>    ·    <code>{timeframe}</code>
Стратегия:  <b>{strategy}</b>
Качество:  <b>{quality_str}</b>

📈  <b>НАПРАВЛЕНИЕ РЫНКА:</b>  <b>{direction_ru}</b>

📍  <b>ТОЧКА ВХОДА</b>
<code>{price:,.2f}</code>

🚪  <b>ТОЧКИ ВЫХОДА</b>
• Take-Profit 1:  <code>{tp1:,.2f}</code>    <i>(+{tp1_pct:.2f}%)</i>
• Take-Profit 2:  <code>{tp2:,.2f}</code>    <i>(+{tp2_pct:.2f}%)</i>

🛡  <b>STOP-LOSS</b> (если пойдёт против)
<code>{sl:,.2f}</code>    <i>(−{risk_pct:.2f}%)</i>

📊  R:R  ≈  <b>1:1.3</b>  /  <b>1:2</b>
Метод уровней:  {method}

📐  <b>Размер позиции</b> (риск {pos['risk_percent']}% от {pos['deposit']:.0f} USDT)
Риск:  <code>{pos['risk_usd']}</code> USDT
Объём:  <code>{pos['size_usd']}</code> USDT  ≈  <code>{pos['size_coins']}</code>
Плечо:  до <b>{config.MAX_LEVERAGE_HINT}x</b>

📋  <b>Что сделать</b>
1. Открой  <b>OKX / Bybit / Binance</b>
2. Пара  <code>{symbol}</code>
3. Вход по рынку или лимитом около  <code>{price:,.2f}</code>
4. Нажми  <b>{action}</b>
5. Сразу поставь SL  <code>{sl:,.2f}</code>
6. TP1  <code>{tp1:,.2f}</code> — закрой 50%
7. TP2  <code>{tp2:,.2f}</code> — закрой остаток (SL в безубыток)

{exit_hint}

📌  <b>Почему сигнал</b>
{reason}
{extras}

⚠️  <i>Убыточные сделки бывают. Стоп обязателен.
Не финансовая рекомендация.</i>

<code>{now}</code>"""
