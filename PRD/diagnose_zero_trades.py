"""
Diagnostic script to identify exactly why zero trades are being generated.
This script checks each blocking condition in sequence and reports statistics.
"""

import logging
import sys
import os
from datetime import datetime, timezone
from collections import Counter

# Fix encoding for Windows
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    os.environ['PYTHONIOENCODING'] = 'utf-8'

logging.basicConfig(
    level=logging.WARNING,  # Reduce noise
    format='%(message)s',
    stream=sys.stdout
)

from config import TradingMode, get_timeframes, get_pip_value, get_pip_size
from data_fetcher import fetch_ohlc
from mtf_analyzer import analyze_mtf_from_ohlc
from signal_engine import _extract_htf_swing_range, _extract_ltf_swing_range
from confluence import has_structure_confirmation
from entry import find_entry_zone, _count_zone_touches
from zones import calculate_equilibrium, get_zone
from bias import get_htf_bias


def diagnose():
    symbol = "XAUUSD"
    trading_mode = TradingMode.INTRADAY

    print("=" * 80)
    print("SIGNAL GENERATION DIAGNOSTIC REPORT")
    print("=" * 80)

    # Fetch data
    timeframes = get_timeframes(trading_mode)
    print(f"\nTimeframes: HTF={timeframes['htf']}, MTF={timeframes['mtf']}, LTF={timeframes['ltf']}")

    htf_ohlc = fetch_ohlc(symbol, timeframes["htf"], bars=500)
    mtf_ohlc = fetch_ohlc(symbol, timeframes["mtf"], bars=500)
    ltf_ohlc = fetch_ohlc(symbol, timeframes["ltf"], bars=500)

    if htf_ohlc is None or mtf_ohlc is None or ltf_ohlc is None:
        print("ERROR: Failed to fetch OHLC data!")
        return

    print(f"\nHTF data: {len(htf_ohlc)} bars")
    print(f"MTF data: {len(mtf_ohlc)} bars")
    print(f"LTF data: {len(ltf_ohlc)} bars")

    # Check index types
    print(f"\nHTF index type: {type(htf_ohlc.index[0])}")
    print(f"MTF index type: {type(mtf_ohlc.index[0])}")
    print(f"LTF index type: {type(ltf_ohlc.index[0])}")

    # Run MTF analysis
    mtf_analysis = analyze_mtf_from_ohlc(htf_ohlc, mtf_ohlc, ltf_ohlc, trading_mode)

    if mtf_analysis is None:
        print("ERROR: MTF analysis returned None!")
        return

    print("\n" + "=" * 80)
    print("SECTION 1: SMC STRUCTURE DETECTION")
    print("=" * 80)

    # Check HTF swing points
    htf_swings = mtf_analysis.htf.swing_hl
    print(f"\nHTF Swing Points DataFrame:")
    print(f"  - Empty: {htf_swings.empty if htf_swings is not None else 'None'}")
    if htf_swings is not None and not htf_swings.empty:
        print(f"  - Columns: {list(htf_swings.columns)}")
        print(f"  - Index type: {type(htf_swings.index[0])}")
        if 'HighLow' in htf_swings.columns:
            nonzero = htf_swings[htf_swings['HighLow'] != 0]
            print(f"  - Non-zero HighLow count: {len(nonzero)}")
            if not nonzero.empty:
                print(f"  - HighLow values: {nonzero['HighLow'].value_counts().to_dict()}")

    # Check if HTF swing indices are in HTF OHLC
    if htf_swings is not None and not htf_swings.empty:
        swing_indices = set(htf_swings.index.tolist())
        ohlc_indices = set(htf_ohlc.index.tolist())
        overlap = swing_indices & ohlc_indices
        print(f"  - Swing indices in OHLC: {len(overlap)}/{len(swing_indices)} ({100*len(overlap)/len(swing_indices):.1f}%)")

    # Check MTF BOS/CHoCH
    bos_choch = mtf_analysis.mtf.bos_choch
    print(f"\nMTF BOS/CHoCH DataFrame:")
    print(f"  - Empty: {bos_choch.empty if bos_choch is not None else 'None'}")
    if bos_choch is not None and not bos_choch.empty:
        print(f"  - Columns: {list(bos_choch.columns)}")
        if 'BOS' in bos_choch.columns:
            bos_vals = bos_choch['BOS'].dropna()
            bos_nonzero = bos_vals[bos_vals != 0]
            print(f"  - BOS non-zero count: {len(bos_nonzero)}")
            if not bos_nonzero.empty:
                print(f"  - BOS values: {bos_nonzero.value_counts().to_dict()}")
        if 'CHOCH' in bos_choch.columns:
            choch_vals = bos_choch['CHOCH'].dropna()
            choch_nonzero = choch_vals[choch_vals != 0]
            print(f"  - CHoCH non-zero count: {len(choch_nonzero)}")

    # Check LTF Order Blocks
    obs = mtf_analysis.ltf.order_blocks
    print(f"\nLTF Order Blocks DataFrame:")
    print(f"  - Empty: {obs.empty if obs is not None else 'None'}")
    if obs is not None and not obs.empty:
        print(f"  - Columns: {list(obs.columns)}")
        if 'OB' in obs.columns:
            ob_vals = obs['OB'].dropna()
            ob_nonzero = ob_vals[ob_vals != 0]
            print(f"  - OB non-zero count: {len(ob_nonzero)}")
            if not ob_nonzero.empty:
                print(f"  - OB values: {ob_nonzero.value_counts().to_dict()}")
        # Check index alignment
        ob_indices = set(obs.index.tolist())
        ltf_indices = set(ltf_ohlc.index.tolist())
        overlap = ob_indices & ltf_indices
        print(f"  - OB indices in LTF OHLC: {len(overlap)}/{len(ob_indices)} ({100*len(overlap)/len(ob_indices) if ob_indices else 0:.1f}%)")

    # Check LTF FVGs
    fvgs = mtf_analysis.ltf.fvg
    print(f"\nLTF FVG DataFrame:")
    print(f"  - Empty: {fvgs.empty if fvgs is not None else 'None'}")
    if fvgs is not None and not fvgs.empty:
        print(f"  - Columns: {list(fvgs.columns)}")
        if 'FVG' in fvgs.columns:
            fvg_vals = fvgs['FVG'].dropna()
            fvg_nonzero = fvg_vals[fvg_vals != 0]
            print(f"  - FVG non-zero count: {len(fvg_nonzero)}")

    print("\n" + "=" * 80)
    print("SECTION 2: BLOCKING CONDITION ANALYSIS")
    print("=" * 80)

    # Test blocking conditions at multiple bars
    total_bars = min(200, len(ltf_ohlc))
    block_reasons = Counter()

    for i in range(100, total_bars):  # Start from bar 100 to have history
        # Slice data up to this bar (simulating backtest)
        htf_slice = htf_ohlc.iloc[:i*2//5] if len(htf_ohlc) > i*2//5 else htf_ohlc
        mtf_slice = mtf_ohlc.iloc[:i//2] if len(mtf_ohlc) > i//2 else mtf_ohlc
        ltf_slice = ltf_ohlc.iloc[:i]

        if len(htf_slice) < 50 or len(mtf_slice) < 50 or len(ltf_slice) < 50:
            continue

        # Re-analyze with sliced data
        analysis = analyze_mtf_from_ohlc(htf_slice, mtf_slice, ltf_slice, trading_mode)
        if analysis is None:
            block_reasons["MTF analysis failed"] += 1
            continue

        current_price = float(ltf_slice['close'].iloc[-1])

        # Check 1: HTF swing range
        htf_swing_high, htf_swing_low = _extract_htf_swing_range(analysis)
        if htf_swing_high is None or htf_swing_low is None:
            ltf_swing_high, ltf_swing_low = _extract_ltf_swing_range(analysis)
            if ltf_swing_high is None or ltf_swing_low is None:
                block_reasons["No valid swing range"] += 1
                continue
            htf_swing_high, htf_swing_low = ltf_swing_high, ltf_swing_low

        # Check 2: Premium/Discount zone
        equilibrium = calculate_equilibrium(htf_swing_high, htf_swing_low)
        if equilibrium is None:
            block_reasons["Invalid equilibrium"] += 1
            continue

        zone = get_zone(current_price, equilibrium, htf_swing_high, htf_swing_low)
        if zone == 'equilibrium':
            block_reasons["Price in equilibrium (30-70%)"] += 1
            continue

        # Determine trade direction
        trade_direction = -1 if zone == 'premium' else 1
        zone_type = zone

        # Check 3: Structure confirmation
        structure_confirmed, structure_details = has_structure_confirmation(analysis, trade_direction)
        htf_bias = get_htf_bias(analysis.htf.ohlc, analysis.htf.bos_choch)

        # Try trend-following
        if not structure_confirmed and htf_bias == trade_direction:
            _, trend_structure = has_structure_confirmation(analysis, htf_bias, recency_window=100)
            if trend_structure:
                structure_confirmed = True
                structure_details = trend_structure
            else:
                structure_confirmed = True
                structure_details = {'type': 'trend_pullback', 'bar_index': None}

        # Try extreme zone entries (>85% or <15%)
        price_range = htf_swing_high - htf_swing_low
        price_position_pct = (current_price - htf_swing_low) / price_range * 100 if price_range > 0 else 50
        if not structure_confirmed and (price_position_pct >= 85 or price_position_pct <= 15):
            _, extreme_structure = has_structure_confirmation(analysis, trade_direction, recency_window=200)
            if extreme_structure:
                structure_confirmed = True
                structure_details = extreme_structure
            else:
                structure_confirmed = True
                structure_details = {'type': 'extreme_zone_reversal', 'bar_index': None}

        if not structure_confirmed:
            block_reasons["No structure confirmation"] += 1
            continue

        # Check 4: Entry zone
        ltf_swing_high, ltf_swing_low = _extract_ltf_swing_range(analysis)
        entry_swing_high = ltf_swing_high if ltf_swing_high else htf_swing_high
        entry_swing_low = ltf_swing_low if ltf_swing_low else htf_swing_low

        structure_bar_index = structure_details.get('bar_index') if structure_details else None

        entry_zone = find_entry_zone(
            current_price,
            analysis.ltf.order_blocks,
            analysis.ltf.fvg,
            zone_type,
            entry_swing_high,
            entry_swing_low,
            trade_direction,
            ohlc=ltf_slice,
            max_touches=2,
            check_mitigation=True,
            structure_bar_index=structure_bar_index
        )

        if entry_zone is None:
            block_reasons["No valid entry zone (OB/FVG)"] += 1
            continue

        # If we get here, the setup is valid (before confluence/RR checks)
        block_reasons["VALID SETUP FOUND"] += 1

    print(f"\nAnalyzed {total_bars - 100} bar windows:")
    print("-" * 50)
    for reason, count in block_reasons.most_common():
        pct = 100 * count / (total_bars - 100)
        print(f"  {reason}: {count} ({pct:.1f}%)")

    print("\n" + "=" * 80)
    print("SECTION 3: ENTRY ZONE DEEP DIVE")
    print("=" * 80)

    # Test entry zone finding with relaxed conditions
    current_price = float(ltf_ohlc['close'].iloc[-1])
    obs = mtf_analysis.ltf.order_blocks
    fvgs = mtf_analysis.ltf.fvg

    print(f"\nCurrent price: {current_price}")

    # Check OBs individually
    if obs is not None and not obs.empty and 'OB' in obs.columns:
        print(f"\nOrder Block Analysis:")
        ob_stats = {'total': 0, 'direction_match': 0, 'mitigated': 0, 'touches_unknown': 0, 'touches_exceeded': 0, 'not_in_zone': 0, 'zone_mismatch': 0}

        for idx in range(len(obs)):
            row = obs.iloc[idx]
            ob_value = row.get('OB', 0)
            import pandas as pd
            if pd.isna(ob_value) or ob_value == 0:
                continue

            ob_stats['total'] += 1
            try:
                ob_direction = int(ob_value)
            except (ValueError, TypeError):
                continue
            ob_top = row.get('Top')
            ob_bottom = row.get('Bottom')
            ob_index = obs.index[idx]

            if ob_top is None or ob_bottom is None:
                continue

            # Check if price is in zone
            in_zone = float(ob_bottom) <= current_price <= float(ob_top)
            if not in_zone:
                ob_stats['not_in_zone'] += 1

            # Check touches
            touches = _count_zone_touches(float(ob_top), float(ob_bottom), ltf_ohlc, ob_index)
            if touches == -1:
                ob_stats['touches_unknown'] += 1
            elif touches > 2:
                ob_stats['touches_exceeded'] += 1

        print(f"  Total non-zero OBs: {ob_stats['total']}")
        print(f"  Price NOT in any OB zone: {ob_stats['not_in_zone']}")
        print(f"  Touches unknown (-1): {ob_stats['touches_unknown']}")
        print(f"  Touches exceeded (>2): {ob_stats['touches_exceeded']}")

    # Check FVGs individually
    if fvgs is not None and not fvgs.empty and 'FVG' in fvgs.columns:
        print(f"\nFVG Analysis:")
        fvg_stats = {'total': 0, 'not_in_zone': 0, 'touches_unknown': 0, 'touches_exceeded': 0}

        for idx in range(len(fvgs)):
            row = fvgs.iloc[idx]
            fvg_value = row.get('FVG', 0)
            if fvg_value == 0:
                continue

            fvg_stats['total'] += 1
            fvg_top = row.get('Top')
            fvg_bottom = row.get('Bottom')
            fvg_index = fvgs.index[idx]

            if fvg_top is None or fvg_bottom is None:
                continue

            in_zone = float(fvg_bottom) <= current_price <= float(fvg_top)
            if not in_zone:
                fvg_stats['not_in_zone'] += 1

            touches = _count_zone_touches(float(fvg_top), float(fvg_bottom), ltf_ohlc, fvg_index)
            if touches == -1:
                fvg_stats['touches_unknown'] += 1
            elif touches > 2:
                fvg_stats['touches_exceeded'] += 1

        print(f"  Total non-zero FVGs: {fvg_stats['total']}")
        print(f"  Price NOT in any FVG zone: {fvg_stats['not_in_zone']}")
        print(f"  Touches unknown (-1): {fvg_stats['touches_unknown']}")
        print(f"  Touches exceeded (>2): {fvg_stats['touches_exceeded']}")

    print("\n" + "=" * 80)
    print("RECOMMENDATIONS")
    print("=" * 80)

    # Provide recommendations based on findings
    recommendations = []

    if block_reasons.get("Price in equilibrium (30-70%)", 0) > 50:
        recommendations.append("1. MAJOR BLOCKER: Price is mostly in equilibrium zone (30-70%). Consider relaxing thresholds or the 70/30 zone definition is too strict for current market.")

    if block_reasons.get("No valid swing range", 0) > 20:
        recommendations.append("2. MAJOR BLOCKER: HTF swing range extraction is failing frequently. Check index alignment between swing_hl and OHLC DataFrames.")

    if block_reasons.get("No structure confirmation", 0) > 30:
        recommendations.append("3. Structure confirmation is blocking trades even with trend-following. Check BOS/CHoCH detection and recency_window settings.")

    if block_reasons.get("No valid entry zone (OB/FVG)", 0) > 30:
        recommendations.append("4. Entry zone finding is failing. Primary causes: (a) price not inside OB/FVG at check time, (b) zone freshness returning -1, (c) zone type mismatch.")

    if not recommendations:
        recommendations.append("Run again with more data to get meaningful statistics.")

    for rec in recommendations:
        print(f"\n{rec}")


if __name__ == "__main__":
    diagnose()
