import pandas as pd
from typing import Optional, Tuple, List, Dict
from mtf_analyzer import MTFAnalysis
from bias import get_htf_bias
from config import (
    SMC_ZONE_BUFFER_FACTOR,
    SMC_MIN_BUFFER_PERCENT,
    SMC_CHOCH_REQUIRE_OPPOSING_BOS,
    LIQUIDITY,
    IDM,
    CONFLUENCE,
    PREMIUM_DISCOUNT,
)


def has_structure_confirmation(
    mtf_analysis: MTFAnalysis,
    trade_direction: int,
    recency_window: Optional[int] = None
) -> Tuple[bool, Optional[Dict]]:
    """
    Check if there's a valid structure confirmation (BOS or CHoCH) for the trade direction.

    SMC REQUIREMENT: Structure confirmation must occur BEFORE looking for entry zones.
    This is the gate that validates whether we should even consider a trade.

    For LONG trades (direction=1):
        - Need bullish BOS (BOS > 0) or bullish CHoCH (CHOCH > 0)
        - This confirms buyers have taken control

    For SHORT trades (direction=-1):
        - Need bearish BOS (BOS < 0) or bearish CHoCH (CHOCH < 0)
        - This confirms sellers have taken control

    ICT Concept: The impulse leg that created the structure break defines the
    Optimal Trade Entry (OTE) zone for proper Fibonacci retracement calculation.
    This function extracts the impulse leg bounds (swing_high, swing_low) that
    should be used for OTE calculation, not a generic HTF dealing range.

    Args:
        mtf_analysis: Multi-timeframe analysis data
        trade_direction: 1 for long, -1 for short
        recency_window: How many bars back to look (uses MTF recency if None)

    Returns:
        Tuple of (has_confirmation, details_dict)
        details_dict contains:
        - 'type' ('bos' or 'choch')
        - 'bar_index': Index where structure broke
        - 'level': The price level that was broken
        - 'strength': 1 for BOS, 2 for CHoCH
        - 'impulse_high': Swing high of the impulse leg (for OTE calculation)
        - 'impulse_low': Swing low of the impulse leg (for OTE calculation)
    """
    if trade_direction not in (1, -1):
        return False, None

    # Use MTF for structure confirmation (more significant than LTF)
    bos_choch = mtf_analysis.mtf.bos_choch
    swing_hl = mtf_analysis.mtf.swing_hl
    ohlc = mtf_analysis.mtf.ohlc

    if bos_choch is None or bos_choch.empty:
        import logging
        logging.getLogger(__name__).info(f"Structure check: BOS/CHoCH DataFrame is empty or None")
        return False, None

    if recency_window is None:
        recency_window = getattr(mtf_analysis.mtf, 'recency_window', 20)

    try:
        recent_data = bos_choch.tail(recency_window)

        # Diagnostic logging
        import logging
        _logger = logging.getLogger(__name__)
        bos_vals = recent_data['BOS'].dropna() if 'BOS' in recent_data.columns else pd.Series()
        choch_vals = recent_data['CHOCH'].dropna() if 'CHOCH' in recent_data.columns else pd.Series()
        direction_name = "BULLISH" if trade_direction == 1 else "BEARISH"
        _logger.info(f"Structure check: looking for {direction_name} in last {recency_window} bars. "
                    f"BOS values: {list(bos_vals.values) if not bos_vals.empty else 'none'}. "
                    f"CHoCH values: {list(choch_vals.values) if not choch_vals.empty else 'none'}")

        # Check for CHoCH first (higher priority - reversal signal)
        structure_type = None
        structure_strength = 0
        latest_idx = None
        level = None

        # Determine prior BOS direction for CHOCH validation
        # SMC concept: True CHOCH must oppose the established trend (prior BOS direction)
        prior_bos_direction = None
        if SMC_CHOCH_REQUIRE_OPPOSING_BOS and 'BOS' in recent_data.columns:
            bos_values = recent_data['BOS'].dropna()
            if not bos_values.empty:
                # Use the sum of recent BOS to determine trend direction
                bos_sum = bos_values.sum()
                if bos_sum > 0:
                    prior_bos_direction = 1  # Bullish trend
                elif bos_sum < 0:
                    prior_bos_direction = -1  # Bearish trend

        if 'CHOCH' in recent_data.columns:
            choch_series = recent_data['CHOCH'].dropna()
            if not choch_series.empty:
                if trade_direction == 1:
                    matching = choch_series[choch_series > 0]
                else:
                    matching = choch_series[choch_series < 0]

                if not matching.empty:
                    # SMC Validation: CHOCH should oppose prior BOS direction
                    # A bullish CHOCH (+1) is only valid if prior trend was bearish (-1)
                    # A bearish CHOCH (-1) is only valid if prior trend was bullish (+1)
                    choch_is_valid = True
                    if SMC_CHOCH_REQUIRE_OPPOSING_BOS and prior_bos_direction is not None:
                        # CHOCH direction should be OPPOSITE to prior BOS trend
                        if trade_direction == 1 and prior_bos_direction == 1:
                            # Bullish CHOCH but prior trend was already bullish - not a true reversal
                            choch_is_valid = False
                        elif trade_direction == -1 and prior_bos_direction == -1:
                            # Bearish CHOCH but prior trend was already bearish - not a true reversal
                            choch_is_valid = False
                    
                    if choch_is_valid:
                        latest_idx = matching.index[-1]
                        structure_type = 'choch'
                        structure_strength = 2
                        if 'Level' in recent_data.columns:
                            level = recent_data.loc[latest_idx, 'Level'] if latest_idx in recent_data.index else None

        # Check for BOS (trend continuation) if no CHoCH found
        if structure_type is None and 'BOS' in recent_data.columns:
            bos_series = recent_data['BOS'].dropna()
            if not bos_series.empty:
                if trade_direction == 1:
                    matching = bos_series[bos_series > 0]
                else:
                    matching = bos_series[bos_series < 0]

                if not matching.empty:
                    latest_idx = matching.index[-1]
                    structure_type = 'bos'
                    structure_strength = 1
                    if 'Level' in recent_data.columns:
                        level = recent_data.loc[latest_idx, 'Level'] if latest_idx in recent_data.index else None

        if structure_type is None:
            return False, None

        # Extract the impulse leg bounds for OTE calculation
        # SMC-CORRECT: The impulse leg should use the DISPLACEMENT EXTREMES,
        # not just the broken swing level. This is the actual high/low of the
        # move that created the structure break, which gives more accurate OTE.
        impulse_high = None
        impulse_low = None

        if swing_hl is not None and not swing_hl.empty and ohlc is not None and not ohlc.empty:
            try:
                # Find swings before the structure break
                if 'HighLow' in swing_hl.columns:
                    swings_before = swing_hl[swing_hl.index < latest_idx] if latest_idx is not None else swing_hl
                    swings_before = swings_before[swings_before['HighLow'] != 0]

                    if len(swings_before) >= 2:
                        swings_before = swings_before.sort_index()
                        swing_types = swings_before['HighLow'].tolist()
                        swing_indices = swings_before.index.tolist()

                        # For bullish structure (BOS/CHoCH up):
                        # Impulse leg = from swing low to the HIGHEST point of the displacement
                        # For bearish structure (BOS/CHoCH down):
                        # Impulse leg = from swing high to the LOWEST point of the displacement

                        if trade_direction == 1:
                            # Find the last swing low before the bullish break
                            impulse_start_idx = None
                            for i in range(len(swing_types) - 1, -1, -1):
                                if swing_types[i] == -1:  # Swing low
                                    low_idx = swing_indices[i]
                                    if low_idx in ohlc.index:
                                        impulse_low = float(ohlc.loc[low_idx, 'low'])
                                        impulse_start_idx = low_idx
                                    break

                            # SMC-CORRECT: Find the HIGHEST HIGH in the impulse move
                            # (from swing low to structure break), not just the broken level
                            if impulse_start_idx is not None and latest_idx is not None:
                                try:
                                    # Get OHLC data between impulse start and structure break
                                    impulse_ohlc = ohlc.loc[impulse_start_idx:latest_idx]
                                    if not impulse_ohlc.empty:
                                        # Use the actual highest high of the displacement move
                                        displacement_high = float(impulse_ohlc['high'].max())
                                        if not pd.isna(displacement_high):
                                            impulse_high = displacement_high
                                except (KeyError, TypeError):
                                    pass

                            # Fallback to broken level if displacement extraction failed
                            if impulse_high is None and level is not None:
                                impulse_high = float(level)
                        else:
                            # For bearish: find last swing high before break
                            impulse_start_idx = None
                            for i in range(len(swing_types) - 1, -1, -1):
                                if swing_types[i] == 1:  # Swing high
                                    high_idx = swing_indices[i]
                                    if high_idx in ohlc.index:
                                        impulse_high = float(ohlc.loc[high_idx, 'high'])
                                        impulse_start_idx = high_idx
                                    break

                            # SMC-CORRECT: Find the LOWEST LOW in the impulse move
                            # (from swing high to structure break), not just the broken level
                            if impulse_start_idx is not None and latest_idx is not None:
                                try:
                                    impulse_ohlc = ohlc.loc[impulse_start_idx:latest_idx]
                                    if not impulse_ohlc.empty:
                                        displacement_low = float(impulse_ohlc['low'].min())
                                        if not pd.isna(displacement_low):
                                            impulse_low = displacement_low
                                except (KeyError, TypeError):
                                    pass

                            # Fallback to broken level if displacement extraction failed
                            if impulse_low is None and level is not None:
                                impulse_low = float(level)

            except (KeyError, TypeError, ValueError, IndexError):
                pass

        return True, {
            'type': structure_type,
            'bar_index': latest_idx,
            'level': level,
            'strength': structure_strength,
            'impulse_high': impulse_high,
            'impulse_low': impulse_low
        }

    except (KeyError, TypeError, ValueError, IndexError):
        pass

    return False, None


