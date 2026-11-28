"""
Telegram Crypto Signal Bot Pro — расширенный функционал.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import ccxt.async_support as ccxt
from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from charting import generate_chart, format_signal_message
from config import (
    COOLDOWN_MINUTES,
    DAILY_SIGNAL_LIMIT,
    HIGH_CONFIDENCE_ONLY,
    PAIRS,
    RISK_PERCENT,
    TIMEFRAMES,
)
from strategies import analyze_market, SignalResult
from user_settings import UserSettings

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID", "").strip() or None

STATS_FILE = Path("signal_stats.json")
settings = UserSettings()

# Exchange fallback order
EXCHANGES = ["okx", "gate", "bybit"]

last_signals: Dict[str, float] = {}
daily_count = {"date": "", "count": 0}


def load_stats() -> Dict[str, Any]:
    if STATS_FILE.exists():
        try:
            return json.loads(STATS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"total": 0, "by_pair": {}, "by_tf": {}, "last": None}


def save_stats(stats: Dict[str, Any]) -> None:
    try:
        STATS_FILE.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning("Cannot save stats: %s", e)


async def create_exchange():
    for name in EXCHANGES:
        try:
            exchange_class = getattr(ccxt, name)
            exchange = exchange_class({"enableRateLimit": True, "options": {"defaultType": "swap"}})
            await exchange.load_markets()
            logger.info("Using exchange: %s", name)
            return exchange
        except Exception as e:
            logger.warning("Exchange %s failed: %s", name, e)
            continue
    raise RuntimeError("No working exchange found")


async def fetch_ohlcv(exchange, symbol: str, timeframe: str, limit: int = 200):
    try:
        ohlcv = await exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
        return ohlcv
    except Exception as e:
        logger.error("fetch_ohlcv %s %s: %s", symbol, timeframe, e)
        return None


def can_send_signal(key: str) -> bool:
    now = time.time()
    last = last_signals.get(key, 0)
    if now - last < COOLDOWN_MINUTES * 60:
        return False
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if daily_count["date"] != today:
        daily_count["date"] = today
        daily_count["count"] = 0
    if daily_count["count"] >= DAILY_SIGNAL_LIMIT:
        return False
    return True


def mark_signal_sent(key: str) -> None:
    last_signals[key] = time.time()
    daily_count["count"] += 1


async def check_markets(context: ContextTypes.DEFAULT_TYPE) -> None:
    if settings.is_paused():
        return
    app = context.application
    exchange = app.bot_data.get("exchange")
    if not exchange:
        try:
            exchange = await create_exchange()
            app.bot_data["exchange"] = exchange
        except Exception as e:
            logger.error("Exchange init failed: %s", e)
            return

    for symbol in PAIRS:
        if not settings.is_pair_enabled(symbol):
            continue
        for tf in TIMEFRAMES:
            key = f"{symbol}_{tf}"
            if not can_send_signal(key):
                continue
            try:
                ohlcv = await fetch_ohlcv(exchange, symbol, tf)
                if not ohlcv or len(ohlcv) < 50:
                    continue
                result = analyze_market(ohlcv, symbol, tf)
                if not result or not result.should_signal:
                    continue
                if HIGH_CONFIDENCE_ONLY and result.confidence < 2:
                    continue

                chart_path = None
                try:
                    chart_path = generate_chart(ohlcv, result, symbol, tf)
                except Exception as ce:
                    logger.warning("Chart error: %s", ce)

                msg = format_signal_message(result, settings)
                chat_ids = [TELEGRAM_CHAT_ID]
                if TELEGRAM_CHANNEL_ID:
                    chat_ids.append(TELEGRAM_CHANNEL_ID)

                for chat_id in chat_ids:
                    if not chat_id:
                        continue
                    try:
                        if chart_path and Path(chart_path).exists():
                            with open(chart_path, "rb") as photo:
                                await context.bot.send_photo(
                                    chat_id=chat_id,
                                    photo=photo,
                                    caption=msg,
                                    parse_mode=ParseMode.HTML,
                                )
                        else:
                            await context.bot.send_message(
                                chat_id=chat_id,
                                text=msg,
                                parse_mode=ParseMode.HTML,
                            )
                    except Exception as se:
                        logger.error("Send to %s failed: %s", chat_id, se)

                mark_signal_sent(key)
                stats = load_stats()
                stats["total"] = stats.get("total", 0) + 1
                stats.setdefault("by_pair", {})[symbol] = stats["by_pair"].get(symbol, 0) + 1
                stats.setdefault("by_tf", {})[tf] = stats["by_tf"].get(tf, 0) + 1
                stats["last"] = {
                    "symbol": symbol,
                    "tf": tf,
                    "side": result.side,
                    "entry": result.entry,
                    "time": datetime.now(timezone.utc).isoformat(),
                }
                save_stats(stats)

                if chart_path and Path(chart_path).exists():
                    try:
                        Path(chart_path).unlink()
                    except Exception:
                        pass

                await asyncio.sleep(1.5)
            except Exception as e:
                logger.error("check %s %s: %s", symbol, tf, e)


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    kb = [
        [
            InlineKeyboardButton("🔍 Проверить рынок", callback_data="check"),
            InlineKeyboardButton("📊 Статус", callback_data="status"),
        ],
        [
            InlineKeyboardButton("📈 Рынок", callback_data="market"),
            InlineKeyboardButton("📉 Статистика", callback_data="stats"),
        ],
        [
            InlineKeyboardButton("⚙️ Настройки", callback_data="settings"),
            InlineKeyboardButton("⏸ Пауза" if not settings.is_paused() else "▶ Продолжить", callback_data="toggle_pause"),
        ],
        [InlineKeyboardButton("📋 Последний сигнал", callback_data="last")],
    ]
    text = (
        "<b>Crypto Signal Bot Pro</b>\n\n"
        "Сигналы BTC/USDT и ETH/USDT\n"
        "Таймфреймы: 15m / 1h\n"
        "Графики + точка входа / выхода + направление\n\n"
        "Выберите действие:"
    )
    await update.effective_message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)


async def check_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    await msg.reply_text("⏳ Анализирую рынок...")
    await check_markets(context)
    await msg.reply_text("✅ Проверка завершена. Если были сильные сигналы — они отправлены.")


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    paused = settings.is_paused()
    text = (
        f"<b>Статус бота</b>\n"
        f"Пауза: {'да' if paused else 'нет'}\n"
        f"High Confidence: {'вкл' if HIGH_CONFIDENCE_ONLY else 'выкл'}\n"
        f"Риск: {settings.get_risk()}%\n"
        f"Депозит: {settings.get_deposit()} USDT\n"
        f"Пары: {', '.join(PAIRS)}\n"
        f"Таймфреймы: {', '.join(TIMEFRAMES)}\n"
        f"Дневной лимит сигналов: {DAILY_SIGNAL_LIMIT}\n"
        f"Сегодня отправлено: {daily_count.get('count', 0)}"
    )
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    stats = load_stats()
    text = (
        f"<b>Статистика</b>\n"
        f"Всего сигналов: {stats.get('total', 0)}\n"
        f"По парам: {stats.get('by_pair', {})}\n"
        f"По TF: {stats.get('by_tf', {})}\n"
    )
    last = stats.get("last")
    if last:
        text += f"Последний: {last.get('symbol')} {last.get('tf')} {last.get('side')} @ {last.get('entry')}"
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)


async def market_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    exchange = context.application.bot_data.get("exchange")
    if not exchange:
        try:
            exchange = await create_exchange()
            context.application.bot_data["exchange"] = exchange
        except Exception as e:
            await update.effective_message.reply_text(f"Биржа недоступна: {e}")
            return
    lines = ["<b>Рынок сейчас</b>"]
    for symbol in PAIRS:
        try:
            ticker = await exchange.fetch_ticker(symbol)
            price = ticker.get("last") or ticker.get("close")
            ohlcv = await fetch_ohlcv(exchange, symbol, "15m", limit=50)
            rsi_val = "—"
            if ohlcv:
                from strategies import calc_rsi
                import pandas as pd
                df = pd.DataFrame(ohlcv, columns=["ts", "o", "h", "l", "c", "v"])
                rsi = calc_rsi(df["c"])
                if rsi is not None and len(rsi):
                    rsi_val = f"{rsi.iloc[-1]:.1f}"
            lines.append(f"{symbol}: <b>{price}</b> | RSI(15m): {rsi_val}")
        except Exception as e:
            lines.append(f"{symbol}: ошибка {e}")
    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def settings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        f"<b>Настройки</b>\n"
        f"Депозит: {settings.get_deposit()} USDT\n"
        f"Риск: {settings.get_risk()}%\n"
        f"Пауза: {'да' if settings.is_paused() else 'нет'}\n\n"
        f"/deposit 1000 — установить депозит\n"
        f"/risk 0.75 — риск на сделку %\n"
        f"/pause — пауза / снять паузу"
    )
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)


async def deposit_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.effective_message.reply_text("Использование: /deposit 1000")
        return
    try:
        val = float(context.args[0])
        settings.set_deposit(val)
        await update.effective_message.reply_text(f"Депозит установлен: {val} USDT")
    except ValueError:
        await update.effective_message.reply_text("Нужно число, например /deposit 1000")


async def risk_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.effective_message.reply_text("Использование: /risk 0.75")
        return
    try:
        val = float(context.args[0])
        settings.set_risk(val)
        await update.effective_message.reply_text(f"Риск установлен: {val}%")
    except ValueError:
        await update.effective_message.reply_text("Нужно число, например /risk 0.75")


async def pause_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings.toggle_pause()
    state = "на паузе" if settings.is_paused() else "работает"
    await update.effective_message.reply_text(f"Бот теперь {state}")


async def last_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    stats = load_stats()
    last = stats.get("last")
    if not last:
        await update.effective_message.reply_text("Пока нет сигналов")
        return
    text = (
        f"Последний сигнал:\n"
        f"{last.get('symbol')} {last.get('tf')} {last.get('side')}\n"
        f"Вход: {last.get('entry')}\n"
        f"Время: {last.get('time')}"
    )
    await update.effective_message.reply_text(text)


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    data = query.data
    if data == "check":
        await query.edit_message_text("⏳ Анализирую...")
        await check_markets(context)
        await query.edit_message_text("✅ Проверка завершена")
    elif data == "status":
        await status_cmd(update, context)
    elif data == "stats":
        await stats_cmd(update, context)
    elif data == "market":
        await market_cmd(update, context)
    elif data == "settings":
        await settings_cmd(update, context)
    elif data == "toggle_pause":
        settings.toggle_pause()
        await query.edit_message_text("Пауза: " + ("вкл" if settings.is_paused() else "выкл"))
    elif data == "last":
        await last_cmd(update, context)


async def post_init(app: Application) -> None:
    try:
        exchange = await create_exchange()
        app.bot_data["exchange"] = exchange
    except Exception as e:
        logger.error("post_init exchange: %s", e)
    job_queue = app.job_queue
    if job_queue:
        job_queue.run_repeating(check_markets, interval=90, first=10)
        logger.info("Background job scheduled every 90s")


async def post_shutdown(app: Application) -> None:
    exchange = app.bot_data.get("exchange")
    if exchange:
        await exchange.close()


def main() -> None:
    if not TELEGRAM_TOKEN:
        raise SystemExit("TELEGRAM_TOKEN not set")
    if not TELEGRAM_CHAT_ID:
        logger.warning("TELEGRAM_CHAT_ID not set — signals will not be delivered")

    app = (
        Application.builder()
        .token(TELEGRAM_TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("check", check_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("market", market_cmd))
    app.add_handler(CommandHandler("settings", settings_cmd))
    app.add_handler(CommandHandler("deposit", deposit_cmd))
    app.add_handler(CommandHandler("risk", risk_cmd))
    app.add_handler(CommandHandler("pause", pause_cmd))
    app.add_handler(CommandHandler("last", last_cmd))
    app.add_handler(CallbackQueryHandler(button_handler))

    logger.info("Bot starting...")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
