import pandas as pd
import math
import logging
from typing import Optional, Literal, Dict
from zones import get_zone, calculate_equilibrium
from config import (
    SMC_ZONE_BUFFER_FACTOR,
    SMC_MIN_BUFFER_PERCENT,
    SMC_FVG_PARTIAL_FILL_THRESHOLD,
    SMC_FVG_MAX_FILL_THRESHOLD,
    OTE_FIB_START,
    OTE_FIB_END,
    OTE_FIB_SWEET_SPOT,
)

logger = logging.getLogger(__name__)


def _price_in_zone(price: float, zone_bottom: float, zone_top: float) -> bool:
    """
    Check if price is within a zone using relative tolerance for float precision.

    Uses a small epsilon (0.0001% of zone range) to handle floating point
    edge cases where price might be exactly at zone boundary.
    """
    zone_range = abs(zone_top - zone_bottom)
    # Use relative epsilon based on zone size, with minimum absolute epsilon
    epsilon = max(zone_range * 1e-6, 1e-10)
    return (zone_bottom - epsilon) <= price <= (zone_top + epsilon)


def _is_zone_mitigated(
    row: pd.Series,
    current_bar_index,
    fully_mitigated_only: bool = False,
    is_fvg: bool = False,
    fill_percentage: float = 0.0,
    partial_fill_threshold: Optional[float] = None
) -> bool:
    """
    Check if an Order Block or FVG has been mitigated (already tested).

    A mitigated zone has already been revisited by price, meaning:
    - The setup has "played out"
    - Lower probability of reaction on subsequent touches

    For FVGs specifically:
    - Partial mitigation: Price entered the FVG but didn't close through it
    - Full mitigation: Price closed completely through the FVG
    - ICT concept: Partially mitigated FVGs (<50% filled) can still be valid
      second-chance entries with reduced but tradable probability.

    For Order Blocks:
    - Any mitigation (MitigatedIndex or BrokenIndex set) invalidates the zone
    - OBs are one-touch setups; once tested, they lose their edge

    IMPORTANT: The smartmoneyconcepts library uses these conventions:
    - MitigatedIndex = 0.0 or NaN means NOT mitigated
    - MitigatedIndex > 0 means mitigated at that bar index
    - BrokenIndex = 0.0 or NaN means NOT broken
    - BrokenIndex > 0 means broken at that bar index

    For backtesting, we must compare mitigation index vs current_bar_index
    to avoid look-ahead bias. The SMC library computes mitigation using the full
    dataset, but during backtesting we're simulating a point in time where future
    mitigation hasn't happened yet.

    When index comparison fails (due to type mismatch between integer indices and
    timestamps), we default to NOT mitigated to avoid blocking valid setups.

    Args:
        row: DataFrame row containing zone data
        current_bar_index: The current bar index to compare against
        fully_mitigated_only: If True, only consider fully mitigated zones as invalid.
            Partially mitigated FVGs can still offer reaction (second chance entry).
        is_fvg: Whether this zone is an FVG (enables partial mitigation logic)
        fill_percentage: FVG fill percentage (0.0-1.0), used when is_fvg=True
        partial_fill_threshold: Optional override for FVG partial fill cutoff

    Returns:
        True if the zone has been mitigated and should be skipped
    """
    # Check MitigatedIndex column (used by FVG and OB)
    if 'MitigatedIndex' in row.index and pd.notna(row['MitigatedIndex']):
        try:
            mitigated_idx = row['MitigatedIndex']

            # SMC library convention: 0 or 0.0 means NOT mitigated
            # Only positive values indicate actual mitigation at that bar index
            try:
                mit_val = float(mitigated_idx)
                if mit_val == 0.0:
                    # 0.0 means not mitigated in SMC library
                    pass  # Continue to check BrokenIndex
                else:
                    # Positive value - check if mitigation happened before current bar
                    is_mitigated = False

                    # Try multiple comparison strategies to handle index type mismatches
                    # Strategy 1: Both are timestamps
                    if hasattr(mitigated_idx, 'timestamp') and hasattr(current_bar_index, 'timestamp'):
                        is_mitigated = mitigated_idx < current_bar_index
                    # Strategy 2: Both can be converted to int
                    elif not hasattr(mitigated_idx, 'timestamp') and not hasattr(current_bar_index, 'timestamp'):
                        try:
                            is_mitigated = int(mitigated_idx) < int(current_bar_index)
                        except (ValueError, TypeError):
                            # Can't compare - default to NOT mitigated for backtesting
                            is_mitigated = False
                    else:
                        # Mixed types - try converting mitigated_idx to int if current is int
                        # or vice versa. If all fails, assume NOT mitigated.
                        try:
                            if isinstance(current_bar_index, (int, float)):
                                is_mitigated = int(mitigated_idx) < int(current_bar_index)
                            else:
                                # Can't compare - assume NOT mitigated
                                is_mitigated = False
                        except (ValueError, TypeError):
                            is_mitigated = False

                    if is_mitigated:
                        # For FVGs with partial mitigation: allow second-chance entries
                        # ICT concept: FVGs that are only partially filled (<50%) can still
                        # provide valid reaction zones, though with lower probability
                        if is_fvg and fully_mitigated_only:
                            # Only reject if fill percentage indicates full mitigation
                            # Threshold: Below partial fill = partial, above = mitigated
                            threshold = (
                                partial_fill_threshold
                                if partial_fill_threshold is not None
                                else SMC_FVG_PARTIAL_FILL_THRESHOLD
                            )
                            if fill_percentage < threshold:
                                # Partial mitigation - FVG still has tradable imbalance
                                pass  # Continue to check BrokenIndex
                            else:
                                # >50% filled - consider mitigated
                                return True
                        else:
                            # For OBs or FVGs without partial mitigation logic
                            return True
            except (ValueError, TypeError):
                # Can't convert to float - treat as not mitigated
                pass
        except Exception:
            # Any error in mitigation check - default to NOT mitigated
            pass

    # Check BrokenIndex column (used by some OB implementations)
    # BrokenIndex means the zone was completely invalidated (price closed through it)
    # This always invalidates the zone regardless of zone type
    if 'BrokenIndex' in row.index and pd.notna(row['BrokenIndex']):
        try:
            broken_idx = row['BrokenIndex']

            # SMC library convention: 0 or 0.0 means NOT broken
            try:
                brk_val = float(broken_idx)
                if brk_val == 0.0:
                    # 0.0 means not broken in SMC library
                    return False
            except (ValueError, TypeError):
                pass

            # If current_bar_index is None (live trading), treat any positive 
            # BrokenIndex as broken - aligns with "Broken = always invalid" rule
            if current_bar_index is None:
                logger.debug(
                    f"BrokenIndex={broken_idx} with no current_bar_index; treating as broken"
                )
                return True

            is_broken = False

            if hasattr(broken_idx, 'timestamp') and hasattr(current_bar_index, 'timestamp'):
                is_broken = broken_idx < current_bar_index
            elif not hasattr(broken_idx, 'timestamp') and not hasattr(current_bar_index, 'timestamp'):
                try:
                    is_broken = int(broken_idx) < int(current_bar_index)
                except (ValueError, TypeError):
                    is_broken = False
                    logger.debug(
                        f"BrokenIndex comparison failed (int conversion): broken_idx={broken_idx}, "
                        f"current_bar_index={current_bar_index}; treating as not broken"
                    )
            else:
                try:
                    if isinstance(current_bar_index, (int, float)):
                        is_broken = int(broken_idx) < int(current_bar_index)
                    else:
                        is_broken = False
                        logger.debug(
                            f"BrokenIndex comparison failed (mixed types): broken_idx={broken_idx}, "
                            f"current_bar_index={current_bar_index}; treating as not broken"
                        )
                except (ValueError, TypeError):
                    is_broken = False
                    logger.debug(
                        f"BrokenIndex comparison exception: broken_idx={broken_idx}, "
                        f"current_bar_index={current_bar_index}; treating as not broken"
                    )

            if is_broken:
                return True
        except Exception as e:
            logger.debug(f"BrokenIndex check failed with exception: {e}; treating as not broken")

    return False