def calculate_confluence(
    mtf_analysis: MTFAnalysis,
    trade_direction: int,
    current_price: Optional[float] = None,
    htf_swing_high: Optional[float] = None,
    htf_swing_low: Optional[float] = None,
    structure_confirmed: bool = False,
    market_context: Optional[str] = None,
    structure_details: Optional[Dict] = None,
    order_blocks: Optional[pd.DataFrame] = None,
    fvgs: Optional[pd.DataFrame] = None,
    idm_df: Optional[pd.DataFrame] = None,
    atr: Optional[float] = None,
    premium_discount_zone: Optional[str] = None,
) -> Tuple[float, List[str]]:
    """
    Calculate confluence score for a potential trade setup.

    Confluence Factors (max ~10 points):
    1. HTF Bias Alignment (+1): Trade direction matches higher timeframe bias
    2. Liquidity Sweep (+1): Opposite-side liquidity was swept before entry
    3. Structure Confirmation:
       - CHoCH (+2): Change of Character indicates reversal (higher weight in ranging)
       - BOS (+1 or +1.5): Break of Structure confirms trend (higher weight in trending)
    4. Order Block at Entry (+1): Price is at a valid order block
    5. FVG Confluence (+1): Fair value gap present at entry
    6. OTE Zone (+1): Price is in Optimal Trade Entry zone
    7. IDM Sweep (+0.5 bonus): Inducement swept before entry (scaled by IDM type)
    8. Premium/Discount Zone Alignment (+1/-0.5): LONG in discount, SHORT in premium (SMC Enhancement)
    9. HTF POI Alignment (+1.5): LTF entry zone aligns with HTF OB/FVG (SMC Enhancement)

    Args:
        mtf_analysis: Multi-timeframe analysis data
        trade_direction: 1 for long, -1 for short
        current_price: Current market price for proximity checks
        htf_swing_high: Impulse leg swing high for OTE (from structure confirmation)
        htf_swing_low: Impulse leg swing low for OTE (from structure confirmation)
        structure_confirmed: Whether structure was already confirmed (pre-validated)
        market_context: 'trending' or 'ranging' for adaptive weighting
        structure_details: Pre-validated structure details from has_structure_confirmation()
            to avoid redundant structure checks and ensure gate/confluence use same event
        order_blocks: Optional order block DataFrame override (e.g., scored/filtered)
        fvgs: Optional FVG DataFrame override (e.g., scored/filtered)
        idm_df: Optional IDM DataFrame from idm_detector.detect_idm()
        atr: Optional ATR for IDM distance validation
        premium_discount_zone: Optional 'premium', 'discount', or 'equilibrium' zone type

    Returns:
        Tuple of (score, list of factor descriptions)
    """
    score = 0.0
    factors = []

    # Get timeframe-specific recency windows
    ltf_recency = getattr(mtf_analysis.ltf, 'recency_window', 20)
    mtf_recency = getattr(mtf_analysis.mtf, 'recency_window', 20)

    # Detect market context if not provided
    if market_context is None:
        market_context = _detect_market_context(mtf_analysis.htf.bos_choch)

    # 1. HTF Bias Alignment (+1)
    htf_bias = get_htf_bias(mtf_analysis.htf.ohlc, mtf_analysis.htf.bos_choch)
    if htf_bias == trade_direction:
        score += 1
        factors.append("HTF bias alignment")

    # 2. Liquidity Sweep with Proper Sequence Validation (+1)
    # Pass structure bar index for proper sequence validation against MTF structure event
    structure_bar_index = structure_details.get('bar_index') if structure_details else None
    sweep_result = _check_liquidity_sweep_sequence(
        mtf_analysis.ltf.liquidity,
        mtf_analysis.ltf.bos_choch,
        mtf_analysis.ltf.ohlc,  # Pass OHLC for proper index alignment
        trade_direction,
        ltf_recency,
        structure_bar_index=structure_bar_index  # Use MTF structure event for sequence
    )
    if sweep_result['has_sweep']:
        score += 1
        factors.append(f"Liquidity sweep ({sweep_result['type']})")

    # 3. Structure Confirmation - Use pre-validated structure if available
    # This ensures gate and confluence use the SAME structure event
    if structure_confirmed and structure_details:
        # Use the pre-validated structure details from the gate check
        structure_type = structure_details.get('type')
        if structure_type == 'choch':
            if market_context == 'ranging':
                score += 2
                factors.append("CHoCH confirmation (reversal in range)")
            else:
                score += 1
                factors.append("CHoCH confirmation (counter-trend)")
        elif structure_type == 'bos':
            if market_context == 'trending':
                score += 2
                factors.append("BOS confirmation (trend continuation)")
            else:
                score += 1
                factors.append("BOS confirmation (structure)")
    else:
        # Fallback: check structure independently (legacy behavior)
        structure_result = _check_structure_with_differentiation(
            mtf_analysis.mtf.bos_choch,
            trade_direction,
            mtf_recency,
            market_context
        )
        if structure_result['has_confirmation']:
            if structure_result['type'] == 'choch':
                if market_context == 'ranging':
                    score += 2
                    factors.append("CHoCH confirmation (reversal in range)")
                else:
                    score += 1
                    factors.append("CHoCH confirmation (counter-trend)")
            else:
                if market_context == 'trending':
                    score += 2
                    factors.append("BOS confirmation (trend continuation)")
                else:
                    score += 1
                    factors.append("BOS confirmation (structure)")

    # 4. Order Block at Entry (+1)
    ob_source = order_blocks if order_blocks is not None else mtf_analysis.ltf.order_blocks
    if _has_order_block_at_entry(ob_source, trade_direction, current_price, ltf_recency):
        score += 1
        factors.append("OB at entry")

    # 5. FVG Confluence (+1)
    fvg_source = fvgs if fvgs is not None else mtf_analysis.ltf.fvg
    if _has_fvg_confluence(fvg_source, trade_direction, current_price, ltf_recency):
        score += 1
        factors.append("FVG confluence")

    # 6. OTE Zone Check (+1) - NEW
    if current_price is not None and htf_swing_high is not None and htf_swing_low is not None:
        from zones import is_price_in_ote
        if is_price_in_ote(current_price, htf_swing_high, htf_swing_low, trade_direction):
            score += 1
            factors.append("Price in OTE zone")

    # 7. IDM Sweep Confluence (bonus score)
    # IDM (Inducement) is the internal swing between structure breaks that gets swept
    # For LONG entries: look for sell-side IDM sweep (direction=-1)
    # For SHORT entries: look for buy-side IDM sweep (direction=1)
    if idm_df is not None and not idm_df.empty and IDM.prefer_idm_sweep:
        from idm_detector import score_idm_confluence, IDMType
        idm_score, idm_level = score_idm_confluence(
            idm_df,
            trade_direction,
            current_price if current_price is not None else 0.0,
            atr=atr,
        )
        if idm_score > 0 and idm_level is not None:
            score += idm_score
            idm_type_label = idm_level.idm_type.value if idm_level.idm_type else "minor"
            factors.append(f"IDM sweep ({idm_type_label})")

    # 8. Premium/Discount Zone Alignment (SMC Enhancement)
    # LONG in discount = high probability, SHORT in premium = high probability
    # Trading against the zone = lower probability but not blocked
    if CONFLUENCE.premium_discount_weighting_enabled and premium_discount_zone:
        zone = premium_discount_zone.lower()
        if trade_direction == 1:  # LONG
            if zone == 'discount':
                score += CONFLUENCE.correct_zone_bonus
                factors.append("LONG in discount zone (+)")
            elif zone == 'premium':
                score -= CONFLUENCE.wrong_zone_penalty
                factors.append("LONG in premium zone (-)")
            elif zone == 'equilibrium':
                score -= CONFLUENCE.equilibrium_penalty
                factors.append("LONG in equilibrium (-)")
        else:  # SHORT
            if zone == 'premium':
                score += CONFLUENCE.correct_zone_bonus
                factors.append("SHORT in premium zone (+)")
            elif zone == 'discount':
                score -= CONFLUENCE.wrong_zone_penalty
                factors.append("SHORT in discount zone (-)")
            elif zone == 'equilibrium':
                score -= CONFLUENCE.equilibrium_penalty
                factors.append("SHORT in equilibrium (-)")

    # 9. HTF POI (Point of Interest) Alignment (SMC Enhancement)
    # LTF entry zone aligning with HTF OB/FVG = highest probability setup
    if CONFLUENCE.htf_poi_alignment_enabled and current_price is not None:
        htf_poi_aligned = _check_htf_poi_alignment(
            mtf_analysis.htf.order_blocks,
            mtf_analysis.htf.fvg,
            trade_direction,
            current_price,
        )
        if htf_poi_aligned:
            score += CONFLUENCE.htf_poi_alignment_bonus
            factors.append("HTF POI alignment (+)")

    return score, factors


