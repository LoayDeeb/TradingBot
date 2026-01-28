"""
IDM (Inducement) Detector - SMC Style

Detects the FIRST pullback after a BOS/CHoCH event. This is the "trap zone"
where retail traders get caught before smart money continues in the trend direction.

SMC CONCEPT:
- After a BOS/CHoCH, the FIRST pullback is inducement (trap)
- You do NOT trade this zone - you wait for it to be swept
- After the sweep, displacement creates fresh OB/FVG
- Entry zones are only valid if formed AFTER the IDM sweep

SEQUENCE:
1. BOS/CHoCH occurs (structure break)
2. First pullback forms = INDUCEMENT (trap zone - don't trade!)
3. Price sweeps the inducement (liquidity grab)
4. Displacement occurs (strong move, creates FVG)
5. Fresh OB/FVG forms from displacement candle
6. Price returns to fresh OB/FVG = ENTRY ZONE (trade this!)

Key principle: "Never enter before liquidity is taken"
"""

import logging
from dataclasses import dataclass
from enum import Enum
from typing import List, Optional, Tuple

import pandas as pd

from config import IDM

logger = logging.getLogger(__name__)


class IDMType(Enum):
    """Classification of inducement points based on size."""
    MAJOR = "major"      # Clear internal swing, high probability
    MINOR = "minor"      # Smaller internal swing, medium probability
    WEAK = "weak"        # Barely visible swing, low probability


@dataclass
class IDMLevel:
    """Represents a detected inducement level (trap zone)."""
    price: float
    direction: int           # 1 = buy-side IDM (high), -1 = sell-side IDM (low)
    bar_index: int
    idm_type: IDMType
    swept: bool = False
    sweep_bar_index: Optional[int] = None
    structure_start_idx: int = 0
    structure_end_idx: Optional[int] = None
    # SMC addition: track displacement after sweep for entry zone validation
    displacement_bar_index: Optional[int] = None


def _get_price_columns(ohlc: pd.DataFrame) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """Get column names for OHLC data, handling case variations."""
    high_col = "high" if "high" in ohlc.columns else ("High" if "High" in ohlc.columns else None)
    low_col = "low" if "low" in ohlc.columns else ("Low" if "Low" in ohlc.columns else None)
    close_col = "close" if "close" in ohlc.columns else ("Close" if "Close" in ohlc.columns else None)
    open_col = "open" if "open" in ohlc.columns else ("Open" if "Open" in ohlc.columns else None)
    return high_col, low_col, close_col, open_col


def _calculate_atr(ohlc: pd.DataFrame, period: int = 14) -> float:
    """Calculate current ATR value."""
    high_col, low_col, close_col, _ = _get_price_columns(ohlc)
    if high_col is None or low_col is None or close_col is None:
        return 0.0
    if len(ohlc) < period + 1:
        return 0.0
    
    high = ohlc[high_col]
    low = ohlc[low_col]
    close = ohlc[close_col]
    
    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    
    atr = tr.rolling(window=period).mean().iloc[-1]
    return float(atr) if pd.notna(atr) else 0.0


def _find_structure_events(bos_choch: pd.DataFrame) -> List[Tuple[int, str, int]]:
    """
    Extract structure break events from BOS/CHoCH DataFrame.
    
    Returns:
        List of (bar_index, event_type, direction) tuples
        direction: 1 for bullish, -1 for bearish
    """
    events = []
    
    if bos_choch is None or bos_choch.empty:
        return events
    
    for idx in bos_choch.index:
        row = bos_choch.loc[idx]
        
        # Check BOS column
        bos_val = row.get('BOS', 0)
        if pd.notna(bos_val) and bos_val != 0:
            events.append((int(idx), 'BOS', int(bos_val)))
        
        # Check CHoCH column
        choch_val = row.get('CHOCH', row.get('CHoCH', 0))
        if pd.notna(choch_val) and choch_val != 0:
            events.append((int(idx), 'CHoCH', int(choch_val)))
    
    # Sort by bar index
    events.sort(key=lambda x: x[0])
    return events


