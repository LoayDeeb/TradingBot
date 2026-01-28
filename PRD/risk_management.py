import pandas as pd
import math
import logging
from datetime import timedelta
from typing import Optional, Dict, List, Tuple

from config import (
    TPMode, DEFAULT_TP_MODE,
    STRUCTURE_TP_SOURCES, LIQUIDITY_TP_SOURCES, TP_MIN_SWING_ATR_MULTIPLIER,
    LIQUIDITY
)
from instrument_registry import get_instrument_meta, round_lot

logger = logging.getLogger(__name__)


def _calculate_session_levels(ohlc: pd.DataFrame) -> Dict[str, Optional[float]]:
    """
    Calculate session-based levels for TP targets.

    These are time-based liquidity levels with institutional significance:
    - PDH/PDL: Previous Day High/Low - daily liquidity targets
    - PWH/PWL: Previous Week High/Low - weekly liquidity targets

    Args:
        ohlc: OHLC DataFrame with datetime index OR integer index with 'time' column

    Returns:
        Dict with 'pdh', 'pdl', 'pwh', 'pwl' levels (None if unavailable)
    """
    result = {'pdh': None, 'pdl': None, 'pwh': None, 'pwl': None}

    if ohlc is None or ohlc.empty:
        return result

    try:
        # Handle both DatetimeIndex and integer index with 'time' column
        # MT5 data comes with integer index and 'time' column
        working_ohlc = ohlc
        if not isinstance(ohlc.index, pd.DatetimeIndex):
            if 'time' in ohlc.columns:
                # Convert to DatetimeIndex for date-based filtering
                working_ohlc = ohlc.set_index('time')
            else:
                return result

        # Get today's date (use last bar's date as reference)
        current_date = working_ohlc.index[-1].date()

        # Resilient column access - handle both 'high'/'low' and 'High'/'Low'
        # Check original ohlc for columns (working_ohlc may have dropped 'time')
        high_col = 'high' if 'high' in working_ohlc.columns else ('High' if 'High' in working_ohlc.columns else None)
        low_col = 'low' if 'low' in working_ohlc.columns else ('Low' if 'Low' in working_ohlc.columns else None)

        if high_col is None or low_col is None:
            return result

        # Find previous trading day's data
        unique_dates = working_ohlc.index.date
        prev_dates = [d for d in set(unique_dates) if d < current_date]
        if prev_dates:
            prev_day = max(prev_dates)
            prev_day_data = working_ohlc[working_ohlc.index.date == prev_day]
            if not prev_day_data.empty:
                result['pdh'] = float(prev_day_data[high_col].max())
                result['pdl'] = float(prev_day_data[low_col].min())

        # Find previous week's data (Mon-Fri before current week)
        # Use datetime.timedelta (not pd.Timedelta) for arithmetic with datetime.date
        current_week_start = current_date - timedelta(days=current_date.weekday())
        prev_week_end = current_week_start - timedelta(days=1)
        prev_week_start = prev_week_end - timedelta(days=6)

        prev_week_data = working_ohlc[
            (working_ohlc.index.date >= prev_week_start) &
            (working_ohlc.index.date <= prev_week_end)
        ]
        if not prev_week_data.empty:
            result['pwh'] = float(prev_week_data[high_col].max())
            result['pwl'] = float(prev_week_data[low_col].min())

    except (KeyError, TypeError, AttributeError):
        pass

    return result


def _calculate_atr(ohlc: pd.DataFrame, period: int = 14) -> Optional[float]:
    """
    Calculate Average True Range for structure-aware stop loss and TP.

    Args:
        ohlc: OHLC DataFrame with high, low, close columns (case-insensitive)
        period: ATR period (default 14)

    Returns:
        ATR value or None if insufficient data
    """
    if ohlc is None or len(ohlc) < period + 1:
        return None

    try:
        # Resilient column access - handle both 'high' and 'High' etc.
        high = ohlc.get('high', ohlc.get('High'))
        low = ohlc.get('low', ohlc.get('Low'))
        close = ohlc.get('close', ohlc.get('Close'))

        if high is None or low is None or close is None:
            return None

        # True Range: max of (high-low, abs(high-prev_close), abs(low-prev_close))
        prev_close = close.shift(1)
        tr1 = high - low
        tr2 = (high - prev_close).abs()
        tr3 = (low - prev_close).abs()

        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        atr = tr.tail(period).mean()

        if pd.isna(atr) or atr <= 0:
            return None
        return float(atr)
    except (KeyError, TypeError):
        return None


