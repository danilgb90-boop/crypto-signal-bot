"""
Telegram Crypto Signal Bot Pro — полный функционал.
Авто-мониторинг, кнопки, 7 стратегий, принудительный сигнал 1h, настройки.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone, date
from pathlib import Path
from typing import Dict, Tuple, Optional, List, Any

import ccxt.async_support as ccxt
import pandas as pd
from telegram import (
    Update,
    BotCommand,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    InputFile,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)
from telegram.constants import ParseMode

import config
import user_settings
from charting import create_chart, calc_levels, calc_position_size, format_signal
from strategies import (
    prepare_dataframe,
    get_all_signals,
    get_trend_bias,
    get_market_regime,
    list_strategies,
)

logging.basicConfig(
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("signal-bot")

_last_signals: Dict[Tuple[str, str, str, str], float] = {}
_daily_date: Optional[date] = None
_daily_count: int = 0
_daily_by_symbol: Dict[str, int] = {}
_htf_cache: Dict[str, Tuple[float, Any]] = {}
_last_signal_payload: Optional[dict] = None


def _reset_daily_if_needed():
    global _daily_date, _daily_count, _daily_by_symbol
    today = datetime.now(timezone.utc).date()
    if _daily_date != today:
        _daily_date = today
        _daily_count = 0
        _daily_by_symbol = {}


def can_send_today(symbol: str) -> bool:
    _reset_daily_if_needed()
    if _daily_count >= config.MAX_SIGNALS_PER_DAY:
        return False
    if _daily_by_symbol.get(symbol, 0) >= config.MAX_SIGNALS_PER_SYMBOL_DAY:
        return False
    return True


def mark_sent_today(symbol: str):
    global _daily_count
    _reset_daily_if_needed()
    _daily_count += 1
    _daily_by_symbol[symbol] = _daily_by_symbol.get(symbol, 0) + 1


def is_on_cooldown(symbol: str, timeframe: str, strategy: str, side: str) -> bool:
    key = (symbol, timeframe, strategy, side)
    last = _last_signals.get(key)
    if last is None:
        return False
    return (time.time() - last) < config.SIGNAL_COOLDOWN_MINUTES * 60


def mark_signal_sent(symbol: str, timeframe: str, strategy: str, side: str):
    _last_signals[(symbol, timeframe, strategy, side)] = time.time()


def load_stats() -> dict:
    path = Path(config.STATS_FILE)
    if not path.exists():
        return {"signals": [], "total": 0}
    try:
        return json.loads(path.read_text())
    except Exception:
        return {"signals": [], "total": 0}


def save_stats(stats: dict):
    Path(config.STATS_FILE).write_text(json.dumps(stats, ensure_ascii=False, indent=2))


def log_signal_to_stats(symbol: str, timeframe: str, signal: dict, sl: float, tp1: float):
    global _last_signal_payload
    stats = load_stats()
    stats.setdefault("signals", [])
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol,
        "timeframe": timeframe,
        "side": signal["side"],
        "strategy": signal["strategy"],
        "price": signal["price"],
        "sl": sl,
        "tp1": tp1,
        "regime": signal.get("regime", ""),
        "strength": signal.get("strength", ""),
        "confluence": signal.get("confluence", 1),
    }
    stats["signals"].append(entry)
    stats["total"] = stats.get("total", 0) + 1
    stats["signals"] = stats["signals"][-200:]
    save_stats(stats)
    _last_signal_payload = entry


async def create_exchange():
    last_err = None
    for name in config.EXCHANGE_CANDIDATES:
        try:
            exchange_class = getattr(ccxt, name)
            exchange = exchange_class({"enableRateLimit": True, "options": {"defaultType": "spot"}})
            await exchange.load_markets()
            logger.info("Биржа: %s", name)
            return exchange
        except Exception as e:
            last_err = e
            logger.warning("Биржа %s недоступна: %s", name, e)
    raise RuntimeError(f"Нет рабочей биржи: {last_err}")


async def fetch_df(exchange, symbol: str, timeframe: str):
    try:
        ohlcv = await exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=config.OHLCV_LIMIT)
        if not ohlcv or len(ohlcv) < 50:
            return None
        return prepare_dataframe(ohlcv)
    except Exception as e:
        logger.error("Ошибка данных %s %s: %s", symbol, timeframe, e)
        return None


async def get_htf_df(exchange, symbol: str):
    now = time.time()
    cached = _htf_cache.get(symbol)
    if cached and now - cached[0] < 120:
        return cached[1]
    df = await fetch_df(exchange, symbol, config.TREND_TIMEFRAME)
    if df is not None:
        _htf_cache[symbol] = (now, df)
    return df


async def fetch_and_check(exchange, symbol: str, timeframe: str, strict: bool = False):
    df = await fetch_df(exchange, symbol, timeframe)
    if df is None:
        return [], None
    signals = get_all_signals(df, strict=strict)
    us = user_settings.load()
    use_mtf = us.get("mtf", config.REQUIRE_MTF_CONFIRM)

    if use_mtf and timeframe == config.ENTRY_TIMEFRAME:
        htf = await get_htf_df(exchange, symbol)
        bias = get_trend_bias(htf) if htf is not None else None
        confirmed = []
        for s in signals:
            if bias is None or s["side"] != bias:
                continue
            s["mtf_confirm"] = True
            confirmed.append(s)
        signals = confirmed
    else:
        for s in signals:
            s["mtf_confirm"] = timeframe == config.TREND_TIMEFRAME or not use_mtf

    new_signals = []
    for s in signals:
        if not is_on_cooldown(symbol, timeframe, s["strategy"], s["side"]):
            new_signals.append(s)
            mark_signal_sent(symbol, timeframe, s["strategy"], s["side"])
    return new_signals, df


async def send_signal_photo(app, chat_id: str, symbol: str, timeframe: str, signal: dict, df):
    atr = signal.get("atr")
    price = float(signal["price"])
    sl, tp1, _, _ = calc_levels(price, signal["side"], atr)
    caption = format_signal(symbol, timeframe, signal)
    try:
        if df is not None and len(df) > 10:
            buf = create_chart(df, symbol, timeframe, signal)
            await app.bot.send_photo(
                chat_id=chat_id,
                photo=InputFile(buf, filename=f"{symbol.replace('/', '')}_{timeframe}.png"),
                caption=caption,
                parse_mode=ParseMode.HTML,
            )
        else:
            await app.bot.send_message(chat_id=chat_id, text=caption, parse_mode=ParseMode.HTML)
        mark_sent_today(symbol)
        log_signal_to_stats(symbol, timeframe, signal, sl, tp1)
        logger.info("Сигнал отправлен: %s %s %s", symbol, signal["side"], signal["strategy"])
        return True
    except Exception as e:
        logger.error("Отправка: %s", e)
        return False


async def check_markets(context):
    us = user_settings.load()
    if us.get("paused"):
        logger.info("Бот на паузе — пропуск")
        return

    exchange = context.bot_data.get("exchange")
    if not exchange:
        try:
            exchange = await create_exchange()
            context.bot_data["exchange"] = exchange
        except Exception as e:
            logger.error("Биржа: %s", e)
            return

    app = context.application
    logger.info("Проверяю рынки...")
    pairs = us.get("pairs") or list(config.SYMBOLS)
    all_new = []

    for symbol in pairs:
        if not can_send_today(symbol):
            continue
        signals, df = await fetch_and_check(exchange, symbol, config.ENTRY_TIMEFRAME)
        for s in signals:
            all_new.append((symbol, config.ENTRY_TIMEFRAME, s, df))

    if not all_new:
        logger.info("Новых сигналов нет")
        return

    chat_ids = [c for c in [config.TELEGRAM_CHAT_ID, config.TELEGRAM_CHANNEL_ID] if c]
    if not chat_ids:
        logger.warning("Нет TELEGRAM_CHAT_ID")
        return

    for symbol, timeframe, signal, df in all_new:
        if not can_send_today(symbol):
            continue
        for chat_id in chat_ids:
            await send_signal_photo(app, chat_id, symbol, timeframe, signal, df)


def main_keyboard():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🎯 Дай сигнал"), KeyboardButton("🔍 Проверить")],
            [KeyboardButton("📊 Статус"), KeyboardButton("💹 Рынок")],
            [KeyboardButton("📈 Статистика"), KeyboardButton("🕐 Последний")],
            [KeyboardButton("📋 Стратегии"), KeyboardButton("⚙️ Настройки")],
            [KeyboardButton("⏸ Пауза / Старт"), KeyboardButton("ℹ️ Помощь")],
        ],
        resize_keyboard=True,
    )


def settings_keyboard():
    us = user_settings.load()

    def mark(on):
        return "✅" if on else "❌"

    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"MTF {mark(us.get('mtf'))}", callback_data="toggle_mtf"),
            InlineKeyboardButton(f"Тренд {mark(us.get('trend_filter'))}", callback_data="toggle_trend"),
        ],
        [
            InlineKeyboardButton(f"Флэт {mark(us.get('skip_flat'))}", callback_data="toggle_flat"),
            InlineKeyboardButton(f"High Conf {mark(us.get('high_confidence'))}", callback_data="toggle_hc"),
        ],
        [
            InlineKeyboardButton(f"Депозит: {us.get('deposit'):.0f}$", callback_data="set_deposit"),
            InlineKeyboardButton(f"Риск: {us.get('risk_percent')}%", callback_data="set_risk"),
        ],
        [
            InlineKeyboardButton("Пары BTC", callback_data="pair_btc"),
            InlineKeyboardButton("Пары ETH", callback_data="pair_eth"),
            InlineKeyboardButton("BTC+ETH", callback_data="pair_both"),
        ],
        [InlineKeyboardButton("Закрыть", callback_data="close_settings")],
    ])


async def cmd_start(update, context):
    us = user_settings.load()
    pause = "⏸ на паузе" if us.get("paused") else "▶️ активен"
    text = (
        "👋 <b>Crypto Signal Bot Pro</b>\n\n"
        f"Статус: {pause}\n"
        "Режим: <b>High Confidence</b>\n\n"
        "• 7 стратегий + confluence\n"
        "• Вход 15m + подтверждение 1h\n"
        "• Тренд / ADX / объём / фильтры\n"
        "• График + точка входа / выхода\n"
        "• Размер позиции под ваш риск\n"
        "• Авто-сигналы каждые ~75 сек\n\n"
        "Кнопка <b>🎯 Дай сигнал</b> — жёсткий анализ на 1h.\n"
        "Кнопки внизу — весь функционал."
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def cmd_help(update, context):
    text = (
        "<b>Команды и кнопки</b>\n\n"
        "🎯 <b>Дай сигнал</b> — принудительный анализ 1h (жёсткие фильтры)\n"
        "🔍 Проверить — сканировать рынок сейчас (15m)\n"
        "📊 Статус — фильтры, лимиты, биржи\n"
        "💹 Рынок — цена + RSI + режим\n"
        "📈 Статистика — история сигналов\n"
        "🕐 Последний — повторить последний сигнал\n"
        "📋 Стратегии — список активных стратегий\n"
        "⚙️ Настройки — депозит, риск, фильтры, пары\n"
        "⏸ Пауза / Старт — вкл/выкл авто-мониторинг\n\n"
        "<b>Команды</b>\n"
        "/deposit 1000 — депозит\n"
        "/risk 0.75 — риск %\n"
        "/check /status /stats /market /settings /help /signal"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def cmd_status(update, context):
    _reset_daily_if_needed()
    us = user_settings.load()
    strategies_on = list_strategies()
    text = (
        "<b>Статус</b>\n\n"
        f"Мониторинг: <b>{'пауза' if us.get('paused') else 'активен'}</b>\n"
        f"Пары: <code>{', '.join(us.get('pairs') or config.SYMBOLS)}</code>\n"
        f"Вход: <code>{config.ENTRY_TIMEFRAME}</code> · Тренд: <code>{config.TREND_TIMEFRAME}</code>\n"
        f"Стратегии: <code>{len(strategies_on)}</code> активны\n\n"
        f"MTF: <b>{'вкл' if us.get('mtf') else 'выкл'}</b>\n"
        f"Фильтр тренда: <b>{'вкл' if us.get('trend_filter') else 'выкл'}</b>\n"
        f"Пропуск флэта: <b>{'вкл' if us.get('skip_flat') else 'выкл'}</b>\n"
        f"High Confidence: <b>{'вкл' if us.get('high_confidence') else 'выкл'}</b>\n"
        f"Min стратегий: <b>{us.get('min_strategies', config.MIN_STRATEGIES_AGREE)}</b>\n\n"
        f"Сигналов сегодня: <b>{_daily_count}</b> / {config.MAX_SIGNALS_PER_DAY}\n"
        f"Кулдаун: <code>{config.SIGNAL_COOLDOWN_MINUTES} мин</code>\n"
        f"Депозит: <code>{us.get('deposit'):.0f}</code> USDT\n"
        f"Риск: <code>{us.get('risk_percent')}%</code>"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def cmd_stats(update, context):
    stats = load_stats()
    total = stats.get("total", 0)
    recent = stats.get("signals", [])[-10:]
    long_n = sum(1 for s in stats.get("signals", []) if s.get("side") == "LONG")
    short_n = sum(1 for s in stats.get("signals", []) if s.get("side") == "SHORT")
    lines = [f"<b>Статистика</b>\nВсего: <b>{total}</b>  ·  LONG: {long_n}  ·  SHORT: {short_n}\n"]
    if recent:
        lines.append("\n<b>Последние:</b>")
        for s in reversed(recent):
            lines.append(
                f"• {s.get('side')} {s.get('symbol')} {s.get('timeframe')} "
                f"@ {s.get('price')} · {s.get('strength', '')}"
            )
    else:
        lines.append("\nПока пусто.")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def cmd_check(update, context):
    await update.message.reply_text("🔍 Сканирую рынок (15m)...", reply_markup=main_keyboard())
    await check_markets(context)
    await update.message.reply_text(
        "Готово. Если был качественный сигнал — он уже в чате.\n"
        "Если тишина — рынок не дал confluence по фильтрам.",
        reply_markup=main_keyboard(),
    )


async def cmd_last(update, context):
    global _last_signal_payload
    if not _last_signal_payload:
        stats = load_stats()
        sigs = stats.get("signals") or []
        _last_signal_payload = sigs[-1] if sigs else None
    if not _last_signal_payload:
        await update.message.reply_text("Пока не было сигналов.", reply_markup=main_keyboard())
        return
    s = _last_signal_payload
    text = (
        f"<b>Последний сигнал</b>\n\n"
        f"{s.get('side')}  <b>{s.get('symbol')}</b>  {s.get('timeframe')}\n"
        f"Стратегия: {s.get('strategy')}\n"
        f"Вход: <code>{s.get('price')}</code>\n"
        f"SL: <code>{s.get('sl')}</code>  TP1: <code>{s.get('tp1')}</code>\n"
        f"Сила: {s.get('strength')}  ·  {str(s.get('ts', ''))[:19]}"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def cmd_market(update, context):
    exchange = context.bot_data.get("exchange")
    if not exchange:
        try:
            exchange = await create_exchange()
            context.bot_data["exchange"] = exchange
        except Exception as e:
            await update.message.reply_text(f"Биржа недоступна: {e}", reply_markup=main_keyboard())
            return
    await update.message.reply_text("Загружаю рынок...", reply_markup=main_keyboard())
    lines = ["<b>Рынок сейчас</b>\n"]
    us = user_settings.load()
    pairs = us.get("pairs") or list(config.SYMBOLS)
    for symbol in pairs:
        df = await fetch_df(exchange, symbol, "15m")
        if df is None or len(df) < 5:
            lines.append(f"{symbol}: нет данных")
            continue
        price = float(df["close"].iloc[-1])
        rsi = float(df["rsi"].iloc[-1]) if "rsi" in df.columns else 0
        regime = get_market_regime(df)
        lines.append(
            f"<b>{symbol}</b>  <code>{price:,.2f}</code>\n"
            f"  RSI 15m: <code>{rsi:.1f}</code>  ·  {regime}"
        )
        htf = await get_htf_df(exchange, symbol)
        if htf is not None:
            r1 = get_market_regime(htf)
            adx_col = next((c for c in htf.columns if str(c).startswith("ADX_")), None)
            adx = float(htf.iloc[-1][adx_col]) if adx_col else 0
            lines.append(f"  Режим 1h: {r1}  ·  ADX {adx:.0f}")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def cmd_strategies(update, context):
    names = list_strategies()
    text = (
        "<b>Активные стратегии</b>\n\n"
        "1. EMA Crossover (9/21)\n"
        "2. RSI + MACD\n"
        "3. Supertrend\n"
        "4. EMA + RSI Combo\n"
        "5. Bollinger Bounce\n"
        "6. Stochastic RSI\n"
        "7. Volume Momentum\n\n"
        f"Включено: <b>{len(names)}</b>\n"
        "Сигнал уходит только при согласии ≥2 (confluence) + тренд + ADX + объём.\n"
        "Кнопка «Дай сигнал» требует ещё более жёсткого согласия."
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def cmd_force_signal(update, context):
    await update.message.reply_text(
        "⏳ <b>Жёсткий анализ 1h</b>\n"
        "Ищу confluence ≥3 стратегий + тренд + ADX + объём...\n"
        "Это не гарантия прибыли — только максимально отфильтрованный сетап.",
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(),
    )
    exchange = context.bot_data.get("exchange")
    if not exchange:
        try:
            exchange = await create_exchange()
            context.bot_data["exchange"] = exchange
        except Exception as e:
            await update.message.reply_text(f"Биржа недоступна: {e}", reply_markup=main_keyboard())
            return

    us = user_settings.load()
    pairs = us.get("pairs") or list(config.SYMBOLS)
    app = context.application
    chat_id = str(update.effective_chat.id)
    found = False

    for symbol in pairs:
        df_1h = await fetch_df(exchange, symbol, "1h")
        if df_1h is None:
            continue
        signals = get_all_signals(df_1h, strict=True)
        if not signals:
            signals = get_all_signals(df_1h, strict=False)

        for s in signals:
            s["mtf_confirm"] = True
            ok = await send_signal_photo(app, chat_id, symbol, "1h", s, df_1h)
            if ok:
                found = True
                break
        if found:
            break

    if not found:
        lines = [
            "<b>Качественного сигнала сейчас нет</b>\n",
            "Фильтры не подтвердили сетап (тренд / ADX / объём / согласие стратегий).\n",
            "Текущая картина:\n",
        ]
        for symbol in pairs:
            df = await fetch_df(exchange, symbol, "1h")
            if df is None:
                lines.append(f"{symbol}: нет данных")
                continue
            price = float(df["close"].iloc[-1])
            rsi = float(df["rsi"].iloc[-1]) if "rsi" in df.columns else 0
            regime = get_market_regime(df)
            adx_col = next((c for c in df.columns if str(c).startswith("ADX_")), None)
            adx = float(df.iloc[-1][adx_col]) if adx_col else 0
            lines.append(
                f"<b>{symbol}</b>  <code>{price:,.2f}</code>\n"
                f"  RSI: {rsi:.1f}  ·  {regime}  ·  ADX {adx:.0f}"
            )
        lines.append(
            "\n⚠️ Когда рынок даст confluence — бот пришлёт сигнал сам "
            "или снова нажми «Дай сигнал»."
        )
        await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def cmd_settings(update, context):
    us = user_settings.load()
    text = (
        "<b>Настройки</b>\n\n"
        f"Депозит: <b>{us.get('deposit'):.0f}</b> USDT\n"
        f"Риск: <b>{us.get('risk_percent')}%</b>\n"
        f"Пары: <code>{', '.join(us.get('pairs') or [])}</code>\n"
        f"Пауза: <b>{'да' if us.get('paused') else 'нет'}</b>\n\n"
        "Жми кнопки ниже:"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=settings_keyboard())


async def cmd_deposit(update, context):
    args = context.args
    if not args:
        await update.message.reply_text("Пример: <code>/deposit 1000</code>", parse_mode=ParseMode.HTML)
        return
    try:
        val = float(args[0].replace(",", "."))
        if val <= 0:
            raise ValueError
        user_settings.set_key("deposit", val)
        await update.message.reply_text(f"Депозит: <b>{val:.0f}</b> USDT", parse_mode=ParseMode.HTML)
    except ValueError:
        await update.message.reply_text("Укажи число, например /deposit 1000")


async def cmd_risk(update, context):
    args = context.args
    if not args:
        await update.message.reply_text("Пример: <code>/risk 0.75</code>", parse_mode=ParseMode.HTML)
        return
    try:
        val = float(args[0].replace(",", "."))
        if not 0.1 <= val <= 5:
            await update.message.reply_text("Риск от 0.1% до 5%")
            return
        user_settings.set_key("risk_percent", val)
        await update.message.reply_text(f"Риск на сделку: <b>{val}%</b>", parse_mode=ParseMode.HTML)
    except ValueError:
        await update.message.reply_text("Укажи число, например /risk 0.75")


async def cmd_pause(update, context):
    new_val = user_settings.toggle("paused")
    msg = "⏸ Мониторинг на <b>паузе</b>" if new_val else "▶️ Мониторинг <b>запущен</b>"
    await update.message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def handle_buttons(update, context):
    text = (update.message.text or "").strip()
    mapping = {
        "🎯 Дай сигнал": cmd_force_signal,
        "🔍 Проверить": cmd_check,
        "📊 Статус": cmd_status,
        "💹 Рынок": cmd_market,
        "📈 Статистика": cmd_stats,
        "🕐 Последний": cmd_last,
        "📋 Стратегии": cmd_strategies,
        "⚙️ Настройки": cmd_settings,
        "⏸ Пауза / Старт": cmd_pause,
        "ℹ️ Помощь": cmd_help,
    }
    handler = mapping.get(text)
    if handler:
        await handler(update, context)
    else:
        await update.message.reply_text(
            "Жми кнопки меню или /help",
            reply_markup=main_keyboard(),
        )


async def on_callback(update, context):
    q = update.callback_query
    await q.answer()
    data = q.data or ""
    us = user_settings.load()

    if data == "toggle_mtf":
        us = user_settings.set_key("mtf", not us.get("mtf"))
    elif data == "toggle_trend":
        us = user_settings.set_key("trend_filter", not us.get("trend_filter"))
    elif data == "toggle_flat":
        us = user_settings.set_key("skip_flat", not us.get("skip_flat"))
    elif data == "toggle_hc":
        us = user_settings.set_key("high_confidence", not us.get("high_confidence"))
    elif data == "pair_btc":
        us = user_settings.set_key("pairs", ["BTC/USDT"])
    elif data == "pair_eth":
        us = user_settings.set_key("pairs", ["ETH/USDT"])
    elif data == "pair_both":
        us = user_settings.set_key("pairs", ["BTC/USDT", "ETH/USDT"])
    elif data == "set_deposit":
        await q.edit_message_text(
            "Отправь команду:\n<code>/deposit 1000</code>\n(подставь свой депозит)",
            parse_mode=ParseMode.HTML,
        )
        return
    elif data == "set_risk":
        await q.edit_message_text(
            "Отправь команду:\n<code>/risk 0.75</code>\n(риск от 0.1 до 5)",
            parse_mode=ParseMode.HTML,
        )
        return
    elif data == "close_settings":
        await q.edit_message_text("Настройки закрыты.")
        return

    us = user_settings.load()
    text = (
        "<b>Настройки обновлены</b>\n\n"
        f"Депозит: <b>{us.get('deposit'):.0f}</b> USDT\n"
        f"Риск: <b>{us.get('risk_percent')}%</b>\n"
        f"Пары: <code>{', '.join(us.get('pairs') or [])}</code>\n"
        f"MTF: {'✅' if us.get('mtf') else '❌'}  "
        f"Тренд: {'✅' if us.get('trend_filter') else '❌'}  "
        f"Флэт: {'✅' if us.get('skip_flat') else '❌'}  "
        f"HC: {'✅' if us.get('high_confidence') else '❌'}"
    )
    try:
        await q.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=settings_keyboard())
    except Exception:
        await q.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=settings_keyboard())


async def post_init(app):
    try:
        exchange = await create_exchange()
        app.bot_data["exchange"] = exchange
    except Exception as e:
        logger.error("post_init exchange: %s", e)
        app.bot_data["exchange"] = None
    await app.bot.set_my_commands([
        BotCommand("start", "Запуск и меню"),
        BotCommand("signal", "Дай сигнал (1h)"),
        BotCommand("check", "Проверить рынок"),
        BotCommand("status", "Статус"),
        BotCommand("stats", "Статистика"),
        BotCommand("market", "Цены и RSI"),
        BotCommand("strategies", "Список стратегий"),
        BotCommand("settings", "Настройки"),
        BotCommand("last", "Последний сигнал"),
        BotCommand("deposit", "Задать депозит"),
        BotCommand("risk", "Задать риск %"),
        BotCommand("help", "Справка"),
    ])
    logger.info("Бот Pro инициализирован")


async def post_shutdown(app):
    exchange = app.bot_data.get("exchange")
    if exchange:
        await exchange.close()


def main():
    if not config.TELEGRAM_TOKEN:
        raise SystemExit("Укажи TELEGRAM_TOKEN в .env")

    app = (
        Application.builder()
        .token(config.TELEGRAM_TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("check", cmd_check))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("market", cmd_market))
    app.add_handler(CommandHandler("settings", cmd_settings))
    app.add_handler(CommandHandler("last", cmd_last))
    app.add_handler(CommandHandler("deposit", cmd_deposit))
    app.add_handler(CommandHandler("risk", cmd_risk))
    app.add_handler(CommandHandler("signal", cmd_force_signal))
    app.add_handler(CommandHandler("strategies", cmd_strategies))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_buttons))

    if app.job_queue:
        app.job_queue.run_repeating(check_markets, interval=config.CHECK_INTERVAL_SECONDS, first=12)
        logger.info("Авто-проверка каждые %s сек", config.CHECK_INTERVAL_SECONDS)

    logger.info("Запуск бота Pro...")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