def _find_internal_swings(
    ohlc: pd.DataFrame,
    swing_hl: pd.DataFrame,
    start_idx: int,
    end_idx: int,
    trend_direction: int,
) -> List[Tuple[int, float, int]]:
    """
    Find internal swing points between two structure events.
    
    For bullish trend (trend_direction=1): look for internal lows (pullback lows)
    For bearish trend (trend_direction=-1): look for internal highs (pullback highs)
    
    Returns:
        List of (bar_index, price, swing_direction) tuples
    """
    internal_swings = []
    
    if swing_hl is None or swing_hl.empty or ohlc is None or ohlc.empty:
        return internal_swings
    
    if 'HighLow' not in swing_hl.columns:
        return internal_swings
    
    high_col, low_col, _, _ = _get_price_columns(ohlc)
    if high_col is None or low_col is None:
        return internal_swings
    
    # Filter swings within the range (process in ascending order)
    for idx in sorted(swing_hl.index):
        if idx <= start_idx or idx >= end_idx:
            continue
        
        swing_dir = swing_hl.loc[idx].get('HighLow', 0)
        if pd.isna(swing_dir) or swing_dir == 0:
            continue
        
        swing_dir = int(swing_dir)
        
        # For bullish trend: IDM is the pullback low (swing_dir=-1)
        # For bearish trend: IDM is the pullback high (swing_dir=1)
        if trend_direction == 1 and swing_dir == -1:
            # Sell-side IDM (low that will be swept)
            if idx in ohlc.index:
                price = float(ohlc.loc[idx, low_col])
                internal_swings.append((int(idx), price, swing_dir))
        elif trend_direction == -1 and swing_dir == 1:
            # Buy-side IDM (high that will be swept)
            if idx in ohlc.index:
                price = float(ohlc.loc[idx, high_col])
                internal_swings.append((int(idx), price, swing_dir))
    
    return internal_swings


def _classify_idm(swing_size: float, atr: float) -> IDMType:
    """Classify IDM based on size relative to ATR."""
    if atr <= 0:
        return IDMType.MINOR
    
    atr_multiple = swing_size / atr
    
    if atr_multiple >= IDM.major_atr_threshold:
        return IDMType.MAJOR
    elif atr_multiple >= IDM.minor_atr_threshold:
        return IDMType.MINOR
    else:
        return IDMType.WEAK