def _detect_volatility_regime(ohlc: pd.DataFrame, atr: float) -> str:
    """
    Detect current volatility regime relative to historical volatility.

    This helps adjust SL buffers dynamically:
    - High volatility (news/events): Use larger buffer to avoid stop hunts
    - Normal volatility: Use standard ATR-based buffer
    - Low volatility (consolidation): Use smaller buffer for tighter risk

    Args:
        ohlc: OHLC DataFrame
        atr: Current ATR value

    Returns:
        'high', 'normal', or 'low' volatility regime
    """
    if ohlc is None or len(ohlc) < 50 or atr is None:
        return 'normal'

    try:
        # Calculate ATR using full dataset with different periods
        # Note: _calculate_atr requires len >= period + 1, so pass full ohlc
        recent_atr = _calculate_atr(ohlc, period=14)
        historical_atr = _calculate_atr(ohlc, period=50)

        if recent_atr is None or historical_atr is None or historical_atr <= 0:
            return 'normal'

        # Compare recent vs historical volatility
        volatility_ratio = recent_atr / historical_atr

        if volatility_ratio > 1.5:
            return 'high'  # Recent volatility is 50%+ above historical
        elif volatility_ratio < 0.7:
            return 'low'   # Recent volatility is 30%+ below historical
        else:
            return 'normal'
    except Exception:
        return 'normal'


# Dynamic ATR multipliers for SL buffer based on volatility regime
ATR_MULTIPLIERS = {
    'high': 0.75,    # Larger buffer in high volatility (0.75x ATR)
    'normal': 0.5,   # Standard buffer (0.5x ATR)
    'low': 0.35      # Tighter buffer in low volatility (0.35x ATR)
}


