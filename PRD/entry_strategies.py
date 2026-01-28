"""
Entry Zone Strategy Module - A/B Testing Framework

This module provides multiple entry zone strategies that can be compared
side-by-side. Each strategy produces a scored entry zone with different
criteria, allowing real-world comparison of which approach works best.

STRATEGIES:
1. CLASSIC: Current implementation (OB/FVG proximity + basic filters)
2. OTE_STRICT: Requires price in OTE zone (62-79% fib) with zone confluence [ICT]
3. DISPLACEMENT: Measures displacement strength and zone quality
4. MTF_CONFLUENCE: Multi-timeframe zone alignment
5. SESSION_AWARE: Zone validity based on session and time of day [ICT]
6. LIQUIDITY_SMC: Pure SMC A+ model - Liquidity sweep, displacement, OB/FVG confluence
   - NO ICT concepts (no OTE, no kill zones)
   - Gates: structure_confirmed, displacement_present, zone_unmitigated
   - Weights: liquidity_swept (0.25), ob_fvg_confluence (0.25), freshness (0.20),
              displacement (0.15), htf_alignment (0.15)
7. LIQUIDITY_SMC_STRICT: A+ SMC with REQUIRED gates matching proven sequence:
   - REQUIRED: HTF Bias → Liquidity Sweep → Displacement → Structure Break → Entry Zone
   - GATES: structure_confirmed, displacement_present, liquidity_swept, touches<=2
   - Weights: ob_fvg_confluence (0.40), freshness (0.30), displacement (0.20), htf (0.10)
   - This is the most selective/proven SMC sequence
8. INVERSE_FVG: Close-break entry on opposite-direction FVG (strategy comparison only)

Each signal will include which strategy was used, allowing comparison.
"""

import pandas as pd
import math
import logging
from typing import Optional, Dict, List, Tuple, Literal
from dataclasses import dataclass
from enum import Enum
from datetime import datetime, timezone

from zones import calculate_equilibrium, calculate_ote_zone, is_price_in_ote, get_zone
from config import (
    SMC_ZONE_BUFFER_FACTOR,
    SMC_MIN_BUFFER_PERCENT,
    SMC_FVG_PARTIAL_FILL_THRESHOLD,
    SMC_FVG_MAX_FILL_THRESHOLD,
    INVERSE_FVG_ENABLED,
    INVERSE_FVG_MAX_PER_LEG,
    INVERSE_FVG_REQUIRE_CLOSE_BREAK,
    INVERSE_FVG_ALLOW_MULTI_IF_HTF_OVERLAP,
    INVERSE_FVG_PARTIAL_FILL_THRESHOLD,
    INVERSE_FVG_MAX_FILL_THRESHOLD,
    get_current_session,
    get_current_kill_zone,
    MARKET_SESSIONS,
    ICT_KILL_ZONES,
    CONFLUENCE,
)

logger = logging.getLogger(__name__)


class EntryStrategy(Enum):
    """Available entry zone strategies for A/B testing."""
    CLASSIC = "classic"           # Current implementation
    OTE_STRICT = "ote_strict"     # OTE zone + OB/FVG confluence (ICT)
    DISPLACEMENT = "displacement" # Displacement strength scoring
    MTF_CONFLUENCE = "mtf"        # Multi-timeframe zone alignment
    SESSION_AWARE = "session"     # Session-based validity (ICT)
    LIQUIDITY_SMC = "liquidity_smc"  # Pure SMC A+ model (no ICT concepts)
    LIQUIDITY_SMC_STRICT = "liquidity_smc_strict"  # A+ SMC with REQUIRED liquidity sweep gate
    INVERSE_FVG = "inverse_fvg"   # Close-break entry on opposite-direction FVG


@dataclass
class ScoredEntryZone:
    """Entry zone with quality scoring for comparison."""
    top: float
    bottom: float
    entry_price: float
    zone_source: str  # 'order_block' or 'fvg'
    strategy: EntryStrategy
    
    # Quality metrics (0.0 to 1.0)
    quality_score: float  # Overall quality (weighted combination)
    freshness_score: float  # How fresh the zone is (fewer touches = better)
    displacement_score: float  # Strength of move that created zone
    ote_alignment_score: float  # How well zone aligns with OTE (ICT concept)
    mtf_alignment_score: float  # Multi-timeframe confluence
    session_score: float  # Session quality for this entry (ICT concept)
    
    # Additional metadata
    touches: int
    fill_percentage: float
    formed_before_structure: bool
    
    # Scoring breakdown for analysis
    score_breakdown: Dict[str, float]
    zone_id: Optional[str] = None
    
    # Invalidation level for SL placement (distal edge of zone)
    # This allows refined entry zones while keeping proper SL at true invalidation
    invalidation: Optional[float] = None
    
    # SMC-specific scores (LIQUIDITY_SMC strategy) - defaults at end
    liquidity_swept_score: float = 0.0  # Whether stops were taken first
    ob_fvg_confluence_score: float = 0.0  # OB overlaps FVG = A+ setup


def _calculate_displacement_strength(
    ohlc: pd.DataFrame,
    zone_index,
    trade_direction: int,
    lookback: int = 5
) -> float:
    """
    Calculate the displacement strength that created a zone.
    
    Strong displacement = zone more likely to be institutional.
    Measures:
    - Size of the move relative to recent ATR
    - Body-to-wick ratio of displacement candles
    - Volume (if available)
    
    Returns score 0.0-1.0 where 1.0 is strongest displacement.
    """
    if ohlc is None or ohlc.empty:
        return 0.5  # Default medium score
    
    try:
        # Find zone position in OHLC
        if zone_index not in ohlc.index:
            return 0.5
        
        zone_pos = ohlc.index.get_loc(zone_index)
        if zone_pos < lookback:
            return 0.5
        
        # Get displacement candles (candles creating the zone)
        displacement_candles = ohlc.iloc[max(0, zone_pos - lookback):zone_pos + 1]
        
        # Calculate ATR for context
        recent_ohlc = ohlc.iloc[max(0, zone_pos - 20):zone_pos]
        if recent_ohlc.empty:
            return 0.5
        
        high_col = 'high' if 'high' in recent_ohlc.columns else 'High'
        low_col = 'low' if 'low' in recent_ohlc.columns else 'Low'
        close_col = 'close' if 'close' in recent_ohlc.columns else 'Close'
        
        tr = recent_ohlc[high_col] - recent_ohlc[low_col]
        atr = tr.mean() if not tr.empty else 0
        
        if atr <= 0:
            return 0.5
        
        # Measure displacement size
        disp_high = displacement_candles[high_col].max()
        disp_low = displacement_candles[low_col].min()
        displacement_size = abs(disp_high - disp_low)
        
        # Score based on ATR multiples (2x ATR = strong, 4x+ = very strong)
        atr_multiple = displacement_size / atr if atr > 0 else 1
        displacement_score = min(1.0, atr_multiple / 4.0)
        
        # Bonus for body-dominant candles (less wick = more conviction)
        body_scores = []
        for _, candle in displacement_candles.iterrows():
            open_col = 'open' if 'open' in candle.index else 'Open'
            body = abs(candle[close_col] - candle[open_col])
            wick = (candle[high_col] - candle[low_col]) - body
            body_ratio = body / (body + wick) if (body + wick) > 0 else 0
            body_scores.append(body_ratio)
        
        avg_body_ratio = sum(body_scores) / len(body_scores) if body_scores else 0.5
        
        # Combined score
        final_score = (displacement_score * 0.7) + (avg_body_ratio * 0.3)
        return min(1.0, max(0.0, final_score))
        
    except Exception as e:
        logger.debug(f"Displacement calculation error: {e}")
        return 0.5