def detect_idm(
    ohlc: pd.DataFrame,
    swing_hl: pd.DataFrame,
    bos_choch: pd.DataFrame,
    lookback: int = None,
) -> pd.DataFrame:
    """
    Detect IDM (Inducement) points - the FIRST pullback after BOS/CHoCH.

    SMC CONCEPT: The first pullback after a structure break is the "trap zone"
    where retail traders get caught. This is NOT where you enter - you wait
    for this level to be swept, then enter on fresh OB/FVG formed after.

    IDM is the internal swing point within a structure leg that:
    1. Forms AFTER a BOS/CHoCH (it's the FIRST internal pullback)
    2. Acts as a liquidity trap for retail traders
    3. Gets swept before price continues in the trend direction

    Args:
        ohlc: OHLC DataFrame with standard columns
        swing_hl: Swing highs/lows from SMC library (HighLow column: 1/-1)
        bos_choch: Structure breaks from SMC library (BOS/CHoCH columns)
        lookback: Number of bars to analyze (default from config)

    Returns:
        DataFrame with IDM detections indexed like ohlc:
        - IDM: 1 (buy-side IDM/high), -1 (sell-side IDM/low), 0 (none)
        - IDMPrice: Price level of the IDM
        - IDMType: major/minor/weak classification
        - IDMSwept: Whether the IDM has been swept
        - IDMSweepBar: Bar index where sweep occurred
        - IDMStructureStart: Bar index of structure event that started this leg
        - IDMStructureEnd: Bar index of the next structure event (end of leg)
        - IDMDisplacementBar: Bar index where displacement occurred after sweep
    """
    if lookback is None:
        lookback = IDM.lookback_bars
    
    # Initialize result DataFrame
    result = pd.DataFrame(index=ohlc.index)
    result['IDM'] = 0
    result['IDMPrice'] = None
    result['IDMType'] = None
    result['IDMSwept'] = False
    result['IDMSweepBar'] = None
    result['IDMStructureStart'] = None
    result['IDMStructureEnd'] = None
    result['IDMDisplacementBar'] = None  # SMC: track displacement after sweep
    
    if not IDM.enabled:
        return result
    
    if ohlc is None or ohlc.empty:
        return result
    
    if swing_hl is None or swing_hl.empty:
        logger.debug("No swing data for IDM detection")
        return result
    
    if bos_choch is None or bos_choch.empty:
        logger.debug("No structure data for IDM detection")
        return result
    
    # Get ATR for classification
    atr = _calculate_atr(ohlc)
    if atr <= 0:
        logger.debug("Cannot calculate ATR for IDM classification")
        return result
    
    high_col, low_col, _, _ = _get_price_columns(ohlc)
    if high_col is None or low_col is None:
        return result
    
    # Find all structure events
    structure_events = _find_structure_events(bos_choch)
    if len(structure_events) < 2:
        logger.debug("Not enough structure events for IDM detection")
        return result
    
    # Limit to lookback period
    min_idx = max(0, len(ohlc) - lookback)
    structure_events = [(idx, event, direction) for idx, event, direction in structure_events if idx >= min_idx]
    
    # Process each pair of consecutive structure events
    for i in range(len(structure_events) - 1):
        start_idx, start_event, trend_direction = structure_events[i]
        end_idx, end_event, _ = structure_events[i + 1]
        
        # Find internal swings between these events
        internal_swings = _find_internal_swings(
            ohlc, swing_hl, start_idx, end_idx, trend_direction
        )
        
        if not internal_swings:
            continue

        # SMC CONCEPT: IDM is the FIRST internal swing (first pullback) after BOS/CHoCH
        # This is the "trap zone" where retail traders get caught thinking the move is over.
        # The first pullback is where smart money sweeps liquidity before continuing.
        # (Changed from last swing to first swing for proper SMC implementation)
        idm_swing = internal_swings[0]
        
        idm_idx, idm_price, idm_dir = idm_swing
        
        # Calculate swing size for classification
        if trend_direction == 1:
            # Distance from structure high to IDM low
            structure_high = ohlc.loc[start_idx:end_idx, high_col].max()
            swing_size = abs(structure_high - idm_price)
        else:
            # Distance from structure low to IDM high
            structure_low = ohlc.loc[start_idx:end_idx, low_col].min()
            swing_size = abs(idm_price - structure_low)
        
        # Validate size (not too small, not too large)
        atr_multiple = swing_size / atr if atr > 0 else 0
        if atr_multiple < IDM.min_swing_size_atr:
            continue  # Too small, likely noise
        if atr_multiple > IDM.max_swing_size_atr:
            continue  # Too large, this is external liquidity not IDM
        
        # Classify the IDM
        idm_type = _classify_idm(swing_size, atr)
        
        # Filter by accepted types
        if idm_type == IDMType.MAJOR and not IDM.accept_major:
            continue
        if idm_type == IDMType.MINOR and not IDM.accept_minor:
            continue
        if idm_type == IDMType.WEAK and not IDM.accept_weak:
            continue
        
        # Record the IDM
        if idm_idx in result.index:
            result.loc[idm_idx, 'IDM'] = idm_dir
            result.loc[idm_idx, 'IDMPrice'] = idm_price
            result.loc[idm_idx, 'IDMType'] = idm_type.value
            result.loc[idm_idx, 'IDMStructureStart'] = start_idx
            result.loc[idm_idx, 'IDMStructureEnd'] = end_idx
    
    logger.debug(f"Detected {(result['IDM'] != 0).sum()} IDM points")
    return result