def calculate_sl(
    entry_zone: dict,
    direction: int,
    ohlc: Optional[pd.DataFrame] = None,
    volatility_adaptive: bool = True
) -> float:
    """
    Calculate stop loss with dynamic buffer based on ATR and volatility regime.

    SMC Stop Loss Placement:
    - SL should be beyond the invalidation level (distal edge of zone)
    - If 'invalidation' key is provided, use it as the anchor (allows refined
      entry zones while keeping proper SL placement at the true invalidation)
    - Buffer adapts to current volatility regime to avoid stop hunts
    - Uses ATR for structure-aware placement when available

    Invalidation Concept:
    - For Order Blocks: invalidation = distal edge (wick extreme)
    - For FVGs: invalidation = original FVG boundary (before partial fill)
    - If not provided, falls back to zone top/bottom

    Dynamic Buffer Calculation:
    1. Calculate current ATR
    2. Detect volatility regime (high/normal/low)
    3. Apply regime-specific multiplier:
       - High volatility: 0.75x ATR (wider buffer)
       - Normal volatility: 0.5x ATR (standard buffer)
       - Low volatility: 0.35x ATR (tighter buffer)
    4. Fallback to zone-based or price-based buffer if no OHLC

    Args:
        entry_zone: Dict with 'top', 'bottom' keys, and optional 'invalidation' key.
            When 'invalidation' is provided, it's used as the SL anchor instead of
            zone boundaries, allowing tighter entry zones with proper SL placement.
        direction: 1 for long, -1 for short
        ohlc: Optional OHLC data for ATR calculation
        volatility_adaptive: If True, adjust buffer based on volatility regime

    Returns:
        Stop loss price level

    Raises:
        ValueError: If direction is not 1 or -1, or if entry_zone values are invalid
    """
    if direction not in (1, -1):
        raise ValueError(f"Invalid direction for SL calculation: {direction}")

    # Validate entry_zone values
    top = entry_zone.get('top')
    bottom = entry_zone.get('bottom')

    if top is None or bottom is None:
        raise ValueError("Entry zone must have 'top' and 'bottom' keys")

    if pd.isna(top) or pd.isna(bottom):
        raise ValueError(f"Entry zone contains NaN values: top={top}, bottom={bottom}")

    try:
        top = float(top)
        bottom = float(bottom)
    except (TypeError, ValueError):
        raise ValueError(f"Entry zone prices must be numeric: top={top}, bottom={bottom}")

    if math.isinf(top) or math.isinf(bottom):
        raise ValueError(f"Entry zone contains infinite values: top={top}, bottom={bottom}")

    if top <= 0 or bottom <= 0:
        raise ValueError(f"Entry zone prices must be positive: top={top}, bottom={bottom}")

    zone_size = abs(top - bottom)

    # Determine SL anchor: use explicit invalidation if provided, else zone boundary
    # This allows refined entry zones (proximal) while keeping SL at true invalidation (distal)
    invalidation = entry_zone.get('invalidation')
    if invalidation is not None and not pd.isna(invalidation):
        try:
            invalidation = float(invalidation)
            if math.isnan(invalidation) or math.isinf(invalidation) or invalidation <= 0:
                # Invalid invalidation value, fall back to zone boundary
                anchor = bottom if direction == 1 else top
                logger.debug(f"Invalid invalidation value {invalidation}, using zone boundary")
            else:
                anchor = invalidation
                logger.debug(f"Using explicit invalidation anchor: {anchor:.5f}")
        except (TypeError, ValueError):
            anchor = bottom if direction == 1 else top
            logger.debug(f"Could not parse invalidation, using zone boundary")
    else:
        # No invalidation provided, use zone boundary (original behavior)
        anchor = bottom if direction == 1 else top

    # Calculate buffer using ATR with volatility adaptation
    buffer = None
    if ohlc is not None and not ohlc.empty:
        atr = _calculate_atr(ohlc, period=14)
        if atr is not None and atr > 0:
            if volatility_adaptive:
                # Detect volatility regime and apply appropriate multiplier
                regime = _detect_volatility_regime(ohlc, atr)
                multiplier = ATR_MULTIPLIERS.get(regime, 0.5)
            else:
                multiplier = 0.5  # Default multiplier

            buffer = atr * multiplier

            # Buffer constraints based on ATR, not zone size
            # This prevents oversized buffers when zones are large
            min_atr_buffer = atr * 0.2
            max_atr_buffer = atr * 1.0
            buffer = max(buffer, min_atr_buffer)
            buffer = min(buffer, max_atr_buffer)

    # Fallback buffer calculations
    if buffer is None or buffer <= 0:
        # Use 0.3% of anchor price as buffer (reasonable protection)
        buffer = anchor * 0.003

    # Ensure minimum buffer (0.1% of price) - protects against micro-movements
    min_buffer = anchor * 0.001
    buffer = max(buffer, min_buffer)

    if direction == 1:
        # For longs, SL below the invalidation anchor with buffer
        return anchor - buffer
    else:
        # For shorts, SL above the invalidation anchor with buffer
        return anchor + buffer


