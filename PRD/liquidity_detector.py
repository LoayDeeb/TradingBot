import logging
from dataclasses import dataclass
from typing import List, Optional, Tuple

import pandas as pd

from config import LIQUIDITY

logger = logging.getLogger(__name__)


@dataclass
class EqualLevel:
    """Represents an equal high or equal low liquidity level for TP targeting."""
    price: float
    direction: int       # 1 = equal highs (buy-side liquidity), -1 = equal lows (sell-side liquidity)
    touch_count: int     # Number of times this level was touched
    is_external: bool    # True if this is external (range extreme), False if internal


def get_equal_levels_for_tp(
    ohlc: pd.DataFrame,
    swing_hl: pd.DataFrame,
    direction: int,
    current_price: float,
    lookback: int = None,
) -> List[EqualLevel]:
    """
    Get equal highs/lows as TP targets for a trade.

    SMC CONCEPT: Equal highs/lows represent clustered stop losses - these are
    high-probability targets because smart money will drive price to sweep them.

    For LONG trades (direction=1): Target equal highs above entry (buy-side liquidity)
    For SHORT trades (direction=-1): Target equal lows below entry (sell-side liquidity)

    Args:
        ohlc: OHLC DataFrame
        swing_hl: Swing highs/lows DataFrame
        direction: Trade direction (1=LONG, -1=SHORT)
        current_price: Current/entry price
        lookback: How many bars to look back (default from config)

    Returns:
        List of EqualLevel sorted by distance from current price (nearest first)
    """
    if not LIQUIDITY.use_equal_levels_for_tp:
        return []

    if lookback is None:
        lookback = LIQUIDITY.equal_level_lookback

    levels = _extract_swing_levels(swing_hl, ohlc, lookback)
    if not levels:
        return []

    # For LONG: look for equal highs (direction=1) above current price
    # For SHORT: look for equal lows (direction=-1) below current price
    target_direction = direction  # Same direction as trade

    equal_levels = _detect_equal_levels(levels)
    if not equal_levels:
        return []

    # Classify external levels
    external_high, external_low = _classify_external_levels(levels)

    results: List[EqualLevel] = []

    for price, level_dir, count in equal_levels:
        if level_dir != target_direction:
            continue

        # Filter: must meet minimum touch count
        if count < LIQUIDITY.min_equal_level_count:
            continue

        # Filter: must be in valid direction from entry
        if direction == 1 and price <= current_price:
            continue  # For LONG, TP must be above entry
        if direction == -1 and price >= current_price:
            continue  # For SHORT, TP must be below entry

        # Determine if external
        is_external = False
        if level_dir == 1 and external_high is not None:
            is_external = _within_tolerance(price, external_high, LIQUIDITY.equal_level_tolerance)
        elif level_dir == -1 and external_low is not None:
            is_external = _within_tolerance(price, external_low, LIQUIDITY.equal_level_tolerance)

        results.append(EqualLevel(
            price=price,
            direction=level_dir,
            touch_count=count,
            is_external=is_external,
        ))

    # Sort by distance from current price (nearest first)
    results.sort(key=lambda el: abs(el.price - current_price))

    logger.debug(f"Found {len(results)} equal level TP targets for direction={direction}")
    return results


def _get_price_columns(ohlc: pd.DataFrame) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    high_col = "high" if "high" in ohlc.columns else ("High" if "High" in ohlc.columns else None)
    low_col = "low" if "low" in ohlc.columns else ("Low" if "Low" in ohlc.columns else None)
    close_col = "close" if "close" in ohlc.columns else ("Close" if "Close" in ohlc.columns else None)
    return high_col, low_col, close_col


def _within_tolerance(price: float, reference: float, tolerance: float) -> bool:
    if reference == 0:
        return False
    return abs(price - reference) / abs(reference) <= tolerance


def _extract_swing_levels(
    swing_hl: pd.DataFrame,
    ohlc: pd.DataFrame,
    lookback: int,
) -> List[Tuple[float, int, object]]:
    if swing_hl is None or swing_hl.empty or ohlc is None or ohlc.empty:
        return []
    if "HighLow" not in swing_hl.columns:
        return []

    high_col, low_col, _ = _get_price_columns(ohlc)
    if high_col is None or low_col is None:
        return []

    swings = swing_hl.tail(lookback)
    levels: List[Tuple[float, int, object]] = []
    for idx, row in swings.iterrows():
        direction = row.get("HighLow")
        if pd.isna(direction) or direction == 0:
            continue
        if direction == 1:
            price = ohlc.loc[idx, high_col] if idx in ohlc.index else None
        else:
            price = ohlc.loc[idx, low_col] if idx in ohlc.index else None
        if price is None or pd.isna(price):
            continue
        levels.append((float(price), int(direction), idx))
    return levels


