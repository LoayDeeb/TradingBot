"""
Premium/Discount Zone Analysis Module.

Smart money buys at discount and sells at premium.
"""

from dataclasses import dataclass
from typing import Optional, Tuple
import math

import pandas as pd

from config import PREMIUM_DISCOUNT
from zones import calculate_equilibrium, calculate_price_position


@dataclass
class DealingRange:
    range_high: float
    range_low: float
    range_size: float
    equilibrium: float
    premium_start: float
    discount_end: float
    eq_upper: float
    eq_lower: float
    source: str
    high_index: Optional[object] = None
    low_index: Optional[object] = None


def _is_valid_number(value: object) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return not (math.isnan(number) or math.isinf(number))


def _get_price_columns(ohlc: pd.DataFrame) -> Tuple[Optional[str], Optional[str]]:
    high_col = "high" if "high" in ohlc.columns else ("High" if "High" in ohlc.columns else None)
    low_col = "low" if "low" in ohlc.columns else ("Low" if "Low" in ohlc.columns else None)
    return high_col, low_col


def find_swing_pair(
    swing_hl: pd.DataFrame,
    ohlc: pd.DataFrame,
) -> Optional[Tuple[float, float, Optional[object], Optional[object]]]:
    """
    Find the most recent swing and nearest prior opposite swing to form a dealing range.
    Returns (range_high, range_low, high_index, low_index) or None.
    """
    if swing_hl is None or swing_hl.empty or ohlc is None or ohlc.empty:
        return None
    if "HighLow" not in swing_hl.columns:
        return None

    high_col, low_col = _get_price_columns(ohlc)
    if high_col is None or low_col is None:
        return None

    swings = swing_hl[swing_hl["HighLow"] != 0].copy()
    if len(swings) < 2:
        return None

    swings = swings.sort_index()
    swing_indices = swings.index.tolist()
    swing_types = swings["HighLow"].tolist()

    last_idx = swing_indices[-1]
    last_type = swing_types[-1]
    opposite_type = -last_type

    opposite_idx = None
    for i in range(len(swing_indices) - 2, -1, -1):
        if swing_types[i] == opposite_type:
            opposite_idx = swing_indices[i]
            break

    if opposite_idx is None:
        return None

    if last_idx not in ohlc.index or opposite_idx not in ohlc.index:
        return None

    if last_type == 1:
        high_idx, low_idx = last_idx, opposite_idx
    else:
        high_idx, low_idx = opposite_idx, last_idx

    range_high = ohlc.loc[high_idx, high_col]
    range_low = ohlc.loc[low_idx, low_col]

    if not _is_valid_number(range_high) or not _is_valid_number(range_low):
        return None

    range_high = float(range_high)
    range_low = float(range_low)
    if range_high <= range_low:
        return None

    return range_high, range_low, high_idx, low_idx


def build_dealing_range(
    range_high: float,
    range_low: float,
    source: str,
    high_index: Optional[object] = None,
    low_index: Optional[object] = None,
) -> Optional[DealingRange]:
    if not _is_valid_number(range_high) or not _is_valid_number(range_low):
        return None

    range_high = float(range_high)
    range_low = float(range_low)
    if range_high <= range_low:
        return None

    equilibrium = calculate_equilibrium(range_high, range_low)
    if equilibrium is None:
        return None

    range_size = range_high - range_low
    premium_start = range_low + range_size * PREMIUM_DISCOUNT.premium_threshold
    discount_end = range_low + range_size * PREMIUM_DISCOUNT.discount_threshold
    eq_upper = range_low + range_size * PREMIUM_DISCOUNT.equilibrium_upper
    eq_lower = range_low + range_size * PREMIUM_DISCOUNT.equilibrium_lower

    return DealingRange(
        range_high=range_high,
        range_low=range_low,
        range_size=range_size,
        equilibrium=equilibrium,
        premium_start=premium_start,
        discount_end=discount_end,
        eq_upper=eq_upper,
        eq_lower=eq_lower,
        source=source,
        high_index=high_index,
        low_index=low_index,
    )


def resolve_dealing_range(
    htf_ohlc: pd.DataFrame,
    htf_swing_hl: pd.DataFrame,
    ltf_ohlc: pd.DataFrame,
    ltf_swing_hl: pd.DataFrame,
    structure_details: Optional[dict] = None,
) -> Optional[DealingRange]:
    """
    Resolve the most reliable dealing range, preferring structure impulse when available.
    """
    if structure_details:
        impulse_high = structure_details.get("impulse_high")
        impulse_low = structure_details.get("impulse_low")
        if _is_valid_number(impulse_high) and _is_valid_number(impulse_low):
            dealing_range = build_dealing_range(
                impulse_high,
                impulse_low,
                source="structure_impulse",
            )
            if dealing_range is not None:
                return dealing_range

    htf_pair = find_swing_pair(htf_swing_hl, htf_ohlc)
    if htf_pair is not None:
        range_high, range_low, high_idx, low_idx = htf_pair
        return build_dealing_range(
            range_high,
            range_low,
            source="htf_swings",
            high_index=high_idx,
            low_index=low_idx,
        )

    ltf_pair = find_swing_pair(ltf_swing_hl, ltf_ohlc)
    if ltf_pair is not None:
        range_high, range_low, high_idx, low_idx = ltf_pair
        return build_dealing_range(
            range_high,
            range_low,
            source="ltf_swings",
            high_index=high_idx,
            low_index=low_idx,
        )

    return None


def classify_price_position(
    price: float,
    dealing_range: DealingRange,
) -> Tuple[str, Optional[float]]:
    """
    Classify price as premium/discount/equilibrium and return (zone, position).
    """
    if dealing_range is None:
        return "equilibrium", None

    position = calculate_price_position(
        price,
        dealing_range.range_high,
        dealing_range.range_low,
    )
    if position is None:
        return "equilibrium", None

    if position >= PREMIUM_DISCOUNT.premium_threshold:
        return "premium", position
    if position <= PREMIUM_DISCOUNT.discount_threshold:
        return "discount", position
    return "equilibrium", position


def validate_price_in_zone(
    price: float,
    zone_type: str,
    dealing_range: DealingRange,
) -> Tuple[bool, Optional[float]]:
    """
    Validate that a price is within the expected premium/discount zone.
    Returns (is_valid, position).
    """
    zone, position = classify_price_position(price, dealing_range)
    if position is None:
        return False, None
    return zone == zone_type, position