def _detect_market_context(htf_bos_choch: Optional[pd.DataFrame], lookback: int = 10) -> str:
    """
    Detect if market is trending or ranging based on HTF structure.

    Trending: Consistent BOS in one direction
    Ranging: Mixed BOS/CHoCH or alternating directions

    Args:
        htf_bos_choch: HTF BOS/CHoCH DataFrame
        lookback: Number of recent structure events to analyze

    Returns:
        'trending' or 'ranging'
    """
    if htf_bos_choch is None or htf_bos_choch.empty:
        return 'ranging'  # Default to ranging if no data

    try:
        recent = htf_bos_choch.tail(lookback)

        # Count BOS vs CHoCH events
        bos_count = 0
        choch_count = 0
        bos_direction_sum = 0

        if 'BOS' in recent.columns:
            bos_values = recent['BOS'].dropna()
            bos_count = len(bos_values)
            bos_direction_sum = bos_values.sum()

        if 'CHOCH' in recent.columns:
            choch_values = recent['CHOCH'].dropna()
            choch_count = len(choch_values)

        # If more CHoCH than BOS, market is ranging (reversing)
        if choch_count > bos_count:
            return 'ranging'

        # If BOS is consistently in one direction, market is trending
        if bos_count > 0:
            direction_consistency = abs(bos_direction_sum) / bos_count
            if direction_consistency > 0.6:  # 60%+ in same direction
                return 'trending'

        return 'ranging'

    except Exception:
        return 'ranging'