def _calculate_session_score() -> Tuple[float, str]:
    """
    Calculate session quality score for current time.
    
    Returns (score, session_info) where score is 0.0-1.0.
    Kill zones = 1.0, London/NY = 0.8, Asian = 0.5, Off-hours = 0.3
    """
    kill_zone = get_current_kill_zone()
    session = get_current_session()
    
    if kill_zone in ('london_open', 'new_york_open'):
        return 1.0, f"Kill Zone: {kill_zone}"
    elif kill_zone == 'london_close':
        return 0.9, f"Kill Zone: {kill_zone}"
    elif session == 'overlap':
        return 0.85, "London/NY Overlap"
    elif session in ('london', 'new_york'):
        return 0.75, f"Session: {session}"
    elif session == 'asian':
        return 0.5, "Asian Session"
    else:
        return 0.3, "Off-hours"


def _calculate_ote_alignment(
    price: float,
    zone_top: float,
    zone_bottom: float,
    swing_high: float,
    swing_low: float,
    trade_direction: int
) -> float:
    """
    Calculate how well a zone aligns with OTE (Optimal Trade Entry).
    
    OTE is 62-79% retracement of the impulse move.
    Score is 1.0 if zone is perfectly in OTE, decreasing as it deviates.
    """
    ote = calculate_ote_zone(swing_high, swing_low, trade_direction)
    if ote is None:
        return 0.5
    
    ote_top, ote_bottom, ote_optimal = ote
    zone_mid = (zone_top + zone_bottom) / 2
    
    # Check if zone overlaps with OTE
    zone_in_ote = (
        (zone_bottom <= ote_top and zone_top >= ote_bottom) or
        (ote_bottom <= zone_top and ote_top >= zone_bottom)
    )
    
    if not zone_in_ote:
        # Zone doesn't overlap OTE - calculate distance penalty
        if trade_direction == 1:
            # For longs, OTE is below current price
            distance = min(abs(zone_bottom - ote_top), abs(zone_top - ote_bottom))
        else:
            distance = min(abs(zone_bottom - ote_top), abs(zone_top - ote_bottom))
        
        ote_range = abs(ote_top - ote_bottom)
        if ote_range > 0:
            distance_ratio = distance / ote_range
            return max(0.0, 1.0 - (distance_ratio * 0.5))
        return 0.3
    
    # Zone overlaps OTE - score based on how centered it is
    if ote_bottom <= zone_mid <= ote_top:
        # Zone mid is inside OTE - excellent
        # Score higher if closer to optimal (70.5%)
        distance_from_optimal = abs(zone_mid - ote_optimal)
        ote_half_range = abs(ote_top - ote_bottom) / 2
        if ote_half_range > 0:
            return max(0.7, 1.0 - (distance_from_optimal / ote_half_range) * 0.3)
        return 0.9
    else:
        # Zone overlaps but mid is outside - good but not perfect
        return 0.7


def _calculate_freshness_score(touches: int, max_touches: int = 6) -> float:
    """
    Calculate freshness score based on touch count.
    
    0 touches = 1.0 (fresh)
    max_touches = 0.0 (stale)
    """
    if touches < 0:  # Unknown
        return 0.5
    if touches == 0:
        return 1.0
    if touches >= max_touches:
        return 0.0
    return 1.0 - (touches / max_touches)


def _calculate_mtf_alignment(
    zone_top: float,
    zone_bottom: float,
    htf_order_blocks: Optional[pd.DataFrame],
    htf_fvgs: Optional[pd.DataFrame],
    trade_direction: int
) -> float:
    """
    Check if the entry zone aligns with HTF zones.
    
    When LTF zone is inside or near HTF zone = high probability.
    Returns 0.0-1.0 where 1.0 is perfect alignment.
    """
    zone_mid = (zone_top + zone_bottom) / 2
    zone_range = abs(zone_top - zone_bottom)
    buffer = zone_range * 2  # Allow 2x zone range for proximity
    
    alignment_found = False
    best_alignment = 0.0
    
    # Check HTF Order Blocks
    if htf_order_blocks is not None and not htf_order_blocks.empty:
        if all(col in htf_order_blocks.columns for col in ['Top', 'Bottom', 'OB']):
            for _, row in htf_order_blocks.iterrows():
                ob_val = row.get('OB', 0)
                if pd.isna(ob_val) or ob_val == 0:
                    continue
                
                try:
                    ob_dir = int(ob_val)
                except (ValueError, TypeError):
                    continue
                
                if ob_dir != trade_direction:
                    continue
                
                htf_top = float(row['Top'])
                htf_bottom = float(row['Bottom'])
                
                # Check overlap
                if zone_bottom - buffer <= htf_top and zone_top + buffer >= htf_bottom:
                    # Calculate overlap quality
                    overlap_top = min(zone_top, htf_top)
                    overlap_bottom = max(zone_bottom, htf_bottom)
                    
                    if overlap_top >= overlap_bottom:
                        overlap_size = overlap_top - overlap_bottom
                        overlap_ratio = overlap_size / zone_range if zone_range > 0 else 0
                        alignment = min(1.0, 0.5 + overlap_ratio * 0.5)
                        best_alignment = max(best_alignment, alignment)
                        alignment_found = True
    
    # Check HTF FVGs
    if htf_fvgs is not None and not htf_fvgs.empty:
        if all(col in htf_fvgs.columns for col in ['Top', 'Bottom', 'FVG']):
            for _, row in htf_fvgs.iterrows():
                fvg_val = row.get('FVG', 0)
                if pd.isna(fvg_val) or fvg_val == 0:
                    continue
                
                try:
                    fvg_dir = int(fvg_val)
                except (ValueError, TypeError):
                    continue
                
                if fvg_dir != trade_direction:
                    continue
                
                htf_top = float(row['Top'])
                htf_bottom = float(row['Bottom'])
                
                if zone_bottom - buffer <= htf_top and zone_top + buffer >= htf_bottom:
                    overlap_top = min(zone_top, htf_top)
                    overlap_bottom = max(zone_bottom, htf_bottom)
                    
                    if overlap_top >= overlap_bottom:
                        overlap_size = overlap_top - overlap_bottom
                        overlap_ratio = overlap_size / zone_range if zone_range > 0 else 0
                        alignment = min(1.0, 0.5 + overlap_ratio * 0.5)
                        best_alignment = max(best_alignment, alignment)
                        alignment_found = True
    
    if alignment_found:
        return best_alignment
    return 0.3  # Base score when no HTF confluence


def _check_ob_fvg_confluence(
    zone_top: float,
    zone_bottom: float,
    zone_source: str,
    order_blocks: Optional[pd.DataFrame],
    fvgs: Optional[pd.DataFrame],
    trade_direction: int
) -> float:
    """
    Check if an Order Block overlaps with an FVG (A+ SMC setup).
    
    Pure SMC concept: When an OB and FVG overlap, this indicates
    strong institutional activity - the imbalance (FVG) was created
    from the order block zone. This is the highest probability setup.
    
    Returns:
        1.0 if OB+FVG confluence exists
        0.5 if zone is standalone OB or FVG (valid but not A+)
        0.0 if no valid zone
    """
    if zone_source == 'order_block':
        # Check if there's an FVG overlapping this OB
        if fvgs is None or fvgs.empty:
            return 0.5  # Valid OB, no FVG confluence
        
        if not all(col in fvgs.columns for col in ['Top', 'Bottom', 'FVG']):
            return 0.5
        
        for _, row in fvgs.iterrows():
            fvg_val = row.get('FVG', 0)
            if pd.isna(fvg_val) or fvg_val == 0:
                continue
            
            try:
                fvg_dir = int(fvg_val)
            except (ValueError, TypeError):
                continue
            
            if fvg_dir != trade_direction:
                continue
            
            fvg_top = float(row['Top'])
            fvg_bottom = float(row['Bottom'])
            
            # Check for overlap
            if zone_bottom <= fvg_top and zone_top >= fvg_bottom:
                return 1.0  # A+ setup: OB + FVG confluence
        
        return 0.5  # Valid OB, no FVG overlap
    
    elif zone_source == 'fvg':
        # Check if there's an OB overlapping this FVG
        if order_blocks is None or order_blocks.empty:
            return 0.5  # Valid FVG, no OB confluence
        
        if not all(col in order_blocks.columns for col in ['Top', 'Bottom', 'OB']):
            return 0.5
        
        for _, row in order_blocks.iterrows():
            ob_val = row.get('OB', 0)
            if pd.isna(ob_val) or ob_val == 0:
                continue
            
            try:
                ob_dir = int(ob_val)
            except (ValueError, TypeError):
                continue
            
            if ob_dir != trade_direction:
                continue
            
            ob_top = float(row['Top'])
            ob_bottom = float(row['Bottom'])
            
            # Check for overlap
            if zone_bottom <= ob_top and zone_top >= ob_bottom:
                return 1.0  # A+ setup: FVG + OB confluence
        
        return 0.5  # Valid FVG, no OB overlap
    
    return 0.0


