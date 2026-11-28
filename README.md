# Crypto Signal Bot Pro

Telegram-бот сигналов BTC/USDT и ETH/USDT.

## Возможности

- Сигналы LONG/SHORT с направлением рынка **ВВЕРХ / ВНИЗ**
- Фото-график к каждому сигналу (свечи, EMA, RSI, вход, SL, TP, стрелка направления)
- Точка входа + точки выхода (TP1/TP2) + Stop-Loss
- High Confidence: ≥2 стратегии, тренд EMA200, ADX, объём
- Размер позиции под риск % от депозита
- Кнопки, настройки, статистика, пауза
- Готов к Railway и локальному запуску

## 1. Запуск на компьютере

```bash
cd crypto_signal_bot
python -m venv venv

# Windows:
venv\Scripts\activate
# Mac/Linux:
source venv/bin/activate

pip install -r requirements.txt
copy .env.example .env   # Windows
# cp .env.example .env   # Mac/Linux

# Заполни TELEGRAM_TOKEN и TELEGRAM_CHAT_ID в .env
python bot.py
```

В Telegram: `/start`

## 2. Деплой на Railway (24/7)

1. Зарегистрируйся на [railway.app](https://railway.app)
2. **New Project** → **Deploy from GitHub** (этот репозиторий)
3. Railway подхватит `Dockerfile`
4. В **Variables** добавь:
   - `TELEGRAM_TOKEN` = токен бота от @BotFather
   - `TELEGRAM_CHAT_ID` = твой chat_id
5. Deploy → смотри логи: должно быть `Bot starting...` / `Application started`
6. Напиши боту `/start`

### Важно для Railway

- Тип сервиса: **worker** (не web) — бот на polling, HTTP-порт не нужен
- Переменные только через Variables, файл `.env` на сервер не заливать

## Команды бота

| Команда / кнопка | Описание |
|------------------|----------|
| /start | Меню и кнопки |
| /check | Проверить рынок сейчас |
| /status | Статус и фильтры |
| /stats | Статистика |
| /market | Цены и RSI |
| /settings | Настройки |
| /deposit 1000 | Депозит USDT |
| /risk 0.75 | Риск на сделку % |
| /last | Последний сигнал |

## Файлы

- `bot.py` — основной код
- `charting.py` — графики и формат сигналов
- `strategies.py` — стратегии и фильтры
- `config.py` — параметры
- `user_settings.py` — личные настройки
- `Dockerfile` / `railway.toml` / `Procfile` — для Railway

Не финансовая рекомендация. Убытки возможны. Всегда ставь Stop-Loss.