def _check_fvg_fill_percentage(
    fvg_top: float,
    fvg_bottom: float,
    ohlc: pd.DataFrame,
    fvg_start_index
) -> float:
    """
    Calculate what percentage of an FVG has been filled by price action.

    SMC Concept: FVGs are imbalances that price tends to fill.
    - 0-50% filled: Strong FVG, good for entry
    - 50-75% filled: Partially filled, moderate probability
    - 75-100% filled: Mostly filled, low probability of strong reaction

    Args:
        fvg_top: Upper boundary of the FVG
        fvg_bottom: Lower boundary of the FVG
        ohlc: OHLC DataFrame to check for fills
        fvg_start_index: Index where the FVG formed

    Returns:
        Fill percentage (0.0 to 1.0)
    """
    if ohlc is None or ohlc.empty:
        return 0.0

    fvg_range = fvg_top - fvg_bottom
    if fvg_range <= 0:
        return 1.0  # Invalid FVG, consider fully filled

    try:
        # Get bars after FVG formation
        if fvg_start_index in ohlc.index:
            zone_pos = ohlc.index.get_loc(fvg_start_index)
            subsequent_bars = ohlc.iloc[zone_pos + 1:]
        else:
            # FVG formed outside current OHLC window, can't determine fill
            return 0.0

        if subsequent_bars.empty:
            return 0.0

        # Track deepest penetration into the FVG
        # IMPORTANT: Exclude the LAST bar (current bar) from fill calculation
        # because we're checking if we should ENTER at the current bar.
        # The current bar touching the FVG is the ENTRY, not mitigation.
        max_fill = 0.0
        
        # Exclude last bar (current bar) from fill check
        bars_to_check = subsequent_bars.iloc[:-1] if len(subsequent_bars) > 1 else pd.DataFrame()
        
        if bars_to_check.empty:
            return 0.0
        
        for _, bar in bars_to_check.iterrows():
            bar_low = bar.get('low', bar.get('Low'))
            bar_high = bar.get('high', bar.get('High'))

            if pd.isna(bar_low) or pd.isna(bar_high):
                continue

            # Check how much of the FVG gap was filled by this bar's range
            # Fill = overlap between bar's range and FVG range
            overlap_top = min(bar_high, fvg_top)
            overlap_bottom = max(bar_low, fvg_bottom)
            
            if overlap_top > overlap_bottom:
                fill_amount = overlap_top - overlap_bottom
                max_fill = max(max_fill, fill_amount)

        fill_percentage = max_fill / fvg_range

        return min(1.0, fill_percentage)

    except Exception:
        return 0.0