def _detect_equal_levels(levels: List[Tuple[float, int, object]]) -> List[Tuple[float, int, int]]:
    equal_levels: List[Tuple[float, int, int]] = []
    for direction in (1, -1):
        dir_levels = [price for price, level_dir, _ in levels if level_dir == direction]
        for price in dir_levels:
            count = sum(1 for other in dir_levels if _within_tolerance(price, other, LIQUIDITY.equal_level_tolerance))
            if count >= 2:
                equal_levels.append((price, direction, count))
    return equal_levels


def _classify_external_levels(levels: List[Tuple[float, int, object]]) -> Tuple[Optional[float], Optional[float]]:
    highs = [price for price, direction, _ in levels if direction == 1]
    lows = [price for price, direction, _ in levels if direction == -1]
    return (max(highs) if highs else None, min(lows) if lows else None)


def _has_rejection(
    row_idx: object,
    level: float,
    direction: int,
    ohlc: pd.DataFrame,
) -> bool:
    high_col, low_col, close_col = _get_price_columns(ohlc)
    if high_col is None or low_col is None or close_col is None:
        return False
    if row_idx not in ohlc.index:
        return False
    bar = ohlc.loc[row_idx]
    high = bar.get(high_col)
    low = bar.get(low_col)
    close = bar.get(close_col)
    if pd.isna(high) or pd.isna(low) or pd.isna(close):
        return False
    candle_range = high - low
    if candle_range <= 0:
        return False
    close_pos = (close - low) / candle_range

    if direction == 1:
        return close < level and close_pos <= (1 - LIQUIDITY.strong_rejection_threshold)
    return close > level and close_pos >= LIQUIDITY.strong_rejection_threshold


def enhance_liquidity(
    ohlc: pd.DataFrame,
    swing_hl: pd.DataFrame,
    liquidity: pd.DataFrame,
) -> pd.DataFrame:
    if liquidity is None or liquidity.empty:
        return pd.DataFrame()

    enhanced = liquidity.copy()
    if "EqualLevel" not in enhanced.columns:
        enhanced["EqualLevel"] = False
    if "EqualCount" not in enhanced.columns:
        enhanced["EqualCount"] = 0
    if "LiquidityType" not in enhanced.columns:
        enhanced["LiquidityType"] = "internal"
    if "Rejection" not in enhanced.columns:
        enhanced["Rejection"] = False

    if swing_hl is None or swing_hl.empty or ohlc is None or ohlc.empty:
        return enhanced

    levels = _extract_swing_levels(swing_hl, ohlc, LIQUIDITY.equal_level_lookback)
    if not levels:
        return enhanced

    direction_col = "Liquidity" if "Liquidity" in enhanced.columns else ("Direction" if "Direction" in enhanced.columns else None)
    level_col = "Level" if "Level" in enhanced.columns else None

    if LIQUIDITY.detect_equal_levels and direction_col and level_col:
        equal_levels = _detect_equal_levels(levels)
        if equal_levels:
            for idx, row in enhanced.iterrows():
                level = row.get(level_col)
                direction = row.get(direction_col)
                if pd.isna(level) or pd.isna(direction):
                    continue
                for equal_level, equal_dir, count in equal_levels:
                    if int(direction) != int(equal_dir):
                        continue
                    if _within_tolerance(float(level), float(equal_level), LIQUIDITY.equal_level_tolerance):
                        enhanced.at[idx, "EqualLevel"] = True
                        enhanced.at[idx, "EqualCount"] = max(int(enhanced.at[idx, "EqualCount"]), count)
                        break

    if LIQUIDITY.classify_irl_erl and direction_col and level_col:
        external_high, external_low = _classify_external_levels(levels)
        for idx, row in enhanced.iterrows():
            level = row.get(level_col)
            direction = row.get(direction_col)
            if pd.isna(level) or pd.isna(direction):
                continue
            if int(direction) == 1 and external_high is not None:
                if _within_tolerance(float(level), float(external_high), LIQUIDITY.equal_level_tolerance):
                    enhanced.at[idx, "LiquidityType"] = "external"
            elif int(direction) == -1 and external_low is not None:
                if _within_tolerance(float(level), float(external_low), LIQUIDITY.equal_level_tolerance):
                    enhanced.at[idx, "LiquidityType"] = "external"

    if LIQUIDITY.require_rejection and direction_col and level_col and "Swept" in enhanced.columns:
        swept_rows = enhanced[(enhanced["Swept"] == 1) & enhanced[level_col].notna()]
        for idx, row in swept_rows.iterrows():
            direction = row.get(direction_col)
            level = row.get(level_col)
            if pd.isna(direction) or pd.isna(level):
                continue
            if _has_rejection(idx, float(level), int(direction), ohlc):
                enhanced.at[idx, "Rejection"] = True

    return enhanced