def calculate_tp(
    entry: float,
    swing_levels: pd.DataFrame,
    liquidity_levels: pd.DataFrame,
    direction: int,
    ohlc: Optional[pd.DataFrame] = None,
    opposing_zones: Optional[Dict[str, List]] = None,
    tp_mode: TPMode = DEFAULT_TP_MODE,
    equal_levels: Optional[List] = None,
) -> Tuple[float, float, float, str, str, str]:
    """
    Calculate take profit levels using SMC targets with 3-tier partial TP support.

    3-Tier Partial TP Strategy:
        TP1 (conservative): Internal liquidity / nearest structural target (33%)
            - High probability of being hit
            - Take 33% profit here
            - Move SL to breakeven after TP1 hit
        TP2 (moderate): Structure point / swing level (33%)
            - Medium probability target
            - Take 33% profit here
            - Trail SL using structure after TP2 hit
        TP3 (runner): External liquidity / deep target (34%)
            - Lower probability but largest reward
            - Let remaining 34% run to this target

    The tp_mode controls TP1 priority (SMC favors structure, ICT favors liquidity).

    SMC Enhancement - Equal Levels as TP Targets:
        Equal highs/lows represent clustered stop losses that smart money will
        target. When equal_levels are provided, they are given priority as TP
        targets because price seeks these liquidity pools.

    Args:
        entry: Entry price
        swing_levels: DataFrame with swing high/low indicators
        liquidity_levels: DataFrame with liquidity level data
        direction: 1 for long, -1 for short
        ohlc: Optional OHLC DataFrame for ATR and session levels
        opposing_zones: Dict with 'order_blocks' and 'fvgs' lists of opposing zones
        tp_mode: TPMode.SMC (default) or TPMode.ICT for TP calculation methodology
        equal_levels: Optional list of EqualLevel objects from liquidity_detector

    Returns:
        Tuple of (tp1, tp2, tp3, tp1_source, tp2_source, tp3_source) price levels and sources

    Raises:
        ValueError: If direction is not 1 or -1, or if entry is invalid
    """
    if direction not in (1, -1):
        raise ValueError(f"Invalid direction for TP calculation: {direction}")

    try:
        entry = float(entry)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid entry price for TP calculation: {entry}")

    if math.isnan(entry) or math.isinf(entry) or entry <= 0:
        raise ValueError(f"Invalid entry price for TP calculation: {entry}")

    if swing_levels is None:
        swing_levels = pd.DataFrame()
    if liquidity_levels is None:
        liquidity_levels = pd.DataFrame()

    # Calculate ATR for fallback and swing distance
    atr = _calculate_atr(ohlc) if ohlc is not None else None

    # Build candidate targets list: (price, priority, source)
    tp_candidates = []

    # Priority values based on mode (still used for secondary sorting)
    if tp_mode == TPMode.SMC:
        PRIORITY_SWING = 1
        PRIORITY_OPPOSING_OB = 2
        PRIORITY_OPPOSING_FVG = 2.5
        PRIORITY_SESSION = 3
        PRIORITY_LIQUIDITY = 4
    else:  # ICT mode
        PRIORITY_LIQUIDITY = 1
        PRIORITY_SESSION = 1.5
        PRIORITY_OPPOSING_OB = 2
        PRIORITY_OPPOSING_FVG = 2.5
        PRIORITY_SWING = 3

    # --- Collect all TP candidates ---

    # Equal highs/lows as TP targets (SMC Enhancement - highest priority)
    # These represent clustered stop losses that smart money will sweep
    PRIORITY_EQUAL_LEVEL = 0.5  # Higher priority than other sources
    if equal_levels and LIQUIDITY.use_equal_levels_for_tp:
        for el in equal_levels:
            # Equal level must be valid TP target in trade direction
            if _is_valid_tp(el.price, entry, direction):
                source = "equal_high" if el.direction == 1 else "equal_low"
                if el.is_external:
                    source = f"{source}_external"
                # Higher touch count = more liquidity = better target
                priority = PRIORITY_EQUAL_LEVEL - (el.touch_count * 0.01)
                tp_candidates.append((float(el.price), priority, source))
                logger.debug(f"Added equal level TP target: {el.price:.5f} ({source}, touches={el.touch_count})")

    # Unswept liquidity pools (external liquidity - stop clusters)
    if not liquidity_levels.empty and 'Level' in liquidity_levels.columns:
        valid_liq = liquidity_levels[pd.notna(liquidity_levels['Level'])]
        if 'Swept' in valid_liq.columns:
            valid_liq = valid_liq[valid_liq['Swept'] == 0]

        liquidity_type_col = "LiquidityType" if "LiquidityType" in valid_liq.columns else None
        for _, row in valid_liq.iterrows():
            level = row['Level']
            if _is_valid_tp(level, entry, direction):
                source = "liquidity"
                if liquidity_type_col:
                    liq_type = row.get(liquidity_type_col)
                    if pd.notna(liq_type):
                        liq_type = str(liq_type).lower()
                        if liq_type == "external":
                            source = "liquidity_external"
                        elif liq_type == "internal":
                            source = "liquidity_internal"
                tp_candidates.append((float(level), PRIORITY_LIQUIDITY, source))

    # Session-based levels (PDH/PDL, PWH/PWL)
    if ohlc is not None and not ohlc.empty:
        session_levels = _calculate_session_levels(ohlc)
        if direction == 1:
            pdh = session_levels.get('pdh')
            if pdh is not None and _is_valid_tp(pdh, entry, direction):
                tp_candidates.append((pdh, PRIORITY_SESSION, "pdh"))
            pwh = session_levels.get('pwh')
            if pwh is not None and _is_valid_tp(pwh, entry, direction):
                tp_candidates.append((pwh, PRIORITY_SESSION, "pwh"))
        else:
            pdl = session_levels.get('pdl')
            if pdl is not None and _is_valid_tp(pdl, entry, direction):
                tp_candidates.append((pdl, PRIORITY_SESSION, "pdl"))
            pwl = session_levels.get('pwl')
            if pwl is not None and _is_valid_tp(pwl, entry, direction):
                tp_candidates.append((pwl, PRIORITY_SESSION, "pwl"))

    # Opposing Order Blocks
    # For TP targets, we want the ENTRY-FACING edge of opposing zones:
    # - BUY (going up): target the BOTTOM of opposing bearish OBs (price hits bottom first)
    # - SELL (going down): target the TOP of opposing bullish OBs (price hits top first)
    # Note: opposing zones are on the OPPOSITE side of entry, so for SELL the opposing
    # OBs are BELOW entry (bullish zones) and we target their TOP edge.
    if opposing_zones and 'order_blocks' in opposing_zones:
        for i, ob in enumerate(opposing_zones['order_blocks'][:3]):
            if direction == 1:
                # Going up - target bottom of opposing zone (bearish OB above entry)
                target = ob.get('bottom', ob.get('price'))
            else:
                # Going down - target top of opposing zone (bullish OB below entry)
                target = ob.get('top', ob.get('price'))

            if target and _is_valid_tp(target, entry, direction):
                tp_candidates.append((target, PRIORITY_OPPOSING_OB, "opposing_ob"))

    # Opposing FVGs - same logic as OBs
    if opposing_zones and 'fvgs' in opposing_zones:
        for i, fvg in enumerate(opposing_zones['fvgs'][:3]):
            if direction == 1:
                target = fvg.get('bottom', fvg.get('price'))
            else:
                target = fvg.get('top', fvg.get('price'))

            if target and _is_valid_tp(target, entry, direction):
                tp_candidates.append((target, PRIORITY_OPPOSING_FVG, "opposing_fvg"))

    # Swing levels - use reduced ATR multiplier to allow nearer swings as TP1 targets
    min_swing_distance = atr * TP_MIN_SWING_ATR_MULTIPLIER if atr else entry * 0.002

    if not swing_levels.empty and 'HighLow' in swing_levels.columns and ohlc is not None:
        if direction == 1:
            swing_mask = swing_levels['HighLow'] == 1
            swing_indices = swing_levels[swing_mask].index
            if len(swing_indices) > 0:
                valid_indices = [idx for idx in swing_indices if idx in ohlc.index]
                if valid_indices:
                    prices = ohlc.loc[valid_indices, 'high'].dropna()
                    for price in prices:
                        if _is_valid_tp(price, entry, direction) and (price - entry) >= min_swing_distance:
                            tp_candidates.append((float(price), PRIORITY_SWING, "swing_high"))
        else:
            swing_mask = swing_levels['HighLow'] == -1
            swing_indices = swing_levels[swing_mask].index
            if len(swing_indices) > 0:
                valid_indices = [idx for idx in swing_indices if idx in ohlc.index]
                if valid_indices:
                    prices = ohlc.loc[valid_indices, 'low'].dropna()
                    for price in prices:
                        if _is_valid_tp(price, entry, direction) and (entry - price) >= min_swing_distance:
                            tp_candidates.append((float(price), PRIORITY_SWING, "swing_low"))

    # Log all candidates
    logger.debug(f"TP candidates ({tp_mode.value} mode): {[(f'{c[2]}={c[0]:.2f}', f'p{c[1]}') for c in tp_candidates]}")

    # --- Partial TP Selection Algorithm ---
    # Separate candidates into structure-based (TP1) and liquidity-based (TP2)

    def _distance_from_entry(price: float) -> float:
        """Calculate directional distance from entry."""
        return (price - entry) if direction == 1 else (entry - price)

    def _is_beyond(price: float, reference: float) -> bool:
        """Check if price is beyond reference in trade direction."""
        if direction == 1:
            return price > reference
        else:
            return price < reference

    # Classify candidates by source type
    # Filter by positive distance (valid direction) AND correct source type
    structure_candidates = [
        c for c in tp_candidates
        if c[2] in STRUCTURE_TP_SOURCES and _distance_from_entry(c[0]) > 0
    ]
    liquidity_candidates = [
        c for c in tp_candidates
        if c[2] in LIQUIDITY_TP_SOURCES and _distance_from_entry(c[0]) > 0
    ]

    # Sort by distance from entry (nearest first)
    structure_candidates.sort(key=lambda c: _distance_from_entry(c[0]))
    liquidity_candidates.sort(key=lambda c: _distance_from_entry(c[0]))
    external_liquidity_candidates = [
        c for c in liquidity_candidates
        if c[2] == "liquidity_external"
    ]

    # Calculate fallback TPs (3-tier system)
    if atr is not None and atr > 0:
        fallback_tp1 = entry + (atr * 1.5) if direction == 1 else entry - (atr * 1.5)
        fallback_tp2 = entry + (atr * 2.5) if direction == 1 else entry - (atr * 2.5)
        fallback_tp3 = entry + (atr * 4.0) if direction == 1 else entry - (atr * 4.0)
    else:
        swing_range = None
        if ohlc is not None and not ohlc.empty:
            recent_ohlc = ohlc.tail(50)
            swing_range = recent_ohlc['high'].max() - recent_ohlc['low'].min()

        if swing_range is not None and swing_range > 0:
            fallback_tp1 = entry + (swing_range * 0.20) if direction == 1 else entry - (swing_range * 0.20)
            fallback_tp2 = entry + (swing_range * 0.35) if direction == 1 else entry - (swing_range * 0.35)
            fallback_tp3 = entry + (swing_range * 0.55) if direction == 1 else entry - (swing_range * 0.55)
        else:
            fallback_tp1 = entry * 1.006 if direction == 1 else entry * 0.994
            fallback_tp2 = entry * 1.012 if direction == 1 else entry * 0.988
            fallback_tp3 = entry * 1.020 if direction == 1 else entry * 0.980

    # --- Select TP1: Nearest target based on TP mode ---
    tp1 = fallback_tp1
    tp1_source = "atr_fallback"

    if tp_mode == TPMode.ICT:
        primary_tp1 = liquidity_candidates
        secondary_tp1 = structure_candidates
    else:
        primary_tp1 = structure_candidates
        secondary_tp1 = liquidity_candidates

    if primary_tp1:
        tp1 = primary_tp1[0][0]
        tp1_source = primary_tp1[0][2]
    elif secondary_tp1:
        tp1 = secondary_tp1[0][0]
        tp1_source = secondary_tp1[0][2]

    # --- Select TP2: Structure point / swing level beyond TP1 ---
    tp2 = fallback_tp2
    tp2_source = "atr_fallback"

    # First, try structure targets beyond TP1 (swing levels, opposing zones)
    structure_beyond_tp1 = [c for c in structure_candidates if _is_beyond(c[0], tp1)]
    if structure_beyond_tp1:
        tp2 = structure_beyond_tp1[0][0]
        tp2_source = structure_beyond_tp1[0][2]
    else:
        # Next, prefer external liquidity beyond TP1 (runner targets)
        external_beyond_tp1 = [c for c in external_liquidity_candidates if _is_beyond(c[0], tp1)]
        if external_beyond_tp1:
            tp2 = external_beyond_tp1[0][0]
            tp2_source = external_beyond_tp1[0][2]
        else:
            # Next, try internal liquidity beyond TP1
            internal_liquidity = [c for c in liquidity_candidates if c[2] in ("liquidity_internal", "liquidity")]
            internal_beyond_tp1 = [c for c in internal_liquidity if _is_beyond(c[0], tp1)]
            if internal_beyond_tp1:
                tp2 = internal_beyond_tp1[0][0]
                tp2_source = internal_beyond_tp1[0][2]
            else:
                # Fallback: extend TP2 beyond TP1 using ATR or percentage
                tp1_distance = _distance_from_entry(tp1)
                extension = atr * 1.0 if atr else tp1_distance * 0.65
                if direction == 1:
                    tp2 = tp1 + extension
                else:
                    tp2 = tp1 - extension
                tp2_source = "extension"

    # Ensure TP2 is always beyond TP1
    if direction == 1 and tp2 <= tp1:
        tp2 = max(fallback_tp2, tp1 + (atr if atr else (tp1 - entry) * 0.5))
        tp2_source = "adjusted_fallback"
    elif direction == -1 and tp2 >= tp1:
        tp2 = min(fallback_tp2, tp1 - (atr if atr else (entry - tp1) * 0.5))
        tp2_source = "adjusted_fallback"

    # --- Select TP3: External liquidity / deep target beyond TP2 ---
    tp3 = fallback_tp3
    tp3_source = "atr_fallback"

    # First, try external liquidity targets beyond TP2 (PDH/PDL, PWH/PWL, external pools)
    external_beyond_tp2 = [c for c in external_liquidity_candidates if _is_beyond(c[0], tp2)]
    if external_beyond_tp2:
        tp3 = external_beyond_tp2[0][0]
        tp3_source = external_beyond_tp2[0][2]
    else:
        # Next, try session-based levels beyond TP2 (PDH/PDL, PWH/PWL)
        session_candidates = [c for c in liquidity_candidates if c[2] in ("pdh", "pdl", "pwh", "pwl")]
        session_beyond_tp2 = [c for c in session_candidates if _is_beyond(c[0], tp2)]
        if session_beyond_tp2:
            tp3 = session_beyond_tp2[0][0]
            tp3_source = session_beyond_tp2[0][2]
        else:
            # Next, try any liquidity target beyond TP2
            liquidity_beyond_tp2 = [c for c in liquidity_candidates if _is_beyond(c[0], tp2)]
            if liquidity_beyond_tp2:
                tp3 = liquidity_beyond_tp2[0][0]
                tp3_source = liquidity_beyond_tp2[0][2]
            else:
                # Next, try further structure targets beyond TP2
                structure_beyond_tp2 = [c for c in structure_candidates if _is_beyond(c[0], tp2)]
                if structure_beyond_tp2:
                    tp3 = structure_beyond_tp2[0][0]
                    tp3_source = structure_beyond_tp2[0][2]
                else:
                    # Fallback: extend TP3 beyond TP2 using ATR or percentage
                    tp2_distance = _distance_from_entry(tp2)
                    extension = atr * 1.5 if atr else tp2_distance * 0.5
                    if direction == 1:
                        tp3 = tp2 + extension
                    else:
                        tp3 = tp2 - extension
                    tp3_source = "extension"

    # Ensure TP3 is always beyond TP2
    if direction == 1 and tp3 <= tp2:
        tp3 = max(fallback_tp3, tp2 + (atr * 1.5 if atr else (tp2 - entry) * 0.4))
        tp3_source = "adjusted_fallback"
    elif direction == -1 and tp3 >= tp2:
        tp3 = min(fallback_tp3, tp2 - (atr * 1.5 if atr else (entry - tp2) * 0.4))
        tp3_source = "adjusted_fallback"

    logger.debug(
        f"3-Tier TP selected: TP1={tp1:.2f} ({tp1_source}), "
        f"TP2={tp2:.2f} ({tp2_source}), TP3={tp3:.2f} ({tp3_source})"
    )

    return (tp1, tp2, tp3, tp1_source, tp2_source, tp3_source)