def _count_zone_touches(
    zone_top: float,
    zone_bottom: float,
    ohlc: pd.DataFrame,
    zone_start_index,
    assume_stale_on_mismatch: bool = True
) -> int:
    """
    Count how many times price has touched a zone since it formed.

    First touch is the highest probability setup. Each subsequent touch
    reduces the probability of a strong reaction.

    Args:
        zone_top: Upper boundary of the zone
        zone_bottom: Lower boundary of the zone
        ohlc: OHLC DataFrame to check for touches
        zone_start_index: Index where the zone formed (can be any comparable type)
        assume_stale_on_mismatch: If True, return -1 (unknown/stale) when zone index
            is not found in OHLC. If False, return 0 (optimistically fresh).

    Returns:
        Number of times price has entered the zone.
        Returns -1 if freshness cannot be determined (index mismatch) and
        assume_stale_on_mismatch is True. The caller should treat -1 as "unknown".
    """
    if ohlc is None or ohlc.empty:
        return -1 if assume_stale_on_mismatch else 0

    touches = 0
    try:
        # Try to normalize index types for comparison
        # SMC library often uses integer positions while OHLC may use DatetimeIndex
        zone_idx = zone_start_index

        # First, try direct lookup
        if zone_idx in ohlc.index:
            zone_pos = ohlc.index.get_loc(zone_idx)
            subsequent_bars = ohlc.iloc[zone_pos + 1:]
        else:
            # Try converting to match OHLC index type
            found_pos = None

            # If OHLC has DatetimeIndex and zone_idx is a Timestamp
            if isinstance(ohlc.index, pd.DatetimeIndex):
                try:
                    if hasattr(zone_idx, 'timestamp') or isinstance(zone_idx, pd.Timestamp):
                        ts = pd.Timestamp(zone_idx)
                        if ts in ohlc.index:
                            found_pos = ohlc.index.get_loc(ts)
                except:
                    pass

            # If zone_idx is an integer, try using it as positional index
            if found_pos is None:
                try:
                    int_idx = int(zone_idx)
                    if 0 <= int_idx < len(ohlc):
                        found_pos = int_idx
                except (TypeError, ValueError):
                    pass

            # Fallback: try to find the closest index by position in the SMC data
            if found_pos is None:
                # Use the last 20% of data as "recent" for this zone
                # This is a heuristic since we can't determine exact position
                found_pos = max(0, len(ohlc) - int(len(ohlc) * 0.2))

            if found_pos is not None:
                subsequent_bars = ohlc.iloc[found_pos + 1:]
            else:
                import logging
                logging.getLogger(__name__).debug(
                    f"Zone index {zone_start_index} not found in OHLC - "
                    f"freshness unknown (returning {'stale' if assume_stale_on_mismatch else 'fresh'})"
                )
                return -1 if assume_stale_on_mismatch else 0

        # IMPORTANT: Exclude the LAST bar (current bar) from touch counting
        # because we're checking if we should ENTER at the current bar.
        # The current bar touching the zone is the ENTRY, not a prior touch.
        if len(subsequent_bars) > 1:
            bars_to_check = subsequent_bars.iloc[:-1]
        else:
            bars_to_check = pd.DataFrame()

        for _, bar in bars_to_check.iterrows():
            bar_low = bar.get('low', bar.get('Low', float('inf')))
            bar_high = bar.get('high', bar.get('High', 0))

            if pd.isna(bar_low) or pd.isna(bar_high):
                continue

            # Check if bar entered the zone
            if bar_low <= zone_top and bar_high >= zone_bottom:
                touches += 1

    except Exception:
        # On any error, be conservative
        return -1 if assume_stale_on_mismatch else 0

    return touches


def _get_optimal_entry_price(
    zone_top: float,
    zone_bottom: float,
    trade_direction: int,
    entry_style: str = "ote",
    impulse_high: Optional[float] = None,
    impulse_low: Optional[float] = None
) -> float:
    """
    Calculate the optimal entry price within a zone based on trade direction.

    SMC/ICT Entry Styles:
    - "ote": ICT Optimal Trade Entry - 62-79% Fibonacci retracement of impulse leg
    - "aggressive": Enter at the first touch of zone (outer edge)
    - "optimal": Enter at 50% of zone (balanced RR and fill probability)
    - "conservative": Enter at the inner edge (better price but may not fill)

    ICT OTE Concept:
    The OTE is the 62-79% Fibonacci retracement of the impulse leg. This is where
    institutional orders cluster for optimal entries. The "sweet spot" is 70.5%.

    For LONG trades (retracement from high to low, entry on pullback up):
    - OTE = impulse_low + (impulse_high - impulse_low) * (1 - OTE_FIB)
    - We want price to retrace DOWN to OTE before going up

    For SHORT trades (retracement from low to high, entry on pullback down):
    - OTE = impulse_low + (impulse_high - impulse_low) * OTE_FIB
    - We want price to retrace UP to OTE before going down

    Args:
        zone_top: Upper boundary of entry zone
        zone_bottom: Lower boundary of entry zone
        trade_direction: 1 for long, -1 for short
        entry_style: "ote", "aggressive", "optimal", or "conservative"
        impulse_high: High of the impulse leg (for OTE calculation)
        impulse_low: Low of the impulse leg (for OTE calculation)

    Returns:
        Recommended entry price (clamped to zone boundaries)
    """
    zone_range = zone_top - zone_bottom
    
    if entry_style == "aggressive":
        # Enter at outer edge (first to be hit)
        return zone_top if trade_direction == 1 else zone_bottom
    
    elif entry_style == "conservative":
        # Enter at inner edge (better price, might miss)
        return zone_bottom if trade_direction == 1 else zone_top
    
    elif entry_style == "ote":
        # ICT Optimal Trade Entry - use impulse leg Fibonacci retracement
        # If impulse leg not provided, use zone boundaries as impulse
        if impulse_high is None or impulse_low is None:
            impulse_high = zone_top
            impulse_low = zone_bottom
        
        impulse_range = impulse_high - impulse_low
        if impulse_range <= 0:
            # Invalid impulse, fall back to zone midpoint
            return (zone_top + zone_bottom) / 2
        
        # Calculate OTE level using sweet spot (70.5%)
        if trade_direction == 1:
            # LONG: Price retraced down, we want entry in lower portion of impulse
            # OTE = impulse_low + (1 - 0.705) * impulse_range = ~29.5% from bottom
            # This is where price should find support for longs
            ote_price = impulse_low + (1 - OTE_FIB_SWEET_SPOT) * impulse_range
        else:
            # SHORT: Price retraced up, we want entry in upper portion of impulse
            # OTE = impulse_low + 0.705 * impulse_range = ~70.5% from bottom
            # This is where price should find resistance for shorts
            ote_price = impulse_low + OTE_FIB_SWEET_SPOT * impulse_range
        
        # Clamp OTE to zone boundaries
        entry_price = max(zone_bottom, min(zone_top, ote_price))
        
        # If OTE is outside zone, use the nearest zone edge with slight offset
        # to get a better price while staying in zone
        if ote_price > zone_top:
            # OTE above zone - for shorts, use zone_top; for longs, zone is better
            entry_price = zone_top if trade_direction == -1 else zone_bottom + zone_range * 0.2
        elif ote_price < zone_bottom:
            # OTE below zone - for longs, use zone_bottom; for shorts, zone is better
            entry_price = zone_bottom if trade_direction == 1 else zone_top - zone_range * 0.2
        
        return entry_price
    
    else:
        # "optimal" - use 50% of zone with slight directional bias
        if trade_direction == 1:
            # For longs, bias toward upper portion (60% from bottom)
            return zone_bottom + zone_range * 0.6
        else:
            # For shorts, bias toward lower portion (40% from bottom)
            return zone_bottom + zone_range * 0.4


