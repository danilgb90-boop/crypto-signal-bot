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
    """Grafik s napravleniem VVVERH / VNIZ."""
    plot_df = df.tail(60).copy()
    side = signal.get("side", "LONG")
    is_long = side == "LONG"
    direction_ru = "VVVERH" if is_long else "VNIZ"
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
    ax1.bar(x, plot_df["close"] - plot_df["open"], bottom=plot_df["open"], color=colors, width=0.7, alpha=0.9)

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
        ax1.annotate("", xy=(len(plot_df) - 1, tp1), xytext=(len(plot_df) - 1, price),
                     arrowprops=dict(arrowstyle="->", color=direction_color, lw=2.2))

    ax1.scatter([len(plot_df) - 1], [price], color=pc, s=120, zorder=6, edgecolors="white", linewidths=1.2, label="Entry")
    ax1.axhline(price, color="white", linestyle="-", linewidth=0.8, alpha=0.35)
    ax1.text(0.98, 0.95, direction_ru, transform=ax1.transAxes, fontsize=22, fontweight="bold",
             color=direction_color, ha="right", va="top",
             bbox=dict(boxstyle="round,pad=0.35", facecolor="#1a1a24", edgecolor=direction_color, alpha=0.92))
    ax1.set_title(f"{symbol}  {timeframe}  |  {side}  |  {direction_ru}  |  {signal.get('strategy', '')}",
                  color="white", fontsize=12, pad=10)
    ax1.tick_params(colors="#aaaaaa")
    ax1.legend(loc="upper left", fontsize=7.5, facecolor="#1a1a24", edgecolor="#444", labelcolor="white")
    ax1.grid(True, alpha=0.15, color="white")
    for spine in ax1.spines.values():
        spine.set_color("#333")

    if "rsi" in plot_df.columns:
        ax2.plot(x, plot_df["rsi"], color="#e040fb", linewidth=1.3)
        ax2.axhline(70, color="#ef5350", linestyle="--", linewidth=0.8, alpha=0.7)
        ax2.axhline(30, color="#26a69a", linestyle="--", linewidth=0.8, alpha=0.7)
        ax2.axhline(50, color="#888", linestyle=":", linewidth=0.7, alpha=0.5)
        ax2.set_ylim(0, 100)
        ax2.set_ylabel("RSI", color="#aaaaaa", fontsize=9)
        ax2.tick_params(colors="#aaaaaa")
        ax2.grid(True, alpha=0.15, color="white")
        for spine in ax2.spines.values():
            spine.set_color("#333")

    step = max(1, len(plot_df) // 6)
    ax2.set_xticks(x[::step])
    ax2.set_xticklabels([plot_df.index[i].strftime("%m-%d %H:%M") for i in range(0, len(plot_df), step)],
                        rotation=30, ha="right", fontsize=8, color="#aaaaaa")
    plt.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, facecolor=fig.get_facecolor(), edgecolor="none")
    plt.close(fig)
    buf.seek(0)
    return buf


def calc_levels(price: float, side: str, atr: Optional[float]):
    if atr and atr > 0:
        if side == "LONG":
            sl = price - config.ATR_SL_MULT * atr
            tp1 = price + config.ATR_TP1_MULT * atr
            tp2 = price + config.ATR_TP2_MULT * atr
        else:
            sl = price + config.ATR_SL_MULT * atr
            tp1 = price - config.ATR_TP1_MULT * atr
            tp2 = price - config.ATR_TP2_MULT * atr
        method = f"ATR(14) x {config.ATR_SL_MULT}  ·  {atr:,.2f}"
    else:
        if side == "LONG":
            sl, tp1, tp2 = price * 0.985, price * 1.02, price * 1.035
        else:
            sl, tp1, tp2 = price * 1.015, price * 0.98, price * 0.965
        method = "fixed %"
    return sl, tp1, tp2, method


def calc_position_size(price: float, sl: float) -> dict:
    us = user_settings.load()
    deposit = float(us.get("deposit", config.DEFAULT_DEPOSIT_USDT))
    risk_pct = float(us.get("risk_percent", config.RISK_PERCENT))
    risk_usd = deposit * (risk_pct / 100)
    stop_dist = abs(price - sl)
    if stop_dist <= 0:
        return {"risk_usd": risk_usd, "size_coins": 0, "size_usd": 0, "deposit": deposit, "risk_percent": risk_pct}
    size_coins = risk_usd / stop_dist
    return {
        "risk_usd": round(risk_usd, 2),
        "size_coins": round(size_coins, 6),
        "size_usd": round(size_coins * price, 2),
        "deposit": deposit,
        "risk_percent": risk_pct,
    }


def format_signal(symbol: str, timeframe: str, signal: dict) -> str:
    side = signal["side"]
    is_long = side == "LONG"
    price = float(signal["price"])
    strategy = signal["strategy"]
    reason = signal["reason"]
    regime = signal.get("regime", "")
    mtf = signal.get("mtf_confirm", False)
    strength = signal.get("strength", "MEDIUM")
    confluence = signal.get("confluence", 1)

    header = "LONG BUY" if is_long else "SHORT SELL"
    action = "Buy" if is_long else "Sell"
    arrow = "UP" if is_long else "DOWN"
    direction_ru = "UP" if is_long else "DOWN"
    strength_icon = "STRONG" if strength == "STRONG" or strength == "SILNIY" else "MED"

    atr = signal.get("atr")
    sl, tp1, tp2, method = calc_levels(price, side, atr)
    risk_pct = abs(price - sl) / price * 100
    tp1_pct = abs(tp1 - price) / price * 100
    tp2_pct = abs(tp2 - price) / price * 100
    pos = calc_position_size(price, sl)

    extras = "\n".join(f"  {k}:  <code>{v}</code>" for k, v in (signal.get("extra") or {}).items())
    quality_bits = [f"{strength_icon} {strength}", f"agree: {confluence}"]
    if mtf:
        quality_bits.append("MTF OK")
    if regime:
        quality_bits.append(regime)
    quality_str = " · ".join(quality_bits)
    now = datetime.now(timezone.utc).strftime("%d.%m.%Y  %H:%M UTC")

    return f"""<b>{header}</b>

{arrow}  <b>{symbol}</b>    ·    <code>{timeframe}</code>
Strategy:  <b>{strategy}</b>
Quality:  <b>{quality_str}</b>

DIRECTION:  <b>{direction_ru}</b>

ENTRY: <code>{price:,.2f}</code>
TP1: <code>{tp1:,.2f}</code> (+{tp1_pct:.2f}%)
TP2: <code>{tp2:,.2f}</code> (+{tp2_pct:.2f}%)
SL: <code>{sl:,.2f}</code> (-{risk_pct:.2f}%)

RR ~ 1:1.3 / 1:2 | {method}

Position (risk {pos['risk_percent']}% of {pos['deposit']:.0f} USDT)
Risk: <code>{pos['risk_usd']}</code> USDT
Size: <code>{pos['size_usd']}</code> USDT ~ <code>{pos['size_coins']}</code>
Leverage up to <b>{config.MAX_LEVERAGE_HINT}x</b>

Steps:
1. Open OKX / Bybit / Binance
2. Pair <code>{symbol}</code>
3. Entry near <code>{price:,.2f}</code>
4. Press <b>{action}</b>
5. Set SL <code>{sl:,.2f}</code>
6. TP1 50%, TP2 rest

Why: {reason}
{extras}

Not financial advice. Always use stop-loss.

<code>{now}</code>"""