def _check_liquidity_swept(
    liquidity: Optional[pd.DataFrame],
    trade_direction: int,
    structure_bar_index,
    ohlc: Optional[pd.DataFrame] = None,
    recency_window: int = 20
) -> Tuple[float, bool]:
    """
    Check if liquidity was swept before the current setup.
    
    Pure SMC A+ Model Step 1: INDUCEMENT
    - For LONG trades: Sell-side liquidity (-1) must be swept
    - For SHORT trades: Buy-side liquidity (+1) must be swept
    
    The sweep should occur BEFORE the structure break (proper SMC sequence).
    
    Returns:
        Tuple of (score, has_sweep)
        score: 1.0 if swept with proper sequence, 0.5 if swept but uncertain sequence, 0.0 if not swept
        has_sweep: Boolean for easy filtering
    """
    if liquidity is None or liquidity.empty or 'Swept' not in liquidity.columns:
        return 0.0, False
    
    try:
        recent_liquidity = liquidity.tail(recency_window)
        
        # Find swept liquidity
        swept_mask = pd.notna(recent_liquidity['Swept']) & (recent_liquidity['Swept'] == 1)
        swept_liquidity = recent_liquidity[swept_mask]
        
        if swept_liquidity.empty:
            return 0.0, False
        
        # Find direction column
        direction_col = None
        if 'Liquidity' in swept_liquidity.columns:
            direction_col = 'Liquidity'
        elif 'Direction' in swept_liquidity.columns:
            direction_col = 'Direction'
        
        if direction_col is None:
            return 0.0, False
        
        # For LONG: we want sell-side liquidity (-1) swept
        # For SHORT: we want buy-side liquidity (+1) swept
        opposite_direction = -trade_direction
        valid_sweeps = swept_liquidity[
            pd.notna(swept_liquidity[direction_col]) &
            (swept_liquidity[direction_col] == opposite_direction)
        ]
        
        if valid_sweeps.empty:
            return 0.0, False
        
        # Get the most recent valid sweep
        latest_sweep_idx = valid_sweeps.index[-1]
        
        # Validate sequence: sweep should occur BEFORE structure break
        if structure_bar_index is not None and ohlc is not None and not ohlc.empty:
            try:
                ohlc_index_list = ohlc.index.tolist()
                
                sweep_bar = None
                structure_bar = None
                
                if latest_sweep_idx in ohlc_index_list:
                    sweep_bar = ohlc_index_list.index(latest_sweep_idx)
                if structure_bar_index in ohlc_index_list:
                    structure_bar = ohlc_index_list.index(structure_bar_index)
                
                if sweep_bar is not None and structure_bar is not None:
                    if sweep_bar <= structure_bar:
                        return 1.0, True  # Proper sequence: sweep before structure
                    else:
                        return 0.0, False  # Invalid: sweep after structure
            except (KeyError, TypeError, ValueError):
                pass
        
        # Sweep found but sequence uncertain - still give credit
        return 0.5, True

    except Exception as e:
        logger.debug(f"Liquidity sweep check error: {e}")
        return 0.0, False


def _check_htf_poi_alignment_for_strict(
    htf_order_blocks: Optional[pd.DataFrame],
    htf_fvgs: Optional[pd.DataFrame],
    trade_direction: int,
    entry_price: float,
    tolerance: float = 0.01,
) -> bool:
    """
    Check if LTF entry zone aligns with HTF POI (Point of Interest).

    SMC ENHANCEMENT: For LIQUIDITY_SMC_STRICT strategy, the LTF entry zone
    must sit within a HTF Order Block or FVG. This ensures entries are at
    institutional-level zones, not just random LTF structure.

    Args:
        htf_order_blocks: HTF Order Block DataFrame
        htf_fvgs: HTF FVG DataFrame
        trade_direction: Trade direction (1=LONG, -1=SHORT)
        entry_price: Entry price to check alignment
        tolerance: Price tolerance as percentage (default 1%)

    Returns:
        True if entry price is within a valid HTF POI
    """
    if trade_direction not in (1, -1):
        return False

    buffer = entry_price * tolerance

    # Check HTF Order Blocks
    if htf_order_blocks is not None and not htf_order_blocks.empty and 'OB' in htf_order_blocks.columns:
        has_zone_cols = 'Top' in htf_order_blocks.columns and 'Bottom' in htf_order_blocks.columns

        for _, row in htf_order_blocks.iterrows():
            ob_value = row.get('OB')
            if pd.isna(ob_value) or ob_value == 0:
                continue

            try:
                ob_direction = int(ob_value)
            except (ValueError, TypeError):
                continue

            # Check direction matches trade direction
            if not ((trade_direction == 1 and ob_direction > 0) or (trade_direction == -1 and ob_direction < 0)):
                continue

            # Skip mitigated OBs
            mit_val = row.get('MitigatedIndex')
            if pd.notna(mit_val) and float(mit_val) != 0.0:
                continue

            if has_zone_cols:
                ob_top = row.get('Top')
                ob_bottom = row.get('Bottom')
                if pd.notna(ob_top) and pd.notna(ob_bottom):
                    if ob_bottom - buffer <= entry_price <= ob_top + buffer:
                        logger.debug(f"HTF POI alignment: Entry {entry_price:.5f} in HTF OB [{ob_bottom:.5f}-{ob_top:.5f}]")
                        return True

    # Check HTF FVGs
    if htf_fvgs is not None and not htf_fvgs.empty and 'FVG' in htf_fvgs.columns:
        has_zone_cols = 'Top' in htf_fvgs.columns and 'Bottom' in htf_fvgs.columns

        for _, row in htf_fvgs.iterrows():
            fvg_value = row.get('FVG')
            if pd.isna(fvg_value) or fvg_value == 0:
                continue

            try:
                fvg_direction = int(fvg_value)
            except (ValueError, TypeError):
                continue

            # Check direction matches trade direction
            if not ((trade_direction == 1 and fvg_direction > 0) or (trade_direction == -1 and fvg_direction < 0)):
                continue

            # Skip mitigated FVGs
            mit_val = row.get('MitigatedIndex')
            if pd.notna(mit_val) and float(mit_val) != 0.0:
                continue

            if has_zone_cols:
                fvg_top = row.get('Top')
                fvg_bottom = row.get('Bottom')
                if pd.notna(fvg_top) and pd.notna(fvg_bottom):
                    if fvg_bottom - buffer <= entry_price <= fvg_top + buffer:
                        logger.debug(f"HTF POI alignment: Entry {entry_price:.5f} in HTF FVG [{fvg_bottom:.5f}-{fvg_top:.5f}]")
                        return True

    logger.debug(f"HTF POI alignment: No HTF POI found at entry price {entry_price:.5f}")
    return False