def _check_liquidity_sweep_sequence(
    liquidity: Optional[pd.DataFrame],
    bos_choch: Optional[pd.DataFrame],
    ohlc: Optional[pd.DataFrame],
    direction: int,
    recency_window: int = 20,
    structure_bar_index=None
) -> dict:
    """
    Check for liquidity sweep with proper sequence validation.

    SMC Sequence for valid sweep:
    1. Liquidity sweep occurs (opposite side to trade direction)
    2. Price reverses (forms swing point)
    3. BOS/CHoCH confirms direction change
    4. THEN we look for entry

    The sweep should occur BEFORE the structure break, not after.

    ICT-CORRECT VALIDATION: When structure_bar_index is provided (from the MTF
    structure gate check), we validate that the sweep occurred BEFORE that
    specific structure event. This ensures the sweep is part of the same
    narrative as the structure confirmation, not from a different leg entirely.

    Args:
        liquidity: Liquidity DataFrame
        bos_choch: BOS/CHoCH DataFrame
        ohlc: OHLC DataFrame for proper index alignment
        direction: Trade direction (1=long, -1=short)
        recency_window: Bars to look back
        structure_bar_index: Bar index of the MTF structure confirmation event.
            When provided, sweep must occur before this specific structure event.
            This links the sweep validation to the same structure used for gating.

    Returns:
        Dict with 'has_sweep', 'type', 'sweep_index'
    """
    result = {'has_sweep': False, 'type': None, 'sweep_index': None}

    if direction not in (1, -1):
        return result

    if liquidity is None or liquidity.empty or 'Swept' not in liquidity.columns:
        return result

    try:
        recent_liquidity = liquidity.tail(recency_window)

        # Find swept liquidity
        swept_mask = pd.notna(recent_liquidity['Swept']) & (recent_liquidity['Swept'] == 1)
        swept_liquidity = recent_liquidity[swept_mask]

        if LIQUIDITY.require_rejection and 'Rejection' in swept_liquidity.columns:
            swept_liquidity = swept_liquidity[swept_liquidity['Rejection'] == True]

        if swept_liquidity.empty:
            return result

        # Find direction column
        direction_col = None
        if 'Liquidity' in swept_liquidity.columns:
            direction_col = 'Liquidity'
        elif 'Direction' in swept_liquidity.columns:
            direction_col = 'Direction'

        if direction_col is None:
            return result

        # For LONG: we want sell-side liquidity (-1) swept
        # For SHORT: we want buy-side liquidity (1) swept
        opposite_direction = -direction
        valid_sweeps = swept_liquidity[
            pd.notna(swept_liquidity[direction_col]) &
            (swept_liquidity[direction_col] == opposite_direction)
        ]

        if valid_sweeps.empty:
            return result

        # Prefer internal sweeps if configured and available
        if LIQUIDITY.prefer_irl_sweep and 'LiquidityType' in valid_sweeps.columns:
            internal = valid_sweeps[valid_sweeps['LiquidityType'] == 'internal']
            if not internal.empty:
                valid_sweeps = internal

        # Get the most recent valid sweep
        latest_sweep_idx = valid_sweeps.index[-1]

        # Validate sequence: sweep should occur BEFORE structure break
        # ICT-CORRECT: Use the provided MTF structure_bar_index when available
        # This ensures we validate against the SAME structure event used for gating
        structure_idx = structure_bar_index

        if structure_idx is None and bos_choch is not None and not bos_choch.empty:
            # Fallback: Find the most recent structure break in LTF data
            recent_structure = bos_choch.tail(recency_window)

            for col in ['BOS', 'CHOCH']:
                if col in recent_structure.columns:
                    col_data = recent_structure[col].dropna()
                    matching = col_data[
                        ((direction == 1) & (col_data > 0)) |
                        ((direction == -1) & (col_data < 0))
                    ]
                    if not matching.empty:
                        if structure_idx is None or matching.index[-1] > structure_idx:
                            structure_idx = matching.index[-1]

        # Validate: sweep should occur before or at structure break
        # FIX: Use OHLC index for proper alignment, or compare timestamps directly
        if structure_idx is not None:
            try:
                # Try to compare using datetime if indices are datetime
                if hasattr(latest_sweep_idx, 'timestamp') or isinstance(latest_sweep_idx, pd.Timestamp):
                    # Direct timestamp comparison
                    if hasattr(structure_idx, 'timestamp') or isinstance(structure_idx, pd.Timestamp):
                        if latest_sweep_idx > structure_idx:
                            # Sweep after structure - invalid sequence
                            return result
                    # If types don't match, we need OHLC for alignment
                    elif ohlc is not None and not ohlc.empty:
                        ohlc_index_list = ohlc.index.tolist()
                        sweep_bar = ohlc_index_list.index(latest_sweep_idx) if latest_sweep_idx in ohlc_index_list else None
                        # For MTF structure_bar_index, we may not find it in LTF OHLC
                        # In this case, we accept the sweep (sweep is on LTF, structure is on MTF)
                        # This is actually valid: LTF sweep can occur before MTF structure confirms
                        if sweep_bar is not None:
                            # Can't compare across timeframes directly, accept sweep
                            pass
                elif ohlc is not None and not ohlc.empty:
                    # Use OHLC as the reference index for alignment
                    ohlc_index_list = ohlc.index.tolist()

                    sweep_bar = None
                    structure_bar = None

                    # Find positions in the common OHLC timeline
                    if latest_sweep_idx in ohlc_index_list:
                        sweep_bar = ohlc_index_list.index(latest_sweep_idx)
                    if structure_idx in ohlc_index_list:
                        structure_bar = ohlc_index_list.index(structure_idx)

                    if sweep_bar is not None and structure_bar is not None:
                        if sweep_bar > structure_bar:
                            # Sweep after structure - invalid sequence
                            return result
                else:
                    # Fallback: try integer comparison if indices are numeric
                    if int(latest_sweep_idx) > int(structure_idx):
                        return result
            except (KeyError, TypeError, ValueError):
                # FAIL CLOSED: If we can't reliably compare indices,
                # we cannot validate the sequence. Don't count the sweep.
                # This prevents false positives from index misalignment.
                import logging
                logging.getLogger(__name__).debug(
                    f"Liquidity sweep sequence check failed: could not align indices "
                    f"(sweep_idx={latest_sweep_idx}, structure_idx={structure_idx})"
                )
                return result

        # Determine sweep type
        sweep_type = "sell-side" if opposite_direction == -1 else "buy-side"

        result['has_sweep'] = True
        result['type'] = sweep_type
        result['sweep_index'] = latest_sweep_idx

    except (KeyError, TypeError, ValueError):
        pass

    return result