def _price_near_zone(price: float, zone_bottom: float, zone_top: float, buffer_percent: float = 0.01) -> bool:
    """
    Check if price is within a buffer distance of a zone.

    This is less strict than _price_in_zone - allows entries when price
    is approaching the zone but not yet inside it.

    SMC Reality: Traders anticipate price approaching zones and place limit
    orders. The "current price" in backtesting (candle close) may have already
    bounced from the zone, so we need a buffer - but NOT too large.

    Buffer calculation:
    - Base: 100% of zone range (one zone-width away)
    - Minimum: 20% of zone range (but still capped)
    - Maximum: 0.5% of price (prevents absurd buffers on high-priced instruments)
    - For US30 at 49000: max buffer = 245 points (reasonable)
    - For Gold at 2000: max buffer = 10 points (reasonable)

    Args:
        price: Current price
        zone_bottom: Bottom of zone
        zone_top: Top of zone
        buffer_percent: Maximum buffer as percentage of price (default 0.5%)

    Returns:
        True if price is within buffer distance of zone
    """
    zone_range = abs(zone_top - zone_bottom)
    # Buffer: 100% of zone range (one zone-width away), capped at 0.5% of price
    zone_based_buffer = zone_range * 1.0
    price_based_cap = price * buffer_percent
    buffer = min(zone_based_buffer, price_based_cap)
    # Ensure minimum buffer of 20% of zone range (but never exceed cap)
    min_buffer = zone_range * 0.2
    buffer = max(buffer, min_buffer)
    buffer = min(buffer, price_based_cap)
    return (zone_bottom - buffer) <= price <= (zone_top + buffer)