def find_entry_zone_multi_strategy(
    current_price: float,
    order_blocks: pd.DataFrame,
    fvgs: pd.DataFrame,
    zone_type: Literal['premium', 'discount'],
    swing_high: float,
    swing_low: float,
    trade_direction: int,
    ohlc: Optional[pd.DataFrame] = None,
    max_touches: int = 6,
    check_mitigation: bool = True,
    structure_bar_index=None,
    allow_near_zone: bool = True,
    strategies: Optional[List[EntryStrategy]] = None,
    htf_order_blocks: Optional[pd.DataFrame] = None,
    htf_fvgs: Optional[pd.DataFrame] = None,
    impulse_high: Optional[float] = None,
    impulse_low: Optional[float] = None,
    liquidity: Optional[pd.DataFrame] = None,
    structure_confirmed: bool = False,
    displacement_present: bool = False,
    raw_fvgs: Optional[pd.DataFrame] = None,
    ltf_swing_hl: Optional[pd.DataFrame] = None,
    ltf_recency_window: int = 20,
) -> Dict[EntryStrategy, Optional[ScoredEntryZone]]:
    """
    Find entry zones using multiple strategies for A/B comparison.
    
    Returns a dict mapping each strategy to its best scored entry zone.
    This allows sending multiple signals (or one with multi-strategy info)
    for real-world comparison.
    
    Args:
        current_price: Current market price
        order_blocks: LTF Order Block data
        fvgs: LTF FVG data
        zone_type: 'premium' or 'discount'
        swing_high: HTF swing high
        swing_low: HTF swing low
        trade_direction: 1 for long, -1 for short
        ohlc: LTF OHLC data for touch counting
        max_touches: Maximum touches before zone is stale
        check_mitigation: Whether to check zone mitigation
        structure_bar_index: Bar index of structure confirmation
        allow_near_zone: Allow price near zone (not just inside)
        strategies: List of strategies to evaluate (default: all)
        htf_order_blocks: HTF Order Block data for MTF confluence
        htf_fvgs: HTF FVG data for MTF confluence
        impulse_high: Impulse leg high for OTE calculation (ICT)
        impulse_low: Impulse leg low for OTE calculation (ICT)
        liquidity: LTF Liquidity data for LIQUIDITY_SMC strategy
        structure_confirmed: Whether BOS/CHoCH was confirmed (LIQUIDITY_SMC gate)
        displacement_present: Whether displacement was detected (LIQUIDITY_SMC gate)
        raw_fvgs: Raw LTF FVG data for inverse FVG strategy (unfiltered)
        ltf_swing_hl: LTF swing highs/lows for inverse FVG leg filtering
        ltf_recency_window: Lookback window for inverse FVG scanning
    
    Returns:
        Dict mapping each strategy to its scored entry zone (or None)
    """
    if strategies is None:
        strategies = list(EntryStrategy)
    
    results: Dict[EntryStrategy, Optional[ScoredEntryZone]] = {s: None for s in strategies}
    
    # Use impulse leg for OTE if provided, otherwise fall back to swing range
    ote_high = impulse_high if impulse_high is not None else swing_high
    ote_low = impulse_low if impulse_low is not None else swing_low
    
    # Collect all valid zones first
    all_zones = _collect_valid_zones(
        current_price, order_blocks, fvgs, zone_type,
        swing_high, swing_low, trade_direction, ohlc,
        max_touches, check_mitigation, structure_bar_index, allow_near_zone
    )

    inverse_zones: List[Dict] = []
    if EntryStrategy.INVERSE_FVG in strategies:
        inverse_zones = _collect_inverse_fvg_zones(
            current_price=current_price,
            ohlc=ohlc,
            raw_fvgs=raw_fvgs if raw_fvgs is not None else fvgs,
            swing_hl=ltf_swing_hl,
            swing_high=swing_high,
            swing_low=swing_low,
            trade_direction=trade_direction,
            zone_type=zone_type,
            structure_bar_index=structure_bar_index,
            htf_fvgs=htf_fvgs,
            recency_window=ltf_recency_window,
        )
    
    if not all_zones and not inverse_zones:
        return results
    
    # Session info (same for all strategies)
    session_score, session_info = _calculate_session_score()
    
    base_strategies = [s for s in strategies if s != EntryStrategy.INVERSE_FVG]

    # Score each zone for each strategy
    for zone in all_zones:
        # Calculate common scores
        freshness_score = _calculate_freshness_score(zone['touches'], max_touches)
        displacement_score = _calculate_displacement_strength(
            ohlc, zone.get('index'), trade_direction
        )
        ote_alignment = _calculate_ote_alignment(
            current_price, zone['top'], zone['bottom'],
            ote_high, ote_low, trade_direction
        )
        mtf_alignment = _calculate_mtf_alignment(
            zone['top'], zone['bottom'],
            htf_order_blocks, htf_fvgs, trade_direction
        )
        
        # Strategy-specific scoring
        for strategy in base_strategies:
            score_breakdown = {}
            
            if strategy == EntryStrategy.CLASSIC:
                # Classic: Freshness + basic checks (current behavior)
                weights = {
                    'freshness': 0.4, 'displacement': 0.2,
                    'ote': 0.2, 'mtf': 0.1, 'session': 0.1
                }
            
            elif strategy == EntryStrategy.OTE_STRICT:
                # OTE Strict: Heavy weight on OTE alignment
                # Reject zones that don't align with OTE
                if ote_alignment < 0.6:
                    continue
                weights = {
                    'freshness': 0.2, 'displacement': 0.2,
                    'ote': 0.5, 'mtf': 0.05, 'session': 0.05
                }
            
            elif strategy == EntryStrategy.DISPLACEMENT:
                # Displacement: Focus on impulse strength
                if displacement_score < 0.4:
                    continue
                weights = {
                    'freshness': 0.15, 'displacement': 0.5,
                    'ote': 0.15, 'mtf': 0.1, 'session': 0.1
                }
            
            elif strategy == EntryStrategy.MTF_CONFLUENCE:
                # MTF: Require HTF alignment
                if mtf_alignment < 0.5:
                    continue
                weights = {
                    'freshness': 0.15, 'displacement': 0.15,
                    'ote': 0.15, 'mtf': 0.45, 'session': 0.1
                }
            
            elif strategy == EntryStrategy.SESSION_AWARE:
                # Session: Weight heavily toward kill zones (ICT concept)
                if session_score < 0.5:
                    continue
                weights = {
                    'freshness': 0.2, 'displacement': 0.15,
                    'ote': 0.15, 'mtf': 0.1, 'session': 0.4
                }
                liquidity_swept_score = 0.0
                ob_fvg_confluence_score = 0.0
            
            elif strategy == EntryStrategy.LIQUIDITY_SMC:
                # PURE SMC A+ MODEL (no ICT concepts)
                # Gates: structure_confirmed, displacement_present, zone_unmitigated
                if not structure_confirmed:
                    continue
                if not displacement_present:
                    continue
                # Zone mitigation already checked in _collect_valid_zones
                
                # Prefer fresh zones (0-2 touches)
                smc_freshness_max = 3  # Stricter than other strategies
                if zone['touches'] > smc_freshness_max:
                    continue
                
                # Calculate SMC-specific scores
                liquidity_swept_score, has_sweep = _check_liquidity_swept(
                    liquidity, trade_direction, structure_bar_index, ohlc
                )
                
                ob_fvg_confluence_score = _check_ob_fvg_confluence(
                    zone['top'], zone['bottom'], zone['zone_source'],
                    order_blocks, fvgs, trade_direction
                )
                
                # Pure SMC weights (NO OTE, NO session/kill zone)
                # Based on A+ model research:
                # 1. Liquidity swept (inducement) - 0.25
                # 2. OB+FVG confluence - 0.25
                # 3. Zone freshness - 0.20
                # 4. Displacement strength - 0.15
                # 5. HTF alignment - 0.15
                weights = {
                    'liquidity_swept': 0.25,
                    'ob_fvg_confluence': 0.25,
                    'freshness': 0.20,
                    'displacement': 0.15,
                    'htf_alignment': 0.15,
                    # Excluded ICT concepts
                    'ote': 0.0,
                    'session': 0.0,
                }
                
                # Calculate weighted score with SMC-specific factors
                quality_score = (
                    liquidity_swept_score * weights['liquidity_swept'] +
                    ob_fvg_confluence_score * weights['ob_fvg_confluence'] +
                    freshness_score * weights['freshness'] +
                    displacement_score * weights['displacement'] +
                    mtf_alignment * weights['htf_alignment']
                )
                
                score_breakdown = {
                    'liquidity_swept': liquidity_swept_score,
                    'ob_fvg_confluence': ob_fvg_confluence_score,
                    'freshness': freshness_score,
                    'displacement': displacement_score,
                    'htf_alignment': mtf_alignment,
                    'ote_alignment': 0.0,  # Not used in pure SMC
                    'session': 0.0,  # Not used in pure SMC
                    'weights': weights,
                    'smc_gates': {
                        'structure_confirmed': structure_confirmed,
                        'displacement_present': displacement_present,
                        'zone_unmitigated': True,  # Already filtered
                    },
                }
                
                scored_zone = ScoredEntryZone(
                    top=zone['top'],
                    bottom=zone['bottom'],
                    entry_price=zone['entry_price'],
                    zone_source=zone['zone_source'],
                    strategy=strategy,
                    quality_score=quality_score,
                    freshness_score=freshness_score,
                    displacement_score=displacement_score,
                    ote_alignment_score=0.0,  # Not used in pure SMC
                    mtf_alignment_score=mtf_alignment,
                    session_score=0.0,  # Not used in pure SMC
                    liquidity_swept_score=liquidity_swept_score,
                    ob_fvg_confluence_score=ob_fvg_confluence_score,
                    touches=zone['touches'],
                    fill_percentage=zone.get('fill_percentage', 0.0),
                    formed_before_structure=zone.get('formed_before_structure', True),
                    zone_id=zone.get('zone_id'),
                    invalidation=zone.get('invalidation'),
                    score_breakdown=score_breakdown,
                )
                
                # Keep best zone for this strategy
                if results[strategy] is None or quality_score > results[strategy].quality_score:
                    results[strategy] = scored_zone
                continue  # Skip common scoring below
            
            elif strategy == EntryStrategy.LIQUIDITY_SMC_STRICT:
                # A+ SMC STRICT MODEL - Liquidity sweep is REQUIRED (gate, not weight)
                # Matches the proven SMC sequence exactly:
                # 1. HTF Bias (checked in signal_engine)
                # 2. Liquidity Sweep - REQUIRED GATE
                # 3. Displacement - REQUIRED GATE
                # 4. Structure Break - REQUIRED GATE
                # 5. Entry Zone (OB or FVG in displacement leg)
                # 6. OB+FVG confluence = A++ setup
                # 7. HTF POI Alignment - REQUIRED GATE (SMC Enhancement)

                if not structure_confirmed:
                    continue
                if not displacement_present:
                    continue

                # STRICT: Liquidity sweep is REQUIRED
                liquidity_swept_score, has_sweep = _check_liquidity_swept(
                    liquidity, trade_direction, structure_bar_index, ohlc
                )
                if not has_sweep:
                    continue  # GATE: Must have liquidity sweep

                # STRICT: HTF POI Alignment is REQUIRED (SMC Enhancement)
                # LTF entry zone must align with HTF OB or FVG for highest probability
                htf_poi_aligned = False
                if CONFLUENCE.htf_poi_require_for_strict:
                    htf_poi_aligned = _check_htf_poi_alignment_for_strict(
                        htf_order_blocks, htf_fvgs, trade_direction, zone['entry_price']
                    )
                    if not htf_poi_aligned:
                        continue  # GATE: Must have HTF POI alignment
                else:
                    htf_poi_aligned = True  # Skip if not required

                # STRICT: Prefer OB+FVG confluence (A++ setup)
                ob_fvg_confluence_score = _check_ob_fvg_confluence(
                    zone['top'], zone['bottom'], zone['zone_source'],
                    order_blocks, fvgs, trade_direction
                )

                # Very fresh zones only (0-2 touches)
                if zone['touches'] > 2:
                    continue
                
                # Score breakdown (no weights for gated elements)
                quality_score = (
                    ob_fvg_confluence_score * 0.40 +  # A++ confluence
                    freshness_score * 0.30 +          # Zone freshness
                    displacement_score * 0.20 +       # Displacement strength
                    mtf_alignment * 0.10              # HTF alignment
                )
                
                score_breakdown = {
                    'liquidity_swept': liquidity_swept_score,
                    'ob_fvg_confluence': ob_fvg_confluence_score,
                    'freshness': freshness_score,
                    'displacement': displacement_score,
                    'htf_alignment': mtf_alignment,
                    'htf_poi_aligned': 1.0 if htf_poi_aligned else 0.0,
                    'ote_alignment': 0.0,
                    'session': 0.0,
                    'smc_gates': {
                        'structure_confirmed': True,
                        'displacement_present': True,
                        'liquidity_swept': True,  # REQUIRED GATE
                        'htf_poi_aligned': htf_poi_aligned,  # REQUIRED GATE (SMC Enhancement)
                        'zone_unmitigated': True,
                        'max_touches': 2,
                    },
                }
                
                scored_zone = ScoredEntryZone(
                    top=zone['top'],
                    bottom=zone['bottom'],
                    entry_price=zone['entry_price'],
                    zone_source=zone['zone_source'],
                    strategy=strategy,
                    quality_score=quality_score,
                    freshness_score=freshness_score,
                    displacement_score=displacement_score,
                    ote_alignment_score=0.0,
                    mtf_alignment_score=mtf_alignment,
                    session_score=0.0,
                    liquidity_swept_score=liquidity_swept_score,
                    ob_fvg_confluence_score=ob_fvg_confluence_score,
                    touches=zone['touches'],
                    fill_percentage=zone.get('fill_percentage', 0.0),
                    formed_before_structure=zone.get('formed_before_structure', True),
                    zone_id=zone.get('zone_id'),
                    invalidation=zone.get('invalidation'),
                    score_breakdown=score_breakdown,
                )
                
                if results[strategy] is None or quality_score > results[strategy].quality_score:
                    results[strategy] = scored_zone
                continue
            
            else:
                continue
            
            # Calculate weighted score (for non-LIQUIDITY_SMC strategies)
            quality_score = (
                freshness_score * weights['freshness'] +
                displacement_score * weights['displacement'] +
                ote_alignment * weights['ote'] +
                mtf_alignment * weights['mtf'] +
                session_score * weights['session']
            )
            
            score_breakdown = {
                'freshness': freshness_score,
                'displacement': displacement_score,
                'ote_alignment': ote_alignment,
                'mtf_alignment': mtf_alignment,
                'session': session_score,
                'weights': weights,
                'session_info': session_info,
            }
            
            scored_zone = ScoredEntryZone(
                top=zone['top'],
                bottom=zone['bottom'],
                entry_price=zone['entry_price'],
                zone_source=zone['zone_source'],
                strategy=strategy,
                quality_score=quality_score,
                freshness_score=freshness_score,
                displacement_score=displacement_score,
                ote_alignment_score=ote_alignment,
                mtf_alignment_score=mtf_alignment,
                session_score=session_score,
                liquidity_swept_score=0.0,
                ob_fvg_confluence_score=0.0,
                touches=zone['touches'],
                fill_percentage=zone.get('fill_percentage', 0.0),
                formed_before_structure=zone.get('formed_before_structure', True),
                zone_id=zone.get('zone_id'),
                invalidation=zone.get('invalidation'),
                score_breakdown=score_breakdown,
            )
            
            # Keep best zone for this strategy
            if results[strategy] is None or quality_score > results[strategy].quality_score:
                results[strategy] = scored_zone
    
    if inverse_zones and EntryStrategy.INVERSE_FVG in strategies:
        for zone in inverse_zones:
            freshness_score = _calculate_freshness_score(zone['touches'], max_touches)
            displacement_score = _calculate_displacement_strength(
                ohlc, zone.get('index'), trade_direction
            )
            mtf_alignment = _calculate_mtf_alignment(
                zone['top'], zone['bottom'],
                htf_order_blocks, htf_fvgs, trade_direction
            )
            liquidity_swept_score, has_sweep = _check_liquidity_swept(
                liquidity, trade_direction, structure_bar_index, ohlc, recency_window=ltf_recency_window
            )
            has_pd_overlap = _has_htf_pd_overlap(
                zone['top'], zone['bottom'], htf_order_blocks, htf_fvgs, trade_direction
            )
            hierarchy_score, hierarchy_tier = _score_inverse_fvg_hierarchy(has_sweep, has_pd_overlap)

            fill_pct = zone.get('fill_percentage', 0.0)
            if fill_pct is None or pd.isna(fill_pct):
                fill_pct = 0.0
            fill_score = _score_inverse_fvg_fill(float(fill_pct))

            weights = {
                'hierarchy': 0.3,
                'freshness': 0.2,
                'displacement': 0.2,
                'mtf': 0.2,
                'fill': 0.1,
            }
            quality_score = (
                hierarchy_score * weights['hierarchy'] +
                freshness_score * weights['freshness'] +
                displacement_score * weights['displacement'] +
                mtf_alignment * weights['mtf'] +
                fill_score * weights['fill']
            )

            score_breakdown = {
                'hierarchy': hierarchy_score,
                'hierarchy_tier': hierarchy_tier,
                'liquidity_sweep': has_sweep,
                'pd_overlap': has_pd_overlap,
                'fill_score': fill_score,
                'fill_percentage': float(fill_pct),
                'freshness': freshness_score,
                'displacement': displacement_score,
                'mtf_alignment': mtf_alignment,
                'weights': weights,
                'inverse_fvg': {
                    'require_close_break': INVERSE_FVG_REQUIRE_CLOSE_BREAK,
                    'max_per_leg': INVERSE_FVG_MAX_PER_LEG,
                    'partial_fill_threshold': INVERSE_FVG_PARTIAL_FILL_THRESHOLD,
                    'max_fill_threshold': INVERSE_FVG_MAX_FILL_THRESHOLD,
                },
            }

            scored_zone = ScoredEntryZone(
                top=zone['top'],
                bottom=zone['bottom'],
                entry_price=zone['entry_price'],
                zone_source=zone['zone_source'],
                strategy=EntryStrategy.INVERSE_FVG,
                quality_score=quality_score,
                freshness_score=freshness_score,
                displacement_score=displacement_score,
                ote_alignment_score=0.0,
                mtf_alignment_score=mtf_alignment,
                session_score=0.0,
                liquidity_swept_score=liquidity_swept_score,
                ob_fvg_confluence_score=0.0,
                touches=zone['touches'],
                fill_percentage=float(fill_pct),
                formed_before_structure=zone.get('formed_before_structure', True),
                zone_id=zone.get('zone_id'),
                invalidation=zone.get('invalidation'),
                score_breakdown=score_breakdown,
            )

            if results[EntryStrategy.INVERSE_FVG] is None or quality_score > results[EntryStrategy.INVERSE_FVG].quality_score:
                results[EntryStrategy.INVERSE_FVG] = scored_zone

    return results