def _check_structure_with_differentiation(
    bos_choch: Optional[pd.DataFrame],
    direction: int,
    recency_window: int = 20,
    market_context: str = 'ranging'
) -> dict:
    """
    Check for structure confirmation with BOS vs CHoCH differentiation.

    CHoCH (Change of Character):
    - Indicates potential trend reversal
    - Occurs when price breaks a swing level in the OPPOSITE direction of prior trend
    - Higher weight in RANGING markets (reversals are the play)

    BOS (Break of Structure):
    - Trend continuation signal
    - Occurs when price breaks a swing level in the SAME direction as trend
    - Higher weight in TRENDING markets (continuation is the play)

    Args:
        bos_choch: BOS/CHoCH DataFrame
        direction: Trade direction
        recency_window: Bars to look back
        market_context: 'trending' or 'ranging' for adaptive weighting

    Returns:
        Dict with 'has_confirmation', 'type' ('bos' or 'choch'), 'strength', 'bar_index'
    """
    result = {'has_confirmation': False, 'type': None, 'strength': 0, 'bar_index': None}

    if direction not in (1, -1):
        return result

    if bos_choch is None or bos_choch.empty:
        return result

    try:
        recent_data = bos_choch.tail(recency_window)

        # Check for CHoCH first (reversal signal)
        if 'CHOCH' in recent_data.columns:
            choch_series = recent_data['CHOCH'].dropna()
            if not choch_series.empty:
                # Find matching direction CHoCH (not just latest)
                if direction == 1:
                    matching = choch_series[choch_series > 0]
                else:
                    matching = choch_series[choch_series < 0]

                if not matching.empty:
                    result['has_confirmation'] = True
                    result['type'] = 'choch'
                    result['bar_index'] = matching.index[-1]
                    # Context-aware strength: CHoCH better in ranging
                    result['strength'] = 2 if market_context == 'ranging' else 1
                    return result

        # Check for BOS (continuation signal)
        if 'BOS' in recent_data.columns:
            bos_series = recent_data['BOS'].dropna()
            if not bos_series.empty:
                # Find matching direction BOS
                if direction == 1:
                    matching = bos_series[bos_series > 0]
                else:
                    matching = bos_series[bos_series < 0]

                if not matching.empty:
                    result['has_confirmation'] = True
                    result['type'] = 'bos'
                    result['bar_index'] = matching.index[-1]
                    # Context-aware strength: BOS better in trending
                    result['strength'] = 2 if market_context == 'trending' else 1
                    return result

    except (KeyError, TypeError, ValueError, IndexError):
        pass

    return result


