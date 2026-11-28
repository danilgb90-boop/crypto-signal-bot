"""Персональные настройки пользователя (депозит, риск, фильтры)."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict
import config

SETTINGS_FILE = Path("user_settings.json")

DEFAULTS = {
    "deposit": config.DEFAULT_DEPOSIT_USDT,
    "risk_percent": config.RISK_PERCENT,
    "mtf": config.REQUIRE_MTF_CONFIRM,
    "trend_filter": config.REQUIRE_TREND_FILTER,
    "skip_flat": config.SKIP_FLAT_MARKET,
    "high_confidence": config.HIGH_CONFIDENCE_ONLY,
    "min_strategies": config.MIN_STRATEGIES_AGREE,
    "pairs": list(config.SYMBOLS),
    "paused": False,
}


def load() -> Dict[str, Any]:
    if not SETTINGS_FILE.exists():
        return dict(DEFAULTS)
    try:
        data = json.loads(SETTINGS_FILE.read_text())
        out = dict(DEFAULTS)
        out.update(data)
        return out
    except Exception:
        return dict(DEFAULTS)


def save(data: Dict[str, Any]):
    SETTINGS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def get(key: str, default=None):
    return load().get(key, default if default is not None else DEFAULTS.get(key))


def set_key(key: str, value: Any):
    data = load()
    data[key] = value
    save(data)
    return data


def toggle(key: str) -> bool:
    data = load()
    data[key] = not bool(data.get(key, DEFAULTS.get(key)))
    save(data)
    return bool(data[key])