def _collect_valid_zones(
    current_price: float,
    order_blocks: pd.DataFrame,
    fvgs: pd.DataFrame,
    zone_type: str,
    swing_high: float,
    swing_low: float,
    trade_direction: int,
    ohlc: pd.DataFrame,
    max_touches: int,
    check_mitigation: bool,
    structure_bar_index,
    allow_near_zone: bool
) -> List[Dict]:
    """
    Collect all valid entry zones (common filtering for all strategies).
    Returns list of zone dicts with metadata.
    """
    from entry import (
        _price_in_zone, _price_near_zone, _is_zone_mitigated,
        _count_zone_touches, _check_fvg_fill_percentage,
        _get_optimal_entry_price
    )
    
    zones = []
    
    if order_blocks is None:
        order_blocks = pd.DataFrame()
    if fvgs is None:
        fvgs = pd.DataFrame()
    
    current_bar_index = ohlc.index[-1] if ohlc is not None and not ohlc.empty else 0
    
    # Check if zone formed before structure
    def _zone_formed_before_structure(zone_index) -> bool:
        if structure_bar_index is None:
            return True
        try:
            if hasattr(zone_index, 'timestamp') and hasattr(structure_bar_index, 'timestamp'):
                return zone_index <= structure_bar_index
            return int(zone_index) <= int(structure_bar_index)
        except (TypeError, ValueError):
            return True
    
    # Collect Order Blocks
    if all(col in order_blocks.columns for col in ['Top', 'Bottom', 'OB']):
        for idx in range(len(order_blocks) - 1, -1, -1):
            row = order_blocks.iloc[idx]
            ob_val = row['OB']
            
            if pd.isna(ob_val) or ob_val == 0:
                continue
            
            try:
                ob_dir = int(ob_val)
            except (ValueError, TypeError):
                continue
            
            if ob_dir != trade_direction:
                continue
            
            ob_top = float(row['Top'])
            ob_bottom = float(row['Bottom'])
            
            if ob_top <= ob_bottom:
                continue
            
            ob_index = order_blocks.index[idx]
            zone_id = row.get('ZoneId') if 'ZoneId' in row.index else None
            if zone_id is None:
                zone_id = f"ob:{trade_direction}:{ob_index}:{ob_top:.5f}:{ob_bottom:.5f}"
            
            if check_mitigation and _is_zone_mitigated(row, current_bar_index):
                continue
            
            touches = _count_zone_touches(ob_top, ob_bottom, ohlc, ob_index)
            if touches == -1:
                touches = 0
            if touches > max_touches:
                continue
            
            price_check = (
                _price_near_zone(current_price, ob_bottom, ob_top)
                if allow_near_zone
                else _price_in_zone(current_price, ob_bottom, ob_top)
            )
            
            if price_check:
                # Invalidation for OB: distal edge (wick extreme)
                invalidation = ob_bottom if trade_direction == 1 else ob_top
                
                zones.append({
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
                    'fill_percentage': 0.0,
                    'formed_before_structure': _zone_formed_before_structure(ob_index),
                    'index': ob_index,
                })
    
    # Collect FVGs
    if all(col in fvgs.columns for col in ['Top', 'Bottom', 'FVG']):
        for idx in range(len(fvgs) - 1, -1, -1):
            row = fvgs.iloc[idx]
            fvg_val = row['FVG']
            
            if pd.isna(fvg_val) or fvg_val == 0:
                continue
            
            try:
                fvg_dir = int(fvg_val)
            except (ValueError, TypeError):
                continue
            
            if fvg_dir != trade_direction:
                continue
            
            fvg_top = float(row['Top'])
            fvg_bottom = float(row['Bottom'])
            
            if fvg_top <= fvg_bottom:
                continue
            
            fvg_index = fvgs.index[idx]
            zone_id = row.get('ZoneId') if 'ZoneId' in row.index else None
            if zone_id is None:
                zone_id = f"fvg:{trade_direction}:{fvg_index}:{fvg_top:.5f}:{fvg_bottom:.5f}"
            fill_pct = _check_fvg_fill_percentage(fvg_top, fvg_bottom, ohlc, fvg_index)
            
            if fill_pct > SMC_FVG_MAX_FILL_THRESHOLD:
                continue
            
            if check_mitigation and _is_zone_mitigated(
                row, current_bar_index,
                fully_mitigated_only=True, is_fvg=True, fill_percentage=fill_pct
            ):
                continue
            
            touches = _count_zone_touches(fvg_top, fvg_bottom, ohlc, fvg_index)
            if touches == -1:
                touches = 0
            if touches > max_touches:
                continue
            
            price_check = (
                _price_near_zone(current_price, fvg_bottom, fvg_top)
                if allow_near_zone
                else _price_in_zone(current_price, fvg_bottom, fvg_top)
            )
            
            if price_check:
                # Invalidation for FVG: original boundary (even if partially filled)
                invalidation = fvg_bottom if trade_direction == 1 else fvg_top
                
                zones.append({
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
                    'fill_percentage': fill_pct,
                    'formed_before_structure': _zone_formed_before_structure(fvg_index),
                    'index': fvg_index,
                })
    
    return zones