def _has_order_block_at_entry(
    order_blocks: Optional[pd.DataFrame],
    direction: int,
    current_price: Optional[float] = None,
    recency_window: int = 20
) -> bool:
    """
    Check if there's a valid order block at the entry zone.

    Requires price proximity check - OB only counts if price is actually
    inside or near the OB zone, not just if an OB exists somewhere.
    """
    if direction not in (1, -1):
        return False

    if order_blocks is None or order_blocks.empty or 'OB' not in order_blocks.columns:
        return False

    recent_obs = order_blocks.tail(recency_window)
    has_zone_cols = 'Top' in recent_obs.columns and 'Bottom' in recent_obs.columns

    for idx in range(len(recent_obs) - 1, -1, -1):
        row = recent_obs.iloc[idx]
        ob_value = row['OB']

        if pd.isna(ob_value) or ob_value == 0:
            continue

        try:
            ob_direction = int(ob_value)
        except (ValueError, TypeError):
            continue

        # Check direction matches
        if not ((direction == 1 and ob_direction > 0) or (direction == -1 and ob_direction < 0)):
            continue

        # Skip mitigated order blocks
        # SMC library convention: 0.0 means NOT mitigated, positive values mean mitigated
        if 'MitigatedIndex' in row.index:
            mit_val = row.get('MitigatedIndex')
            if pd.notna(mit_val) and float(mit_val) != 0.0:
                continue
        if 'BrokenIndex' in row.index:
            brk_val = row.get('BrokenIndex')
            if pd.notna(brk_val) and float(brk_val) != 0.0:
                continue

        # If we have price and zone data, verify proximity
        if current_price is not None and has_zone_cols:
            ob_top = row['Top']
            ob_bottom = row['Bottom']

            if pd.isna(ob_top) or pd.isna(ob_bottom):
                continue

            # Check if price is inside or near the OB zone (within configurable buffer)
            zone_range = abs(ob_top - ob_bottom)
            buffer = max(zone_range * SMC_ZONE_BUFFER_FACTOR, current_price * SMC_MIN_BUFFER_PERCENT)

            if ob_bottom - buffer <= current_price <= ob_top + buffer:
                return True
        else:
            # Fallback: if no price provided, just check existence
            return True

    return False


