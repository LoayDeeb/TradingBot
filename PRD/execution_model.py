import logging
import math
from typing import Optional

import pandas as pd

from config import EXECUTION
from instrument_registry import get_instrument_meta
from risk_management import _calculate_atr

logger = logging.getLogger(__name__)


def _resolve_pip_size(symbol: Optional[str], price: float) -> float:
    meta = get_instrument_meta(symbol)
    if meta is not None:
        return meta.pip_size
    if price >= 1000:
        return 1.0
    if price >= 10:
        return 0.01
    return 0.0001


def _get_spread_price(
    price: float,
    symbol: Optional[str],
    ohlc: Optional[pd.DataFrame],
) -> float:
    pip_size = _resolve_pip_size(symbol, price)
    fixed_spread = EXECUTION.fixed_spread_pips * pip_size

    if EXECUTION.spread_model == "dynamic" and ohlc is not None:
        atr = _calculate_atr(ohlc)
        if atr is not None and atr > 0:
            dynamic_spread = atr * EXECUTION.slippage_atr_mult
            return max(fixed_spread, dynamic_spread)

    return fixed_spread


def _get_slippage_price(
    price: float,
    symbol: Optional[str],
    ohlc: Optional[pd.DataFrame],
) -> float:
    pip_size = _resolve_pip_size(symbol, price)
    fixed_slippage_pips = getattr(EXECUTION, "fixed_slippage_pips", EXECUTION.fixed_spread_pips)

    if EXECUTION.slippage_model == "fixed":
        return fixed_slippage_pips * pip_size

    atr = _calculate_atr(ohlc) if ohlc is not None else None
    if atr is not None and atr > 0:
        return atr * EXECUTION.slippage_atr_mult

    return fixed_slippage_pips * pip_size


def apply_execution_model(
    price: float,
    direction: int,
    ohlc: Optional[pd.DataFrame] = None,
    symbol: Optional[str] = None,
) -> float:
    """
    Apply spread and slippage adjustments for execution-aware RR calculations.

    direction: 1 for buy-side execution, -1 for sell-side execution.
    """
    if direction not in (1, -1):
        raise ValueError(f"Invalid direction for execution model: {direction}")

    try:
        price = float(price)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid price for execution model: {price}")

    if math.isnan(price) or math.isinf(price) or price <= 0:
        raise ValueError(f"Invalid price for execution model: {price}")

    spread = _get_spread_price(price, symbol, ohlc)
    slippage = _get_slippage_price(price, symbol, ohlc)
    adjustment = direction * ((spread / 2.0) + slippage)

    return price + adjustment


def adjust_rr_for_commission(
    entry: float,
    stop_loss: float,
    take_profit: float,
    position_size: Optional[float],
    pip_value: Optional[float],
    pip_size: Optional[float],
) -> float:
    """
    Adjust risk:reward for commission costs using pip value and position size.

    commission_per_lot is treated as a round-turn commission.
    """
    try:
        entry = float(entry)
        stop_loss = float(stop_loss)
        take_profit = float(take_profit)
    except (TypeError, ValueError):
        return 0.0

    risk = abs(entry - stop_loss)
    reward = abs(take_profit - entry)
    if risk <= 0:
        return 0.0

    base_rr = reward / risk
    commission_per_lot = EXECUTION.commission_per_lot

    if commission_per_lot <= 0:
        return base_rr
    if position_size is None or pip_value is None or pip_size is None:
        return base_rr

    try:
        position_size = float(position_size)
        pip_value = float(pip_value)
        pip_size = float(pip_size)
    except (TypeError, ValueError):
        return base_rr

    if position_size <= 0 or pip_value <= 0 or pip_size <= 0:
        return base_rr

    total_pip_value = pip_value * position_size
    if total_pip_value <= 0:
        return base_rr

    commission_currency = commission_per_lot * position_size
    commission_pips = commission_currency / total_pip_value
    commission_price = commission_pips * pip_size

    if commission_price <= 0:
        return base_rr

    net_reward = max(reward - commission_price, 0.0)
    net_risk = risk + commission_price
    return net_reward / net_risk if net_risk > 0 else 0.0