def _resolve_index_pos(ohlc: pd.DataFrame, idx: Optional[object]) -> Optional[int]:
    if idx is None or ohlc is None or ohlc.empty:
        return None
    if isinstance(idx, int):
        return idx if 0 <= idx < len(ohlc) else None
    try:
        if idx in ohlc.index:
            loc = ohlc.index.get_loc(idx)
            if isinstance(loc, slice):
                return int(loc.start or 0)
            if isinstance(loc, (list, tuple)) and loc:
                return int(loc[0])
            return int(loc)
    except Exception:
        pass
    try:
        if isinstance(ohlc.index, pd.DatetimeIndex):
            ts = pd.Timestamp(idx)
            if ts in ohlc.index:
                loc = ohlc.index.get_loc(ts)
                if isinstance(loc, slice):
                    return int(loc.start or 0)
                return int(loc)
    except Exception:
        pass
    try:
        return int(idx)
    except (TypeError, ValueError):
        return None


def _find_leg_start_pos(
    fvg_pos: Optional[int],
    fvg_direction: int,
    swing_hl: Optional[pd.DataFrame],
    ohlc: pd.DataFrame,
) -> Optional[int]:
    if fvg_pos is None or swing_hl is None or swing_hl.empty or 'HighLow' not in swing_hl.columns:
        return None
    target_swing = 1 if fvg_direction == -1 else -1
    last_pos = None
    for idx, row in swing_hl.iterrows():
        swing_val = row.get('HighLow')
        if pd.isna(swing_val) or swing_val == 0:
            continue
        try:
            swing_val = int(swing_val)
        except (TypeError, ValueError):
            continue
        if swing_val != target_swing:
            continue
        pos = _resolve_index_pos(ohlc, idx)
        if pos is None or pos >= fvg_pos:
            continue
        if last_pos is None or pos > last_pos:
            last_pos = pos
    return last_pos