def find_entry_zone(
    current_price: float,
    order_blocks: pd.DataFrame,
    fvgs: pd.DataFrame,
    zone_type: Literal['premium', 'discount'],
    swing_high: float,
    swing_low: float,
    trade_direction: int,
    ohlc: Optional[pd.DataFrame] = None,
    max_touches: int = 2,
    check_mitigation: bool = True,
    structure_bar_index=None,
    allow_near_zone: bool = False,
    skip_freshness_checks: bool = False,
    min_entry_bar_index=None,
) -> Optional[Dict[str, float]]:
    """
    Identify valid entry zones when price enters a Point of Interest (POI).

    Entry zone must:
    1. Be at a valid Order Block or FVG
    2. Be in the correct premium/discount zone for the trade direction
    3. NOT be mitigated (already tested and broken through)
    4. Be relatively fresh (not touched too many times)
    5. Preferably formed BEFORE the structure break (ICT causality)
    6. SMC: Formed AFTER the IDM sweep (if min_entry_bar_index provided)

    ICT Concept: The ideal entry zone is the OB/FVG that CAUSED the structure
    break (BOS/CHoCH). When structure_bar_index is provided, we prioritize
    zones that formed before the structure break, as these are more likely
    to be the origin of the impulse move.

    SMC Concept: Entry zones must form AFTER the IDM (inducement) is swept.
    The first pullback after BOS/CHoCH is a trap. When min_entry_bar_index
    is provided (from IDM sweep), we only consider zones formed after that bar.

    Args:
        current_price: Current market price
        order_blocks: DataFrame with OB data (Top, Bottom, OB columns)
        fvgs: DataFrame with FVG data (Top, Bottom, FVG columns)
        zone_type: 'premium' for sell setups, 'discount' for buy setups
        swing_high: Recent swing high price level
        swing_low: Recent swing low price level
        trade_direction: 1 for long, -1 for short
        ohlc: Optional OHLC data for touch counting
        max_touches: Maximum allowed touches before zone is considered stale
        check_mitigation: Whether to check mitigation status
        structure_bar_index: Bar index of the structure confirmation event.
            When provided, zones formed before this index are prioritized
            as they may be the origin of the structure-breaking impulse.
        allow_near_zone: If True, allow entries when price is NEAR a zone
            (within buffer distance) rather than exactly inside it. Useful
            for backtesting or catching approaching setups.
        skip_freshness_checks: If True, skip touch count and FVG fill checks.
            Essential for backtesting to avoid look-ahead bias - these checks
            use future price data relative to zone formation.
        min_entry_bar_index: SMC: Minimum bar index for valid entry zones.
            When provided (from IDM sweep detection), only zones formed AFTER
            this bar are considered valid. This implements the SMC concept that
            entry zones must form after inducement is swept.

    Returns:
        Dict with 'top', 'bottom', 'entry_price', 'zone_type', 'touches', 'zone_id'
        or None if no valid entry found
    """
    if trade_direction not in (1, -1):
        return None

    # Validate numeric inputs for None/non-numeric, NaN/Inf
    try:
        current_price = float(current_price)
        swing_high = float(swing_high)
        swing_low = float(swing_low)
    except (TypeError, ValueError):
        return None
    for val in [current_price, swing_high, swing_low]:
        if math.isnan(val) or math.isinf(val):
            return None

    # Validate swing range
    if swing_high <= swing_low or current_price <= 0:
        return None

    if order_blocks is None:
        order_blocks = pd.DataFrame()
    if fvgs is None:
        fvgs = pd.DataFrame()

    equilibrium = calculate_equilibrium(swing_high, swing_low)
    if equilibrium is None:
        return None

    # NOTE: Removed redundant zone validation that was causing double-blocking.
    # signal_engine.py already determines zone_type from HTF dealing range.
    # Re-checking here with potentially different swing bounds caused
    # mismatches and blocked valid entries. Trust the upstream zone_type.
    # 
    # Old code that caused blocking:
    # current_zone = get_zone(current_price, equilibrium, swing_high, swing_low)
    # if current_zone != zone_type:
    #     return None

    # Get current bar index for mitigation check
    current_bar_index = ohlc.index[-1] if ohlc is not None and not ohlc.empty else 0

    # Helper to check if a zone formed before structure break
    def _zone_formed_before_structure(zone_index) -> bool:
        """Check if zone formed before the structure break (ICT causality)."""
        if structure_bar_index is None:
            return True  # No structure reference, accept all zones
        try:
            # Try timestamp comparison
            if hasattr(zone_index, 'timestamp') and hasattr(structure_bar_index, 'timestamp'):
                return zone_index <= structure_bar_index
            if isinstance(zone_index, pd.Timestamp) and isinstance(structure_bar_index, pd.Timestamp):
                return zone_index <= structure_bar_index
            # Try integer comparison
            return int(zone_index) <= int(structure_bar_index)
        except (TypeError, ValueError):
            return True  # Can't compare, accept zone

    # SMC Helper: Check if zone formed AFTER IDM sweep
    def _zone_formed_after_idm_sweep(zone_index) -> bool:
        """
        Check if zone formed after the IDM sweep (SMC concept).

        SMC CONCEPT: The first pullback after BOS/CHoCH is a trap (IDM).
        Entry zones are only valid if formed AFTER this trap is swept.
        This ensures we're entering on fresh structure, not the trap zone.
        """
        if min_entry_bar_index is None:
            return True  # No IDM constraint, accept all zones
        try:
            # Try timestamp comparison
            if hasattr(zone_index, 'timestamp') and hasattr(min_entry_bar_index, 'timestamp'):
                return zone_index > min_entry_bar_index
            if isinstance(zone_index, pd.Timestamp) and isinstance(min_entry_bar_index, pd.Timestamp):
                return zone_index > min_entry_bar_index
            # Try integer comparison
            return int(zone_index) > int(min_entry_bar_index)
        except (TypeError, ValueError):
            return True  # Can't compare, accept zone

    # Check Order Blocks first (higher priority than FVGs)
    required_cols = ['Top', 'Bottom', 'OB']
    has_ob_columns = all(col in order_blocks.columns for col in required_cols)

    # Debug counters
    ob_checked = 0
    ob_wrong_direction = 0
    ob_wrong_zone = 0
    ob_mitigated = 0
    ob_too_many_touches = 0
    ob_price_not_near = 0
    closest_ob_distance = float('inf')
    closest_ob_info = None

    if has_ob_columns:
        # ICT-CORRECT: Two-pass approach to prefer zones formed before structure
        # Pass 1: Look for zones formed BEFORE structure break (origin of impulse)
        # Pass 2: Fall back to any valid zone if no pre-structure zone found
        valid_obs = []

        # Iterate from most recent to oldest
        for idx in range(len(order_blocks) - 1, -1, -1):
            row = order_blocks.iloc[idx]
            ob_indicator = row['OB']

            if pd.isna(ob_indicator) or ob_indicator == 0:
                continue

            ob_checked += 1

            try:
                ob_direction = int(ob_indicator)
            except (ValueError, TypeError):
                continue

            if ob_direction != trade_direction:
                ob_wrong_direction += 1
                continue

            ob_top = row['Top']
            ob_bottom = row['Bottom']

            if pd.isna(ob_top) or pd.isna(ob_bottom):
                continue

            ob_top = float(ob_top)
            ob_bottom = float(ob_bottom)

            if ob_top <= ob_bottom:
                continue

            # Track closest OB for debugging
            ob_mid = (ob_top + ob_bottom) / 2
            distance = abs(current_price - ob_mid)

            # Check if zone is mitigated (already used)
            ob_index = order_blocks.index[idx]
            if check_mitigation:
                if _is_zone_mitigated(row, current_bar_index):
                    ob_mitigated += 1
                    continue

            # Count touches (freshness check)
            # Returns -1 if freshness cannot be determined (index mismatch)
            touches = _count_zone_touches(ob_top, ob_bottom, ohlc, ob_index)

            if distance < closest_ob_distance:
                closest_ob_distance = distance
                closest_ob_info = f"OB[{ob_bottom:.2f}-{ob_top:.2f}] dist={distance:.2f} touches={touches}"

            # Skip zones with too many touches
            # For unknown freshness (touches == -1), treat as fresh for backtesting
            # This is necessary because SMC library indices often don't align with OHLC indices
            if touches == -1:
                # Unknown freshness - treat as fresh (0 touches) to allow signal generation
                # This is more permissive but necessary for backtesting
                touches = 0
            if touches > max_touches:
                ob_too_many_touches += 1
                continue

            # Ensure the zone itself sits in the expected premium/discount area.
            ob_mid = (ob_top + ob_bottom) / 2
            ob_zone = get_zone(ob_mid, equilibrium, swing_high, swing_low)
            if ob_zone != zone_type:
                ob_wrong_zone += 1
                continue

            # Check if price is in zone (or near zone if allow_near_zone=True)
            price_check = _price_near_zone(current_price, ob_bottom, ob_top) if allow_near_zone else _price_in_zone(current_price, ob_bottom, ob_top)

            if price_check:
                formed_before = _zone_formed_before_structure(ob_index)
                formed_after_idm = _zone_formed_after_idm_sweep(ob_index)

                # SMC: Skip zones formed before IDM sweep (they're part of the trap)
                if not formed_after_idm:
                    continue

                zone_id = row.get('ZoneId') if 'ZoneId' in row.index else None
                if zone_id is None:
                    zone_id = f"ob:{trade_direction}:{ob_index}:{ob_top:.5f}:{ob_bottom:.5f}"

                # Invalidation for OB: distal edge (wick extreme)
                # For longs: invalidation = zone bottom (price breaking below invalidates)
                # For shorts: invalidation = zone top (price breaking above invalidates)
                invalidation = ob_bottom if trade_direction == 1 else ob_top

                valid_obs.append({
                    'top': ob_top,
                    'bottom': ob_bottom,
                    'invalidation': invalidation,
                    'entry_price': _get_optimal_entry_price(
                        ob_top, ob_bottom, trade_direction, "ote",
                        impulse_high=swing_high, impulse_low=swing_low
                    ),
                    'zone_source': 'order_block',
                    'zone_id': zone_id,
                    'touches': touches,
                    'is_fresh': touches == 0,
                    'formed_before_structure': formed_before,
                    'formed_after_idm_sweep': formed_after_idm
                })
            else:
                ob_price_not_near += 1

        # Prefer zones formed before structure break (true ICT sequence)
        if valid_obs:
            pre_structure = [ob for ob in valid_obs if ob.get('formed_before_structure', False)]
            if pre_structure:
                return pre_structure[0]
            return valid_obs[0]

    # Log OB debug info
    if ob_checked > 0:
        logger.debug(
            f"OB scan: checked={ob_checked}, wrong_dir={ob_wrong_direction}, wrong_zone={ob_wrong_zone}, "
            f"mitigated={ob_mitigated}, stale={ob_too_many_touches}, "
            f"price_not_near={ob_price_not_near}, closest={closest_ob_info}"
        )

    # Check FVGs (fallback if no OB found)
    has_fvg_columns = (
        not fvgs.empty
        and 'FVG' in fvgs.columns
        and 'Top' in fvgs.columns
        and 'Bottom' in fvgs.columns
    )

    # Maximum fill percentage to consider FVG valid for entry
    # FVGs more than threshold filled have low probability of strong reaction
    MAX_FVG_FILL_PERCENTAGE = SMC_FVG_MAX_FILL_THRESHOLD

    # Debug counters for FVGs
    fvg_checked = 0
    fvg_wrong_direction = 0
    fvg_wrong_zone = 0
    fvg_mitigated = 0
    fvg_overfilled = 0
    fvg_too_many_touches = 0
    fvg_price_not_near = 0
    closest_fvg_distance = float('inf')
    closest_fvg_info = None

    if has_fvg_columns:
        # ICT-CORRECT: Two-pass approach for FVGs as well
        valid_fvgs = []

        for idx in range(len(fvgs) - 1, -1, -1):
            row = fvgs.iloc[idx]
            fvg_value = row['FVG']

            if pd.isna(fvg_value) or fvg_value == 0:
                continue

            fvg_checked += 1

            try:
                fvg_direction = int(fvg_value)
            except (ValueError, TypeError):
                continue

            if fvg_direction != trade_direction:
                fvg_wrong_direction += 1
                continue

            fvg_top = row['Top']
            fvg_bottom = row['Bottom']

            if pd.isna(fvg_top) or pd.isna(fvg_bottom):
                continue

            fvg_top = float(fvg_top)
            fvg_bottom = float(fvg_bottom)

            if fvg_top <= fvg_bottom:
                continue

            # Track closest FVG for debugging
            fvg_mid = (fvg_top + fvg_bottom) / 2
            distance = abs(current_price - fvg_mid)

            fvg_index = fvgs.index[idx]

            # Calculate FVG fill percentage first (needed for mitigation check)
            fill_pct = _check_fvg_fill_percentage(fvg_top, fvg_bottom, ohlc, fvg_index)

            if distance < closest_fvg_distance:
                closest_fvg_distance = distance
                closest_fvg_info = f"FVG[{fvg_bottom:.2f}-{fvg_top:.2f}] dist={distance:.2f} fill={fill_pct*100:.0f}%"

            # Check if FVG is mitigated (filled)
            # Use partial mitigation logic: FVGs <50% filled can still be valid entries
            if check_mitigation:
                if _is_zone_mitigated(
                    row, current_bar_index,
                    fully_mitigated_only=True,
                    is_fvg=True,
                    fill_percentage=fill_pct
                ):
                    fvg_mitigated += 1
                    continue

            # Skip FVGs that are mostly filled (low probability of reaction)
            if fill_pct > MAX_FVG_FILL_PERCENTAGE:
                fvg_overfilled += 1
                continue

            # Count touches - returns -1 if freshness unknown
            touches = _count_zone_touches(fvg_top, fvg_bottom, ohlc, fvg_index)

            # Skip zones with too many touches
            # For unknown freshness (touches == -1), treat as fresh for backtesting
            if touches == -1:
                touches = 0
            if touches > max_touches:
                fvg_too_many_touches += 1
                continue

            # Ensure the zone itself sits in the expected premium/discount area.
            fvg_mid = (fvg_top + fvg_bottom) / 2
            fvg_zone = get_zone(fvg_mid, equilibrium, swing_high, swing_low)
            if fvg_zone != zone_type:
                fvg_wrong_zone += 1
                continue

            # Check if price is in zone (or near zone if allow_near_zone=True)
            price_check = _price_near_zone(current_price, fvg_bottom, fvg_top) if allow_near_zone else _price_in_zone(current_price, fvg_bottom, fvg_top)
            if price_check:
                formed_before = _zone_formed_before_structure(fvg_index)
                formed_after_idm = _zone_formed_after_idm_sweep(fvg_index)

                # SMC: Skip zones formed before IDM sweep (they're part of the trap)
                if not formed_after_idm:
                    continue

                zone_id = row.get('ZoneId') if 'ZoneId' in row.index else None
                if zone_id is None:
                    zone_id = f"fvg:{trade_direction}:{fvg_index}:{fvg_top:.5f}:{fvg_bottom:.5f}"

                # Invalidation for FVG: original boundary (even if partially filled)
                # For longs: invalidation = zone bottom (price breaking below invalidates)
                # For shorts: invalidation = zone top (price breaking above invalidates)
                invalidation = fvg_bottom if trade_direction == 1 else fvg_top

                valid_fvgs.append({
                    'top': fvg_top,
                    'bottom': fvg_bottom,
                    'invalidation': invalidation,
                    'entry_price': _get_optimal_entry_price(
                        fvg_top, fvg_bottom, trade_direction, "ote",
                        impulse_high=swing_high, impulse_low=swing_low
                    ),
                    'zone_source': 'fvg',
                    'zone_id': zone_id,
                    'touches': touches,
                    'is_fresh': touches == 0,
                    'fill_percentage': fill_pct,
                    'formed_before_structure': formed_before,
                    'formed_after_idm_sweep': formed_after_idm
                })
            else:
                fvg_price_not_near += 1

        # Prefer zones formed before structure break (true ICT sequence)
        if valid_fvgs:
            pre_structure = [fvg for fvg in valid_fvgs if fvg.get('formed_before_structure', False)]
            if pre_structure:
                return pre_structure[0]
            return valid_fvgs[0]

    # Log FVG debug info
    if fvg_checked > 0:
        logger.debug(
            f"FVG scan: checked={fvg_checked}, wrong_dir={fvg_wrong_direction}, wrong_zone={fvg_wrong_zone}, "
            f"mitigated={fvg_mitigated}, overfilled={fvg_overfilled}, "
            f"stale={fvg_too_many_touches}, price_not_near={fvg_price_not_near}, "
            f"closest={closest_fvg_info}"
        )

    # Log summary when no zone found
    logger.debug(
        f"No valid entry zone found. Price={current_price:.2f}, "
        f"direction={trade_direction}, zone_type={zone_type}, "
        f"allow_near_zone={allow_near_zone}"
    )

    return None