def check_idm_swept(
    ohlc: pd.DataFrame,
    idm_df: pd.DataFrame,
    current_bar_index: Optional[int] = None,
) -> pd.DataFrame:
    """
    Check which IDM levels have been swept by price action.

    An IDM is "swept" when price trades through the level and then
    shows rejection (reversal candle), indicating liquidity was taken.

    SMC CONCEPT: After the sweep, we also look for displacement - a strong
    move away from the IDM level that creates fresh structure (OB/FVG).
    Entry zones are only valid if formed AFTER this displacement.

    Args:
        ohlc: OHLC DataFrame
        idm_df: DataFrame from detect_idm()
        current_bar_index: Optional bar to limit analysis (for backtesting)

    Returns:
        Updated idm_df with IDMSwept, IDMSweepBar, and IDMDisplacementBar columns populated
    """
    if idm_df is None or idm_df.empty:
        return idm_df
    
    if ohlc is None or ohlc.empty:
        return idm_df
    
    result = idm_df.copy()
    
    high_col, low_col, close_col, _ = _get_price_columns(ohlc)
    if high_col is None or low_col is None:
        return result
    
    # Calculate ATR for sweep tolerance
    atr = _calculate_atr(ohlc)
    sweep_tolerance = atr * IDM.sweep_tolerance_atr if atr > 0 else 0
    
    # Get max bar to check
    base_max_bar = current_bar_index if current_bar_index is not None else len(ohlc) - 1
    
    # Check each IDM level
    idm_rows = result[result['IDM'] != 0]
    
    for idx in idm_rows.index:
        idm_price = result.loc[idx, 'IDMPrice']
        idm_dir = result.loc[idx, 'IDM']
        
        if pd.isna(idm_price):
            continue
        
        max_bar = base_max_bar
        structure_end = None
        if 'IDMStructureEnd' in result.columns:
            structure_end = result.loc[idx].get('IDMStructureEnd')
            if pd.notna(structure_end):
                max_bar = min(max_bar, int(structure_end) - 1)

        if max_bar <= int(idx):
            continue

        # Look for sweep in subsequent bars
        for check_idx in range(int(idx) + 1, int(max_bar) + 1):
            if check_idx not in ohlc.index:
                continue
            
            bar = ohlc.loc[check_idx]
            bar_high = bar.get(high_col)
            bar_low = bar.get(low_col)
            bar_close = bar.get(close_col)
            
            if pd.isna(bar_high) or pd.isna(bar_low) or pd.isna(bar_close):
                continue
            
            swept = False
            
            if idm_dir == -1:
                # Sell-side IDM (low): swept when price goes below
                if bar_low < idm_price - sweep_tolerance:
                    swept = True
                    # Check for reversal (close above the IDM level)
                    if IDM.require_reversal_candle:
                        if bar_close <= idm_price:
                            swept = False  # No reversal, not a clean sweep
            else:
                # Buy-side IDM (high): swept when price goes above
                if bar_high > idm_price + sweep_tolerance:
                    swept = True
                    # Check for reversal (close below the IDM level)
                    if IDM.require_reversal_candle:
                        if bar_close >= idm_price:
                            swept = False  # No reversal, not a clean sweep
            
            if swept:
                result.loc[idx, 'IDMSwept'] = True
                result.loc[idx, 'IDMSweepBar'] = check_idx

                # SMC: Look for displacement after the sweep
                # Displacement is a strong move away from IDM that creates fresh structure
                displacement_bar = _find_displacement_after_sweep(
                    ohlc, check_idx, idm_dir, idm_price, atr, high_col, low_col, close_col, max_bar
                )
                if displacement_bar is not None:
                    result.loc[idx, 'IDMDisplacementBar'] = displacement_bar

                break  # Found the sweep, stop checking

    swept_count = result['IDMSwept'].sum()
    logger.debug(f"Found {swept_count} swept IDM points")
    return result