def _find_leg_end_pos(
    fvg_pos: Optional[int],
    fvg_direction: int,
    swing_hl: Optional[pd.DataFrame],
    ohlc: pd.DataFrame,
) -> Optional[int]:
    if fvg_pos is None or swing_hl is None or swing_hl.empty or 'HighLow' not in swing_hl.columns:
        return None
    target_swing = -1 if fvg_direction == -1 else 1
    next_pos = None
    for idx, row in swing_hl.iterrows():
        swing_val = row.get('HighLow')
        if pd.isna(swing_val) or swing_val == 0:
            continue
        try:
            swing_val = int(swing_val)
        except (TypeError, ValueError):
            continue
        if swing_val != target_swing:
            continue
        pos = _resolve_index_pos(ohlc, idx)
        if pos is None or pos <= fvg_pos:
            continue
        if next_pos is None or pos < next_pos:
            next_pos = pos
    return next_pos


def _count_fvgs_in_leg(
    raw_fvgs: pd.DataFrame,
    ohlc: pd.DataFrame,
    start_pos: Optional[int],
    end_pos: Optional[int],
    direction: int,
) -> Optional[int]:
    if raw_fvgs is None or raw_fvgs.empty or start_pos is None or end_pos is None:
        return None
    count = 0
    for idx, row in raw_fvgs.iterrows():
        fvg_val = row.get('FVG')
        if pd.isna(fvg_val) or fvg_val == 0:
            continue
        try:
            fvg_dir = int(fvg_val)
        except (TypeError, ValueError):
            continue
        if fvg_dir != direction:
            continue
        pos = _resolve_index_pos(ohlc, idx)
        if pos is None:
            continue
        if start_pos <= pos <= end_pos:
            count += 1
    return count


def _has_htf_fvg_overlap(
    fvg_top: float,
    fvg_bottom: float,
    htf_fvgs: Optional[pd.DataFrame],
    direction: int,
) -> bool:
    if htf_fvgs is None or htf_fvgs.empty:
        return False
    if not all(col in htf_fvgs.columns for col in ['Top', 'Bottom', 'FVG']):
        return False
    for _, row in htf_fvgs.iterrows():
        fvg_val = row.get('FVG')
        if pd.isna(fvg_val) or fvg_val == 0:
            continue
        try:
            fvg_dir = int(fvg_val)
        except (TypeError, ValueError):
            continue
        if fvg_dir != direction:
            continue
        htf_top = row.get('Top')
        htf_bottom = row.get('Bottom')
        if pd.isna(htf_top) or pd.isna(htf_bottom):
            continue
        htf_top = float(htf_top)
        htf_bottom = float(htf_bottom)
        if fvg_bottom <= htf_top and fvg_top >= htf_bottom:
            return True
    return False


def _has_htf_ob_overlap(
    zone_top: float,
    zone_bottom: float,
    htf_order_blocks: Optional[pd.DataFrame],
    direction: int,
) -> bool:
    if htf_order_blocks is None or htf_order_blocks.empty:
        return False
    if not all(col in htf_order_blocks.columns for col in ['Top', 'Bottom', 'OB']):
        return False
    for _, row in htf_order_blocks.iterrows():
        ob_val = row.get('OB')
        if pd.isna(ob_val) or ob_val == 0:
            continue
        try:
            ob_dir = int(ob_val)
        except (TypeError, ValueError):
            continue
        if ob_dir != direction:
            continue
        ob_top = row.get('Top')
        ob_bottom = row.get('Bottom')
        if pd.isna(ob_top) or pd.isna(ob_bottom):
            continue
        ob_top = float(ob_top)
        ob_bottom = float(ob_bottom)
        if zone_bottom <= ob_top and zone_top >= ob_bottom:
            return True
    return False


def _has_htf_pd_overlap(
    zone_top: float,
    zone_bottom: float,
    htf_order_blocks: Optional[pd.DataFrame],
    htf_fvgs: Optional[pd.DataFrame],
    direction: int,
) -> bool:
    if _has_htf_fvg_overlap(zone_top, zone_bottom, htf_fvgs, direction):
        return True
    return _has_htf_ob_overlap(zone_top, zone_bottom, htf_order_blocks, direction)


def _score_inverse_fvg_hierarchy(
    has_sweep: bool,
    has_pd_overlap: bool,
) -> Tuple[float, str]:
    if has_sweep and has_pd_overlap:
        return 1.0, "sweep+pd"
    if has_pd_overlap:
        return 0.7, "pd_only"
    if has_sweep:
        return 0.4, "sweep_only"
    return 0.0, "none"


def _score_inverse_fvg_fill(fill_pct: float) -> float:
    if fill_pct <= INVERSE_FVG_PARTIAL_FILL_THRESHOLD:
        return 1.0
    if fill_pct <= INVERSE_FVG_MAX_FILL_THRESHOLD:
        return 0.5
    return 0.0