def _is_valid_tp(price: float, entry: float, direction: int) -> bool:
    """Check if a price level is a valid TP target given direction."""
    try:
        price = float(price)
        if math.isnan(price) or math.isinf(price):
            return False
        if direction == 1:
            return price > entry
        else:
            return price < entry
    except (TypeError, ValueError):
        return False


def calculate_position_size(
    balance: float,
    risk_percent: float,
    entry: float,
    stop_loss: float,
    pip_value: float,
    pip_size: float = 0.01,
    symbol: Optional[str] = None
) -> float:
    """
    Calculate position size based on risk parameters.

    Formula: lot_size = risk_amount / (pip_distance * pip_value_per_lot)

    Args:
        balance: Account balance
        risk_percent: Risk percentage (0.5 to 2.0)
        entry: Entry price
        stop_loss: Stop loss price
        pip_value: Value per pip per lot (instrument-specific)
        pip_size: Price movement that equals one pip

    Returns:
        Position size in lots
    """
    if pip_value is None or pip_size is None:
        return 0.0

    for val in [balance, risk_percent, entry, stop_loss, pip_value, pip_size]:
        try:
            if val is None or math.isnan(val) or math.isinf(val):
                return 0.0
        except TypeError:
            return 0.0

    if entry <= 0 or stop_loss <= 0:
        return 0.0

    if balance <= 0:
        return 0.0

    risk_percent = min(risk_percent, 2.0)
    if risk_percent <= 0:
        return 0.0

    risk_amount = balance * (risk_percent / 100)
    pip_difference = abs(entry - stop_loss)

    epsilon = 1e-10
    if pip_difference < epsilon or pip_value < epsilon or pip_size < epsilon:
        return 0.0

    pip_count = pip_difference / pip_size
    if pip_count < epsilon:
        return 0.0

    denominator = pip_count * pip_value
    if denominator < epsilon:
        return 0.0

    lot_size = risk_amount / denominator

    meta = get_instrument_meta(symbol) if symbol else None
    if meta is not None:
        lot_size = round_lot(symbol, lot_size, round_down=True)
        if lot_size < meta.min_lot:
            return 0.0
        if lot_size > meta.max_lot:
            lot_size = meta.max_lot
    else:
        lot_size = round(lot_size, 2)
        if lot_size < 0.01:
            return 0.0

    MAX_LOT_SIZE = 100.0
    if lot_size > MAX_LOT_SIZE:
        lot_size = MAX_LOT_SIZE

    return lot_size


def calculate_rr(entry: float, stop_loss: float, take_profit: float) -> float:
    """
    Calculate risk:reward ratio.

    Args:
        entry: Entry price
        stop_loss: Stop loss price
        take_profit: Take profit price

    Returns:
        Risk:reward ratio (e.g., 2.0 means 1:2 RR)
    """
    for val in (entry, stop_loss, take_profit):
        try:
            if val is None or math.isnan(val) or math.isinf(val):
                return 0.0
        except TypeError:
            return 0.0

    risk = abs(entry - stop_loss)

    epsilon = 1e-10
    if risk < epsilon:
        return 0.0

    reward = abs(take_profit - entry)

    return round(reward / risk, 2)


def meets_min_rr(rr_ratio: float, min_rr: float = 2.0) -> bool:
    """
    Check if risk:reward ratio meets minimum threshold.

    Args:
        rr_ratio: Calculated risk:reward ratio
        min_rr: Minimum required ratio (default 2.0 for 1:2)

    Returns:
        True if ratio meets or exceeds minimum
    """
    if math.isnan(rr_ratio) or math.isnan(min_rr):
        return False
    if rr_ratio < 0 or min_rr < 0:
        return False

    epsilon = 1e-9
    return rr_ratio >= (min_rr - epsilon)
