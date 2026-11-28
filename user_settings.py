"""
Пользовательские настройки (депозит, риск, пауза).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from config import RISK_PERCENT

SETTINGS_FILE = Path("user_settings.json")


class UserSettings:
    def __init__(self) -> None:
        self._data: Dict[str, Any] = {
            "deposit": 1000.0,
            "risk": RISK_PERCENT,
            "paused": False,
            "pairs": {"BTC/USDT": True, "ETH/USDT": True},
        }
        self._load()

    def _load(self) -> None:
        if SETTINGS_FILE.exists():
            try:
                data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                self._data.update(data)
            except Exception:
                pass

    def _save(self) -> None:
        try:
            SETTINGS_FILE.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def get_deposit(self) -> float:
        return float(self._data.get("deposit", 1000.0))

    def set_deposit(self, value: float) -> None:
        self._data["deposit"] = max(0.0, float(value))
        self._save()

    def get_risk(self) -> float:
        return float(self._data.get("risk", RISK_PERCENT))

    def set_risk(self, value: float) -> None:
        self._data["risk"] = max(0.1, min(5.0, float(value)))
        self._save()

    def is_paused(self) -> bool:
        return bool(self._data.get("paused", False))

    def toggle_pause(self) -> None:
        self._data["paused"] = not self.is_paused()
        self._save()

    def is_pair_enabled(self, symbol: str) -> bool:
        pairs = self._data.get("pairs", {})
        return bool(pairs.get(symbol, True))