def _collect_inverse_fvg_zones(
    current_price: float,
    ohlc: pd.DataFrame,
    raw_fvgs: pd.DataFrame,
    swing_hl: Optional[pd.DataFrame],
    swing_high: float,
    swing_low: float,
    trade_direction: int,
    zone_type: str,
    structure_bar_index,
    htf_fvgs: Optional[pd.DataFrame],
    recency_window: int,
) -> List[Dict]:
    from entry import _count_zone_touches, _check_fvg_fill_percentage, _is_zone_mitigated

    zones: List[Dict] = []
    if not INVERSE_FVG_ENABLED:
        return zones
    if trade_direction not in (1, -1):
        return zones
    if ohlc is None or ohlc.empty or raw_fvgs is None or raw_fvgs.empty:
        return zones

    close_col = "close" if "close" in ohlc.columns else ("Close" if "Close" in ohlc.columns else None)
    if close_col is None or len(ohlc) < 2:
        return zones

    try:
        current_close = float(ohlc[close_col].iloc[-1])
        prev_close = float(ohlc[close_col].iloc[-2])
    except (TypeError, ValueError):
        return zones

    current_pos = len(ohlc) - 1
    current_bar_index = ohlc.index[-1]
    lookback_start = max(0, current_pos - max(int(recency_window), 1))

    equilibrium = calculate_equilibrium(swing_high, swing_low)

    for idx in range(len(raw_fvgs) - 1, -1, -1):
        row = raw_fvgs.iloc[idx]
        fvg_val = row.get('FVG')
        if pd.isna(fvg_val) or fvg_val == 0:
            continue
        try:
            fvg_dir = int(fvg_val)
        except (TypeError, ValueError):
            continue

        required_dir = -trade_direction
        if fvg_dir != required_dir:
            continue

        fvg_top = row.get('Top')
        fvg_bottom = row.get('Bottom')
        if pd.isna(fvg_top) or pd.isna(fvg_bottom):
            continue
        try:
            fvg_top = float(fvg_top)
            fvg_bottom = float(fvg_bottom)
        except (TypeError, ValueError):
            continue
        if fvg_top <= fvg_bottom:
            continue

        fvg_index = raw_fvgs.index[idx]
        fvg_pos = _resolve_index_pos(ohlc, fvg_index)
        if fvg_pos is None or fvg_pos >= current_pos:
            continue
        if recency_window > 0 and fvg_pos < lookback_start:
            continue

        if trade_direction == 1:
            if INVERSE_FVG_REQUIRE_CLOSE_BREAK:
                if not (prev_close <= fvg_top and current_close > fvg_top):
                    continue
            else:
                if current_close <= fvg_top:
                    continue
        else:
            if INVERSE_FVG_REQUIRE_CLOSE_BREAK:
                if not (prev_close >= fvg_bottom and current_close < fvg_bottom):
                    continue
            else:
                if current_close >= fvg_bottom:
                    continue

        if equilibrium is not None:
            fvg_mid = (fvg_top + fvg_bottom) / 2
            if get_zone(fvg_mid, equilibrium, swing_high, swing_low) != zone_type:
                continue

        if INVERSE_FVG_MAX_PER_LEG >= 1:
            leg_end_pos = _find_leg_end_pos(fvg_pos, fvg_dir, swing_hl, ohlc)
            if leg_end_pos is None:
                leg_end_pos = current_pos
            rank_from_end = _count_fvgs_in_leg(raw_fvgs, ohlc, fvg_pos, leg_end_pos, fvg_dir)
            if rank_from_end is not None and rank_from_end > INVERSE_FVG_MAX_PER_LEG:
                if not (INVERSE_FVG_ALLOW_MULTI_IF_HTF_OVERLAP and _has_htf_fvg_overlap(
                    fvg_top, fvg_bottom, htf_fvgs, fvg_dir
                )):
                    continue

        fill_pct = _check_fvg_fill_percentage(fvg_top, fvg_bottom, ohlc, fvg_index)
        if fill_pct > INVERSE_FVG_MAX_FILL_THRESHOLD:
            continue

        if _is_zone_mitigated(
            row,
            current_bar_index,
            fully_mitigated_only=True,
            is_fvg=True,
            fill_percentage=fill_pct,
            partial_fill_threshold=INVERSE_FVG_PARTIAL_FILL_THRESHOLD,
        ):
            continue

        touches = _count_zone_touches(fvg_top, fvg_bottom, ohlc, fvg_index)
        if touches == -1:
            touches = 0

        formed_before = True
        if structure_bar_index is not None:
            try:
                if hasattr(fvg_index, 'timestamp') and hasattr(structure_bar_index, 'timestamp'):
                    formed_before = fvg_index <= structure_bar_index
                else:
                    formed_before = int(fvg_index) <= int(structure_bar_index)
            except (TypeError, ValueError):
                formed_before = True

        zones.append({
            'top': fvg_top,
            'bottom': fvg_bottom,
            'entry_price': current_close,
            'zone_source': 'inverse_fvg',
            'zone_id': f"ifvg:{trade_direction}:{fvg_index}:{fvg_top:.5f}:{fvg_bottom:.5f}",
            'touches': touches,
            'fill_percentage': fill_pct,
            'formed_before_structure': formed_before,
            'index': fvg_index,
        })

    return zones


def get_best_entry_by_strategy(
    results: Dict[EntryStrategy, Optional[ScoredEntryZone]],
    min_quality_score: float = 0.5
) -> Optional[Tuple[EntryStrategy, ScoredEntryZone]]:
    """
    Get the best entry zone across all strategies.
    
    Returns tuple of (strategy, zone) for the highest quality entry,
    or None if no entries meet minimum quality threshold.
    """
    best_strategy = None
    best_zone = None
    best_score = 0.0
    
    for strategy, zone in results.items():
        if zone is None:
            continue
        if zone.quality_score < min_quality_score:
            continue
        if zone.quality_score > best_score:
            best_score = zone.quality_score
            best_strategy = strategy
            best_zone = zone
    
    if best_strategy is not None and best_zone is not None:
        return (best_strategy, best_zone)
    return None


def format_strategy_comparison_message(
    results: Dict[EntryStrategy, Optional[ScoredEntryZone]],
    symbol: str,
    decimals: int = 2
) -> str:
    """
    Format a comparison message showing all strategy results.
    
    Useful for Telegram to compare strategies over time.
    """
    lines = [f"📊 Entry Strategy Comparison - {symbol}", ""]
    
    valid_results = [(s, z) for s, z in results.items() if z is not None]
    valid_results.sort(key=lambda x: x[1].quality_score, reverse=True)
    
    if not valid_results:
        lines.append("❌ No valid entry zones found by any strategy")
        return "\n".join(lines)
    
    for strategy, zone in valid_results:
        emoji = "🥇" if zone == valid_results[0][1] else "📍"
        lines.append(f"{emoji} {strategy.value.upper()}")
        lines.append(f"   Quality: {zone.quality_score:.2f}")
        lines.append(f"   Zone: {zone.bottom:.{decimals}f} - {zone.top:.{decimals}f}")
        lines.append(f"   Source: {zone.zone_source}")
        lines.append(f"   Scores:")
        
        if strategy == EntryStrategy.LIQUIDITY_SMC:
            # Show pure SMC scores (no ICT concepts)
            lines.append(f"     Liq Swept: {zone.liquidity_swept_score:.2f} | OB+FVG: {zone.ob_fvg_confluence_score:.2f}")
            lines.append(f"     Fresh: {zone.freshness_score:.2f} | Disp: {zone.displacement_score:.2f}")
            lines.append(f"     HTF: {zone.mtf_alignment_score:.2f}")
        elif strategy == EntryStrategy.INVERSE_FVG:
            lines.append(f"     Fresh: {zone.freshness_score:.2f} | Disp: {zone.displacement_score:.2f}")
            lines.append(f"     HTF: {zone.mtf_alignment_score:.2f}")
            hierarchy_tier = zone.score_breakdown.get('hierarchy_tier')
            if hierarchy_tier:
                lines.append(f"     Hierarchy: {hierarchy_tier}")
        else:
            # Show ICT/hybrid scores
            lines.append(f"     Fresh: {zone.freshness_score:.2f} | Disp: {zone.displacement_score:.2f}")
            lines.append(f"     OTE: {zone.ote_alignment_score:.2f} | MTF: {zone.mtf_alignment_score:.2f}")
            lines.append(f"     Session: {zone.session_score:.2f}")
        lines.append("")
    
    # Add legend for tracking
    lines.append("---")
    lines.append("Legend: Track which strategy's signals hit TP vs SL")
    lines.append("Use #strategy_winner <STRATEGY> to log successful trades")
    
    return "\n".join(lines)


def get_strategy_recommendation(
    results: Dict[EntryStrategy, Optional[ScoredEntryZone]]
) -> str:
    """
    Provide a recommendation based on strategy results.
    
    Analyzes which strategies agree and their relative scores.
    """
    valid_results = {s: z for s, z in results.items() if z is not None}
    
    if not valid_results:
        return "No valid entries - avoid trade"
    
    if len(valid_results) == 1:
        strategy = list(valid_results.keys())[0]
        zone = valid_results[strategy]
        if zone.quality_score >= 0.7:
            return f"Single strategy ({strategy.value}) with high quality - proceed with caution"
        return f"Single strategy ({strategy.value}) with moderate quality - high risk"
    
    # Multiple strategies agree
    scores = [z.quality_score for z in valid_results.values()]
    avg_score = sum(scores) / len(scores)
    score_variance = sum((s - avg_score) ** 2 for s in scores) / len(scores)
    
    total_strategies = len(EntryStrategy)
    if len(valid_results) >= 5 and avg_score >= 0.6:
        return f"Strong consensus ({len(valid_results)}/{total_strategies} strategies agree) - HIGH CONFIDENCE"
    elif len(valid_results) >= 3 and avg_score >= 0.5:
        return f"Good consensus ({len(valid_results)}/{total_strategies} strategies) - MODERATE CONFIDENCE"
    elif score_variance < 0.05:
        return "Strategies agree but low quality - CAUTION"
    else:
        return f"Mixed signals - {len(valid_results)} strategies with varying scores"
