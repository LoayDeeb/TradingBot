import logging
import math
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, date
from typing import Dict, Optional, Tuple

from config import RISK_LIMITS

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()


@dataclass
class RiskState:
    day: date
    daily_loss_r: float = 0.0
    consecutive_losses: int = 0
    open_trades: Dict[str, int] = field(default_factory=dict)
    cooldown_until: Dict[str, datetime] = field(default_factory=dict)


_STATE = RiskState(day=datetime.now(timezone.utc).date())


def _normalize_symbol(symbol: Optional[str]) -> str:
    return symbol.upper() if symbol else "UNKNOWN"


def _reset_daily_state(state: RiskState, now: datetime) -> None:
    if state.day != now.date():
        state.day = now.date()
        state.daily_loss_r = 0.0
        state.consecutive_losses = 0


def _cleanup_cooldowns(state: RiskState, now: datetime) -> None:
    expired = [sym for sym, until in state.cooldown_until.items() if until <= now]
    for sym in expired:
        state.cooldown_until.pop(sym, None)


class RiskGuard:
    """
    Portfolio-level circuit breakers.

    State is shared process-wide, so multiple instances coordinate limits.
    """

    def __init__(self, now_fn=None):
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))

    def check(self, symbol: Optional[str]) -> Tuple[bool, Dict[str, object]]:
        now = self._now_fn()
        sym = _normalize_symbol(symbol)

        with _LOCK:
            _reset_daily_state(_STATE, now)
            _cleanup_cooldowns(_STATE, now)

            details: Dict[str, object] = {
                "daily_loss_r": _STATE.daily_loss_r,
                "consecutive_losses": _STATE.consecutive_losses,
                "open_trades": _STATE.open_trades.get(sym, 0),
            }

            if RISK_LIMITS.max_daily_loss_r > 0 and _STATE.daily_loss_r >= RISK_LIMITS.max_daily_loss_r:
                details["reason"] = "daily_loss"
                return False, details

            if RISK_LIMITS.max_consecutive_losses > 0 and _STATE.consecutive_losses >= RISK_LIMITS.max_consecutive_losses:
                details["reason"] = "loss_streak"
                return False, details

            if RISK_LIMITS.max_open_trades_per_symbol > 0:
                open_count = _STATE.open_trades.get(sym, 0)
                if open_count >= RISK_LIMITS.max_open_trades_per_symbol:
                    details["reason"] = "open_trades"
                    return False, details

            if RISK_LIMITS.cooldown_minutes > 0:
                until = _STATE.cooldown_until.get(sym)
                if until and until > now:
                    details["reason"] = "cooldown"
                    details["cooldown_until"] = until.isoformat()
                    return False, details

            details["reason"] = "ok"
            return True, details

    def can_take_trade(self, symbol: Optional[str]) -> bool:
        allowed, _ = self.check(symbol)
        return allowed

    def record_trade_open(self, symbol: Optional[str]) -> None:
        now = self._now_fn()
        sym = _normalize_symbol(symbol)

        with _LOCK:
            _reset_daily_state(_STATE, now)
            _STATE.open_trades[sym] = _STATE.open_trades.get(sym, 0) + 1

    def record_trade_close(self, symbol: Optional[str], risk_multiple: Optional[float]) -> None:
        now = self._now_fn()
        sym = _normalize_symbol(symbol)

        with _LOCK:
            _reset_daily_state(_STATE, now)
            _cleanup_cooldowns(_STATE, now)

            if sym in _STATE.open_trades:
                _STATE.open_trades[sym] = max(0, _STATE.open_trades[sym] - 1)

            try:
                risk_multiple = float(risk_multiple)
            except (TypeError, ValueError):
                return

            if math.isnan(risk_multiple) or math.isinf(risk_multiple):
                return

            if risk_multiple < 0:
                _STATE.daily_loss_r += abs(risk_multiple)
                _STATE.consecutive_losses += 1
                if RISK_LIMITS.cooldown_minutes > 0:
                    _STATE.cooldown_until[sym] = now + timedelta(minutes=RISK_LIMITS.cooldown_minutes)
            elif risk_multiple > 0:
                _STATE.consecutive_losses = 0

    def reset(self) -> None:
        now = self._now_fn()
        with _LOCK:
            _STATE.day = now.date()
            _STATE.daily_loss_r = 0.0
            _STATE.consecutive_losses = 0
            _STATE.open_trades.clear()
            _STATE.cooldown_until.clear()