def _find_displacement_after_sweep(
    ohlc: pd.DataFrame,
    sweep_bar: int,
    idm_dir: int,
    idm_price: float,
    atr: float,
    high_col: str,
    low_col: str,
    close_col: str,
    max_bar: int,
    min_displacement_atr: float = 1.0,
) -> Optional[int]:
    """
    Find the displacement candle after an IDM sweep.

    SMC CONCEPT: After liquidity is taken (IDM sweep), smart money drives price
    away with a strong displacement move. This creates fresh OB/FVG that are
    valid entry zones.

    Args:
        ohlc: OHLC DataFrame
        sweep_bar: Bar index where sweep occurred
        idm_dir: Direction of IDM (-1 for sell-side low, 1 for buy-side high)
        idm_price: Price level of IDM
        atr: Average True Range for measuring displacement strength
        high_col, low_col, close_col: Column names
        max_bar: Maximum bar to check
        min_displacement_atr: Minimum move size as ATR multiple to count as displacement

    Returns:
        Bar index of displacement candle, or None if not found
    """
    if atr <= 0:
        return None

    min_move = atr * min_displacement_atr

    # Look for strong move away from IDM within next few bars
    for check_idx in range(sweep_bar + 1, min(sweep_bar + 10, max_bar + 1)):
        if check_idx not in ohlc.index:
            continue

        bar = ohlc.loc[check_idx]
        bar_high = bar.get(high_col)
        bar_low = bar.get(low_col)
        bar_close = bar.get(close_col)

        if pd.isna(bar_high) or pd.isna(bar_low) or pd.isna(bar_close):
            continue

        if idm_dir == -1:
            # Sell-side IDM was swept (price went below)
            # Displacement is a strong bullish move away (up)
            move_size = bar_close - idm_price
            if move_size >= min_move:
                return check_idx
        else:
            # Buy-side IDM was swept (price went above)
            # Displacement is a strong bearish move away (down)
            move_size = idm_price - bar_close
            if move_size >= min_move:
                return check_idx

    return None


def get_active_idm(
    idm_df: pd.DataFrame,
    direction: int,
    current_price: float,
    require_swept: bool = True,
    max_distance_atr: float = 3.0,
    atr: Optional[float] = None,
) -> Optional[IDMLevel]:
    """
    Get the most relevant active IDM level for entry validation.
    
    For LONG entries (direction=1): Look for sell-side IDM (direction=-1) that was swept
    For SHORT entries (direction=-1): Look for buy-side IDM (direction=1) that was swept
    
    Args:
        idm_df: DataFrame from detect_idm() with sweep info
        direction: Trade direction (1=LONG, -1=SHORT)
        current_price: Current market price
        require_swept: If True, only return swept IDMs
        max_distance_atr: Maximum distance from current price (in ATR)
        atr: Optional pre-calculated ATR
        
    Returns:
        Most relevant IDMLevel or None
    """
    if idm_df is None or idm_df.empty:
        return None
    
    # For LONG entries, we want sell-side IDM (lows that were swept)
    # For SHORT entries, we want buy-side IDM (highs that were swept)
    target_idm_dir = -direction
    
    # Filter IDMs
    candidates = idm_df[idm_df['IDM'] == target_idm_dir].copy()
    
    if candidates.empty:
        return None
    
    # Filter by sweep status if required
    if require_swept:
        candidates = candidates[candidates['IDMSwept'] == True]
    
    if candidates.empty:
        return None
    
    # Filter by distance from current price
    if atr and atr > 0 and max_distance_atr > 0:
        max_distance = atr * max_distance_atr
        candidates = candidates[
            abs(candidates['IDMPrice'] - current_price) <= max_distance
        ]
    
    if candidates.empty:
        return None
    
    # Get the most recent (highest index) IDM
    best_idx = candidates.index.max()
    best_row = candidates.loc[best_idx]
    
    # Build IDMLevel object
    idm_type_str = best_row.get('IDMType', 'minor')
    try:
        idm_type = IDMType(idm_type_str) if idm_type_str else IDMType.MINOR
    except ValueError:
        idm_type = IDMType.MINOR
    
    return IDMLevel(
        price=float(best_row['IDMPrice']),
        direction=int(best_row['IDM']),
        bar_index=int(best_idx),
        idm_type=idm_type,
        swept=bool(best_row.get('IDMSwept', False)),
        sweep_bar_index=int(best_row['IDMSweepBar']) if pd.notna(best_row.get('IDMSweepBar')) else None,
        structure_start_idx=int(best_row['IDMStructureStart']) if pd.notna(best_row.get('IDMStructureStart')) else 0,
        structure_end_idx=int(best_row['IDMStructureEnd']) if pd.notna(best_row.get('IDMStructureEnd')) else None,
        displacement_bar_index=int(best_row['IDMDisplacementBar']) if pd.notna(best_row.get('IDMDisplacementBar')) else None,
    )