def _check_htf_poi_alignment(
    htf_order_blocks: Optional[pd.DataFrame],
    htf_fvgs: Optional[pd.DataFrame],
    direction: int,
    current_price: float,
    tolerance: float = 0.01,
) -> bool:
    """
    Check if LTF entry aligns with HTF Point of Interest (OB or FVG).

    SMC ENHANCEMENT: Entries where the LTF entry zone sits within a
    HTF Order Block or FVG have the highest probability of success.
    This is because HTF zones represent institutional activity areas.

    Args:
        htf_order_blocks: HTF Order Block DataFrame
        htf_fvgs: HTF FVG DataFrame
        direction: Trade direction (1=LONG, -1=SHORT)
        current_price: Current/entry price
        tolerance: Price tolerance as percentage (default 1%)

    Returns:
        True if current price is within a valid HTF POI
    """
    if direction not in (1, -1):
        return False

    buffer = current_price * tolerance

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
            if not ((direction == 1 and ob_direction > 0) or (direction == -1 and ob_direction < 0)):
                continue

            # Skip mitigated OBs
            mit_val = row.get('MitigatedIndex')
            if pd.notna(mit_val) and float(mit_val) != 0.0:
                continue

            if has_zone_cols:
                ob_top = row.get('Top')
                ob_bottom = row.get('Bottom')
                if pd.notna(ob_top) and pd.notna(ob_bottom):
                    if ob_bottom - buffer <= current_price <= ob_top + buffer:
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
            if not ((direction == 1 and fvg_direction > 0) or (direction == -1 and fvg_direction < 0)):
                continue

            # Skip mitigated FVGs
            mit_val = row.get('MitigatedIndex')
            if pd.notna(mit_val) and float(mit_val) != 0.0:
                continue

            if has_zone_cols:
                fvg_top = row.get('Top')
                fvg_bottom = row.get('Bottom')
                if pd.notna(fvg_top) and pd.notna(fvg_bottom):
                    if fvg_bottom - buffer <= current_price <= fvg_top + buffer:
                        return True

    return False