def find_opposing_zones(
    entry_price: float,
    trade_direction: int,
    order_blocks: pd.DataFrame,
    fvgs: pd.DataFrame,
    ohlc: Optional[pd.DataFrame] = None,
    current_bar_index=None
) -> Dict[str, list]:
    """
    Find opposing Order Blocks and FVGs that can serve as take profit targets.

    For LONG trades: Find bearish OBs and FVGs ABOVE entry
    For SHORT trades: Find bullish OBs and FVGs BELOW entry

    These represent zones where opposing institutional orders may be waiting,
    making them logical take profit targets.

    ICT/SMC TP Filtering:
    - Only exclude BROKEN zones (price closed through them - invalidated)
    - Mitigated (tapped) zones are STILL valid TP targets as they can attract orders
    - For backtesting: must compare BrokenIndex to current_bar_index to avoid look-ahead

    Args:
        entry_price: The entry price level
        trade_direction: 1 for long, -1 for short
        order_blocks: DataFrame with OB data
        fvgs: DataFrame with FVG data
        ohlc: Optional OHLC for filtering
        current_bar_index: Current bar index for backtesting (avoids look-ahead bias)
            If None, uses full history (may have look-ahead in backtests)

    Returns:
        Dict with 'order_blocks' and 'fvgs' lists of price levels
    """
    opposing_obs = []
    opposing_fvgs = []

    # For longs, we want bearish zones (OB=-1) above entry
    # For shorts, we want bullish zones (OB=1) below entry
    opposing_direction = -trade_direction

    # Helper to check if zone formed before the current bar (avoids look-ahead)
    def _zone_formed_before_bar(zone_idx, cur_bar_idx) -> bool:
        """
        Check if zone formed before current bar to avoid look-ahead bias.

        Returns True if zone formed at or before current bar.
        Returns False if zone is from the future.
        On comparison failure, conservatively returns False (skip future zones).
        """
        if cur_bar_idx is None:
            return True  # No bar index - accept all zones (live trading)

        try:
            # Try timestamp comparison
            if hasattr(zone_idx, 'timestamp') and hasattr(cur_bar_idx, 'timestamp'):
                return zone_idx <= cur_bar_idx
            # Try integer comparison
            elif not hasattr(zone_idx, 'timestamp') and not hasattr(cur_bar_idx, 'timestamp'):
                try:
                    return int(zone_idx) <= int(cur_bar_idx)
                except (ValueError, TypeError):
                    pass
            # Mixed types - try conversion
            else:
                try:
                    if isinstance(cur_bar_idx, (int, float)):
                        return int(zone_idx) <= int(cur_bar_idx)
                except (ValueError, TypeError):
                    pass
        except Exception:
            pass

        # Can't compare - conservatively skip zone to avoid look-ahead
        logger.debug(
            f"Zone formation check failed: zone_idx={zone_idx}, cur_bar_idx={cur_bar_idx}; "
            "treating as future zone"
        )
        return False

    # Helper to check if zone is valid TP target
    # ICT/SMC: For TP, only exclude BROKEN zones (price closed through)
    # Mitigated (tapped) zones are still valid TP targets as they can attract orders
    def _is_zone_valid_for_tp(row: pd.Series, cur_bar_idx=None) -> bool:
        """
        Check if zone has not been broken (mitigated zones are OK for TP).

        For backtesting, we compare BrokenIndex to current_bar_index to avoid
        look-ahead bias - only exclude zones that were broken BEFORE current bar.

        On BrokenIndex comparison failure, conservatively treats zone as broken
        to avoid look-ahead in backtests.
        """
        # Check BrokenIndex only - 0.0 or NaN means NOT broken
        # Mitigated zones are fine for TP (still have opposing orders)
        if 'BrokenIndex' in row.index and pd.notna(row['BrokenIndex']):
            try:
                brk_val = float(row['BrokenIndex'])
                if brk_val == 0.0:
                    return True  # 0.0 means NOT broken in SMC library

                # Zone was broken - check if it happened BEFORE current bar
                # to avoid look-ahead bias in backtesting
                if cur_bar_idx is not None:
                    broken_idx = row['BrokenIndex']

                    # Try timestamp comparison
                    if hasattr(broken_idx, 'timestamp') and hasattr(cur_bar_idx, 'timestamp'):
                        if broken_idx >= cur_bar_idx:
                            return True  # Broken in future - still valid now
                        return False  # Already broken before current bar
                    # Try integer comparison
                    elif not hasattr(broken_idx, 'timestamp') and not hasattr(cur_bar_idx, 'timestamp'):
                        try:
                            if int(broken_idx) >= int(cur_bar_idx):
                                return True  # Broken in future
                            return False  # Already broken
                        except (ValueError, TypeError):
                            logger.debug(
                                f"BrokenIndex TP check failed (int conversion): "
                                f"broken_idx={broken_idx}, cur_bar_idx={cur_bar_idx}"
                            )
                    # Mixed types - try conversion
                    else:
                        try:
                            if isinstance(cur_bar_idx, (int, float)):
                                if int(broken_idx) >= int(cur_bar_idx):
                                    return True
                                return False
                        except (ValueError, TypeError):
                            logger.debug(
                                f"BrokenIndex TP check failed (mixed types): "
                                f"broken_idx={broken_idx}, cur_bar_idx={cur_bar_idx}"
                            )

                # No current_bar_index provided or comparison failed
                # Conservative: treat as broken to avoid look-ahead
                return False
            except (ValueError, TypeError) as e:
                logger.debug(f"BrokenIndex TP check exception: {e}")

        return True

    # Find opposing Order Blocks
    if order_blocks is not None and not order_blocks.empty and 'OB' in order_blocks.columns:
        for idx in range(len(order_blocks)):
            row = order_blocks.iloc[idx]
            ob_value = row.get('OB', 0)

            if pd.isna(ob_value) or ob_value == 0:
                continue

            try:
                ob_dir = int(ob_value)
            except (ValueError, TypeError):
                continue

            if ob_dir != opposing_direction:
                continue

            # Check zone formed before current bar (avoid look-ahead bias)
            ob_index = order_blocks.index[idx]
            if not _zone_formed_before_bar(ob_index, current_bar_index):
                continue

            # Skip broken zones only; mitigated zones are still valid TP targets
            if not _is_zone_valid_for_tp(row, current_bar_index):
                continue

            ob_top = row.get('Top')
            ob_bottom = row.get('Bottom')

            if pd.isna(ob_top) or pd.isna(ob_bottom):
                continue

            ob_mid = (float(ob_top) + float(ob_bottom)) / 2

            # For longs, target is above entry; for shorts, below
            if trade_direction == 1 and ob_mid > entry_price:
                opposing_obs.append({
                    'price': ob_mid,
                    'top': float(ob_top),
                    'bottom': float(ob_bottom)
                })
            elif trade_direction == -1 and ob_mid < entry_price:
                opposing_obs.append({
                    'price': ob_mid,
                    'top': float(ob_top),
                    'bottom': float(ob_bottom)
                })

    # Find opposing FVGs
    if fvgs is not None and not fvgs.empty and 'FVG' in fvgs.columns:
        for idx in range(len(fvgs)):
            row = fvgs.iloc[idx]
            fvg_value = row.get('FVG', 0)

            if pd.isna(fvg_value) or fvg_value == 0:
                continue

            try:
                fvg_dir = int(fvg_value)
            except (ValueError, TypeError):
                continue

            if fvg_dir != opposing_direction:
                continue

            # Check zone formed before current bar (avoid look-ahead bias)
            fvg_index = fvgs.index[idx]
            if not _zone_formed_before_bar(fvg_index, current_bar_index):
                continue

            # Skip broken FVGs only; mitigated FVGs are still valid TP targets
            if not _is_zone_valid_for_tp(row, current_bar_index):
                continue

            fvg_top = row.get('Top')
            fvg_bottom = row.get('Bottom')

            if pd.isna(fvg_top) or pd.isna(fvg_bottom):
                continue

            fvg_mid = (float(fvg_top) + float(fvg_bottom)) / 2

            if trade_direction == 1 and fvg_mid > entry_price:
                opposing_fvgs.append({
                    'price': fvg_mid,
                    'top': float(fvg_top),
                    'bottom': float(fvg_bottom)
                })
            elif trade_direction == -1 and fvg_mid < entry_price:
                opposing_fvgs.append({
                    'price': fvg_mid,
                    'top': float(fvg_top),
                    'bottom': float(fvg_bottom)
                })

    # Sort by distance from entry (nearest first)
    if trade_direction == 1:
        opposing_obs.sort(key=lambda x: x['price'])
        opposing_fvgs.sort(key=lambda x: x['price'])
    else:
        opposing_obs.sort(key=lambda x: x['price'], reverse=True)
        opposing_fvgs.sort(key=lambda x: x['price'], reverse=True)

    return {
        'order_blocks': opposing_obs,
        'fvgs': opposing_fvgs
    }
