"""
Генерация графиков и форматирование сигналов.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import pandas as pd
import numpy as np
from datetime import datetime, timezone

from strategies import SignalResult


def generate_chart(ohlcv: list, result: SignalResult, symbol: str, timeframe: str) -> Optional[str]:
    if not ohlcv or len(ohlcv) < 20:
        return None
    df = pd.DataFrame(ohlcv, columns=["ts", "open", "high", "low", "close", "volume"])
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    df = df.tail(80).reset_index(drop=True)

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 7), gridspec_kw={"height_ratios": [3, 1]}, sharex=True)
    fig.patch.set_facecolor("#0e1117")
    ax1.set_facecolor("#0e1117")
    ax2.set_facecolor("#0e1117")

    # Candles
    width = 0.6
    for i, row in df.iterrows():
        color = "#26a69a" if row["close"] >= row["open"] else "#ef5350"
        ax1.plot([i, i], [row["low"], row["high"]], color=color, linewidth=0.8)
        ax1.add_patch(
            plt.Rectangle(
                (i - width / 2, min(row["open"], row["close"])),
                width,
                abs(row["close"] - row["open"]) or 0.0001,
                facecolor=color,
                edgecolor=color,
            )
        )

    # EMA
    if len(df) >= 20:
        ema20 = df["close"].ewm(span=20, adjust=False).mean()
        ax1.plot(range(len(df)), ema20, color="#f0b90b", linewidth=1.2, label="EMA20")
    if len(df) >= 50:
        ema50 = df["close"].ewm(span=50, adjust=False).mean()
        ax1.plot(range(len(df)), ema50, color="#2962ff", linewidth=1.2, label="EMA50")

    # Entry / SL / TP
    entry = result.entry
    sl = result.sl
    tp1 = result.tp1
    tp2 = result.tp2
    side = result.side

    ax1.axhline(entry, color="#ffffff", linestyle="--", linewidth=1.0, label=f"Вход {entry:.4f}")
    if sl:
        ax1.axhline(sl, color="#ef5350", linestyle=":", linewidth=1.0, label=f"SL {sl:.4f}")
    if tp1:
        ax1.axhline(tp1, color="#26a69a", linestyle=":", linewidth=1.0, label=f"TP1 {tp1:.4f}")
    if tp2:
        ax1.axhline(tp2, color="#00e676", linestyle=":", linewidth=0.9, label=f"TP2 {tp2:.4f}")

    # Direction arrow + label
    last_i = len(df) - 1
    last_price = df["close"].iloc[-1]
    direction = "ВВЕРХ" if side == "LONG" else "ВНИЗ"
    arrow_color = "#26a69a" if side == "LONG" else "#ef5350"
    dy = (df["high"].max() - df["low"].min()) * 0.08
    if side == "LONG":
        ax1.annotate(
            "",
            xy=(last_i, last_price + dy * 0.3),
            xytext=(last_i, last_price - dy),
            arrowprops=dict(arrowstyle="->", color=arrow_color, lw=2.5),
        )
    else:
        ax1.annotate(
            "",
            xy=(last_i, last_price - dy * 0.3),
            xytext=(last_i, last_price + dy),
            arrowprops=dict(arrowstyle="->", color=arrow_color, lw=2.5),
        )

    ax1.text(
        0.02,
        0.95,
        f"{symbol}  {timeframe}  →  {direction}",
        transform=ax1.transAxes,
        fontsize=14,
        fontweight="bold",
        color=arrow_color,
        verticalalignment="top",
        bbox=dict(boxstyle="round", facecolor="#1a1f2e", edgecolor=arrow_color, alpha=0.9),
    )

    ax1.set_title(f"{symbol} · {timeframe} · {side}", color="#e0e0e0", fontsize=12)
    ax1.legend(loc="upper left", fontsize=8, facecolor="#1a1f2e", edgecolor="#333", labelcolor="#ccc")
    ax1.tick_params(colors="#888")
    ax1.spines["bottom"].set_color("#333")
    ax1.spines["top"].set_color("#333")
    ax1.spines["left"].set_color("#333")
    ax1.spines["right"].set_color("#333")
    ax1.grid(True, alpha=0.15, color="#444")

    # RSI
    delta = df["close"].diff()
    gain = delta.where(delta > 0, 0.0).rolling(14).mean()
    loss = (-delta.where(delta < 0, 0.0)).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    ax2.plot(range(len(df)), rsi, color="#ab47bc", linewidth=1.3)
    ax2.axhline(70, color="#ef5350", linestyle="--", linewidth=0.7, alpha=0.7)
    ax2.axhline(30, color="#26a69a", linestyle="--", linewidth=0.7, alpha=0.7)
    ax2.set_ylim(0, 100)
    ax2.set_ylabel("RSI", color="#aaa", fontsize=9)
    ax2.tick_params(colors="#888")
    ax2.spines["bottom"].set_color("#333")
    ax2.spines["top"].set_color("#333")
    ax2.spines["left"].set_color("#333")
    ax2.spines["right"].set_color("#333")
    ax2.grid(True, alpha=0.15, color="#444")

    plt.tight_layout()
    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    fig.savefig(tmp.name, dpi=120, facecolor=fig.get_facecolor(), edgecolor="none")
    plt.close(fig)
    return tmp.name


def format_signal_message(result: SignalResult, settings: Any) -> str:
    side_emoji = "🟢" if result.side == "LONG" else "🔴"
    direction = "ВВЕРХ ⬆" if result.side == "LONG" else "ВНИЗ ⬇"
    risk = getattr(settings, "get_risk", lambda: 0.75)()
    deposit = getattr(settings, "get_deposit", lambda: 1000)()

    # Position size rough estimate
    entry = result.entry or 0
    sl = result.sl or entry
    risk_dist = abs(entry - sl) / entry if entry else 0
    pos_size = 0.0
    if risk_dist > 0 and deposit > 0:
        pos_size = (deposit * (risk / 100.0)) / risk_dist

    strategies_str = ", ".join(result.strategies) if result.strategies else "—"

    lines = [
        f"{side_emoji} <b>{result.side}</b>  ·  {result.symbol}  ·  {result.timeframe}",
        f"Направление рынка: <b>{direction}</b>",
        "",
        f"📍 <b>ТОЧКА ВХОДА</b>: <code>{result.entry:.4f}</code>",
        f"🛑 Stop-Loss: <code>{result.sl:.4f}</code>" if result.sl else "",
        f"🎯 TP1: <code>{result.tp1:.4f}</code>" if result.tp1 else "",
        f"🎯 TP2: <code>{result.tp2:.4f}</code>" if result.tp2 else "",
        "",
        f"Стратегии: {strategies_str}",
        f"Уверенность: {result.confidence}/4",
        f"Риск: {risk}% · Депозит: {deposit} USDT",
    ]
    if pos_size > 0:
        lines.append(f"Ориентир позиции: ~{pos_size:.2f} USDT (под риск)")

    lines.append("")
    lines.append("<i>Не финансовая рекомендация. Всегда ставь SL.</i>")
    return "\n".join([l for l in lines if l is not None])