def _has_fvg_confluence(
    fvg: Optional[pd.DataFrame],
    direction: int,
    current_price: Optional[float] = None,
    recency_window: int = 20
) -> bool:
    """
    Check if there's a valid FVG (Fair Value Gap) at the entry zone.

    Requires price proximity check - FVG only counts if price is actually
    inside or near the FVG zone, not just if an FVG exists somewhere.
    """
    if direction not in (1, -1):
        return False

    if fvg is None or fvg.empty or 'FVG' not in fvg.columns:
        return False

    recent_fvgs = fvg.tail(recency_window)
    has_zone_cols = 'Top' in recent_fvgs.columns and 'Bottom' in recent_fvgs.columns

    for idx in range(len(recent_fvgs) - 1, -1, -1):
        row = recent_fvgs.iloc[idx]
        fvg_value = row['FVG']

        if pd.isna(fvg_value) or fvg_value == 0:
            continue

        try:
            fvg_direction = int(fvg_value)
        except (ValueError, TypeError):
            continue

        # Check direction matches
        if not ((direction == 1 and fvg_direction > 0) or (direction == -1 and fvg_direction < 0)):
            continue

        # Skip mitigated FVGs
        # SMC library convention: 0.0 means NOT mitigated, positive values mean mitigated
        if 'MitigatedIndex' in row.index:
            mit_val = row.get('MitigatedIndex')
            if pd.notna(mit_val) and float(mit_val) != 0.0:
                continue

        # If we have price and zone data, verify proximity
        if current_price is not None and has_zone_cols:
            fvg_top = row['Top']
            fvg_bottom = row['Bottom']

            if pd.isna(fvg_top) or pd.isna(fvg_bottom):
                continue

            # Check if price is inside or near the FVG zone (within configurable buffer)
            zone_range = abs(fvg_top - fvg_bottom)
            buffer = max(zone_range * SMC_ZONE_BUFFER_FACTOR, current_price * SMC_MIN_BUFFER_PERCENT)

            if fvg_bottom - buffer <= current_price <= fvg_top + buffer:
                return True
        else:
            # Fallback: if no price provided, just check existence
            return True

    return False


def validate_htf_poi_alignment(
    mtf_analysis: MTFAnalysis,
    trade_direction: int,
    current_price: float,
) -> Tuple[bool, str]:
    """
    Validate HTF POI (Point of Interest) alignment as a hard gate.

    SMC ENHANCEMENT: For LIQUIDITY_SMC_STRICT strategy, require that the
    LTF entry zone aligns with a HTF Order Block or FVG. This ensures
    entries are at institutional-level zones, not just LTF noise.

    Args:
        mtf_analysis: Multi-timeframe analysis data
        trade_direction: Trade direction (1=LONG, -1=SHORT)
        current_price: Current/entry price

    Returns:
        Tuple of (is_valid, reason_string)
    """
    if not CONFLUENCE.htf_poi_alignment_enabled:
        return True, "htf_poi_check_disabled"

    if not CONFLUENCE.htf_poi_require_for_strict:
        return True, "htf_poi_not_required"

    is_aligned = _check_htf_poi_alignment(
        mtf_analysis.htf.order_blocks,
        mtf_analysis.htf.fvg,
        trade_direction,
        current_price,
    )

    if is_aligned:
        return True, "htf_poi_aligned"
    else:
        return False, "no_htf_poi_alignment"