def score_idm_confluence(
    idm_df: pd.DataFrame,
    direction: int,
    entry_price: float,
    atr: Optional[float] = None,
) -> Tuple[float, Optional[IDMLevel]]:
    """
    Score IDM sweep as a confluence factor.
    
    Args:
        idm_df: DataFrame from detect_idm() with sweep info
        direction: Trade direction (1=LONG, -1=SHORT)
        entry_price: Proposed entry price
        atr: Optional pre-calculated ATR
        
    Returns:
        Tuple of (score_bonus, idm_level)
    """
    if not IDM.prefer_idm_sweep:
        return 0.0, None
    
    relevant_idm = get_active_idm(
        idm_df,
        direction=direction,
        current_price=entry_price,
        require_swept=True,
        atr=atr,
    )
    
    if relevant_idm is None:
        return 0.0, None
    
    # Bonus based on IDM type
    type_multipliers = {
        IDMType.MAJOR: 1.0,
        IDMType.MINOR: 0.7,
        IDMType.WEAK: 0.3,
    }
    multiplier = type_multipliers.get(relevant_idm.idm_type, 0.5)
    score = IDM.idm_sweep_score_bonus * multiplier

    return score, relevant_idm


def validate_entry_zone_timing(
    idm_level: Optional[IDMLevel],
    entry_zone_bar_index: int,
    require_post_sweep: bool = True,
    require_post_displacement: bool = False,
) -> Tuple[bool, str]:
    """
    Validate that an entry zone was formed AFTER the IDM sweep.

    SMC CONCEPT: The first pullback after BOS/CHoCH is a trap (IDM).
    You don't trade this zone - you wait for it to be swept, then enter
    on FRESH OB/FVG that forms after the sweep/displacement.

    Args:
        idm_level: IDMLevel from get_active_idm()
        entry_zone_bar_index: Bar index where the entry zone (OB/FVG) was formed
        require_post_sweep: If True, entry zone must form after sweep
        require_post_displacement: If True, entry zone must form after displacement

    Returns:
        Tuple of (is_valid, reason_string)
    """
    if idm_level is None:
        # No IDM detected - can't validate timing
        # This is OK if IDM detection is optional
        return True, "no_idm_detected"

    if not idm_level.swept:
        # IDM not yet swept - can't enter
        return False, "idm_not_swept"

    if idm_level.sweep_bar_index is None:
        # Sweep detected but no bar index - shouldn't happen
        return False, "sweep_bar_unknown"

    # Check if entry zone formed after sweep
    if require_post_sweep:
        if entry_zone_bar_index <= idm_level.sweep_bar_index:
            return False, f"entry_zone_before_sweep:{entry_zone_bar_index}<={idm_level.sweep_bar_index}"

    # Optionally require entry zone to form after displacement
    if require_post_displacement:
        if idm_level.displacement_bar_index is None:
            return False, "no_displacement_after_sweep"
        if entry_zone_bar_index <= idm_level.displacement_bar_index:
            return False, f"entry_zone_before_displacement:{entry_zone_bar_index}<={idm_level.displacement_bar_index}"

    return True, "valid"


def get_minimum_entry_bar(idm_level: Optional[IDMLevel]) -> Optional[int]:
    """
    Get the minimum bar index for valid entry zones based on IDM sweep.

    SMC CONCEPT: Entry zones (OB/FVG) are only valid if formed AFTER the IDM sweep.
    This function returns the bar index after which entry zones become valid.

    Args:
        idm_level: IDMLevel from get_active_idm()

    Returns:
        Minimum bar index for valid entry zones, or None if no constraint
    """
    if idm_level is None:
        return None

    if not idm_level.swept or idm_level.sweep_bar_index is None:
        return None

    # Entry zones must form after the sweep
    # If displacement is detected, prefer that as the threshold
    if idm_level.displacement_bar_index is not None:
        return idm_level.displacement_bar_index

    return idm_level.sweep_bar_index
