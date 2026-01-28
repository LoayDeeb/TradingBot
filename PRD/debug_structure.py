"""
Debug script to trace structure confirmation logic.
"""

import logging
import sys
import os

if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

logging.basicConfig(level=logging.WARNING, format='%(message)s', stream=sys.stdout)

from config import TradingMode, get_timeframes
from data_fetcher import fetch_ohlc
from mtf_analyzer import analyze_mtf_from_ohlc
from signal_engine import _extract_htf_swing_range, _extract_ltf_swing_range
from confluence import has_structure_confirmation
from zones import calculate_equilibrium, get_zone
from bias import get_htf_bias


def debug_structure():
    symbol = "XAUUSD"
    trading_mode = TradingMode.INTRADAY
    timeframes = get_timeframes(trading_mode)

    htf_ohlc = fetch_ohlc(symbol, timeframes["htf"], bars=500)
    mtf_ohlc = fetch_ohlc(symbol, timeframes["mtf"], bars=500)
    ltf_ohlc = fetch_ohlc(symbol, timeframes["ltf"], bars=500)

    mtf_analysis = analyze_mtf_from_ohlc(htf_ohlc, mtf_ohlc, ltf_ohlc, trading_mode)

    current_price = float(ltf_ohlc['close'].iloc[-1])
    print(f"Current price: {current_price}")

    # Get HTF swing range
    htf_swing_high, htf_swing_low = _extract_htf_swing_range(mtf_analysis)
    print(f"HTF swing range: {htf_swing_low} - {htf_swing_high}")

    # Calculate zone
    equilibrium = calculate_equilibrium(htf_swing_high, htf_swing_low)
    zone = get_zone(current_price, equilibrium, htf_swing_high, htf_swing_low)
    print(f"Current zone: {zone}")

    # Calculate position
    if htf_swing_high and htf_swing_low:
        position = (current_price - htf_swing_low) / (htf_swing_high - htf_swing_low) * 100
        print(f"Price position: {position:.1f}% (need <30% for discount or >70% for premium)")

    # Determine trade direction based on zone
    if zone == 'premium':
        trade_direction = -1
        print("\nZone is PREMIUM -> Looking for SELL (direction=-1)")
    elif zone == 'discount':
        trade_direction = 1
        print("\nZone is DISCOUNT -> Looking for BUY (direction=1)")
    else:
        print("\nZone is EQUILIBRIUM -> No trade direction")
        return

    # Get HTF bias
    htf_bias = get_htf_bias(mtf_analysis.htf.ohlc, mtf_analysis.htf.bos_choch)
    print(f"HTF bias: {htf_bias} (1=bullish, -1=bearish, 0=neutral)")

    # Check structure confirmation for trade direction
    print(f"\n--- Checking structure for trade_direction={trade_direction} ---")
    structure_confirmed, structure_details = has_structure_confirmation(mtf_analysis, trade_direction)
    print(f"Structure confirmed: {structure_confirmed}")
    if structure_details:
        print(f"Structure details: {structure_details}")

    # Check if this is a trend-following opportunity
    print(f"\n--- Trend-following check ---")
    if htf_bias == trade_direction:
        print(f"HTF bias ({htf_bias}) MATCHES trade direction ({trade_direction}) -> Trend-following possible!")
        
        # Check for any structure in the trend direction
        _, trend_structure = has_structure_confirmation(mtf_analysis, htf_bias, recency_window=100)
        if trend_structure:
            print(f"Found trend structure: {trend_structure}")
        else:
            print("No specific trend structure found, but trend-following mode allows entry anyway")
    else:
        print(f"HTF bias ({htf_bias}) does NOT match trade direction ({trade_direction})")
        print("This is a counter-trend trade - requires structure confirmation")

    # Debug the actual BOS/CHoCH data
    print(f"\n--- MTF BOS/CHoCH Analysis ---")
    bos_choch = mtf_analysis.mtf.bos_choch
    recency = mtf_analysis.mtf.recency_window
    print(f"Recency window: {recency}")

    if bos_choch is not None and not bos_choch.empty:
        recent = bos_choch.tail(recency)
        print(f"Last {recency} bars BOS/CHoCH data:")

        if 'BOS' in recent.columns:
            bos_vals = recent['BOS'].dropna()
            bos_nonzero = bos_vals[bos_vals != 0]
            print(f"  BOS values (non-zero): {list(bos_nonzero.values)}")
            
            # Check for matching direction
            if trade_direction == 1:
                bullish_bos = bos_nonzero[bos_nonzero > 0]
                print(f"  Bullish BOS (>0) in recency: {len(bullish_bos)}")
            else:
                bearish_bos = bos_nonzero[bos_nonzero < 0]
                print(f"  Bearish BOS (<0) in recency: {len(bearish_bos)}")

        if 'CHOCH' in recent.columns:
            choch_vals = recent['CHOCH'].dropna()
            choch_nonzero = choch_vals[choch_vals != 0]
            print(f"  CHoCH values (non-zero): {list(choch_nonzero.values)}")

    # Check the ENTIRE BOS/CHoCH dataset
    print(f"\n--- ALL MTF BOS/CHoCH values ---")
    if 'BOS' in bos_choch.columns:
        all_bos = bos_choch['BOS'].dropna()
        all_bos_nonzero = all_bos[all_bos != 0]
        print(f"  Total BOS: {len(all_bos_nonzero)}")
        print(f"  Bullish (>0): {len(all_bos_nonzero[all_bos_nonzero > 0])}")
        print(f"  Bearish (<0): {len(all_bos_nonzero[all_bos_nonzero < 0])}")

    # THE KEY INSIGHT: What direction should we actually be looking for?
    print(f"\n" + "=" * 60)
    print("DIAGNOSIS SUMMARY")
    print("=" * 60)
    
    # Analyze what's actually needed vs available
    if zone == 'premium':
        print("\nPrice in PREMIUM zone:")
        print("  - Standard SMC: Look for SELL -> need bearish structure (BOS/CHoCH < 0)")
        print("  - Trend-following: If HTF bias is bearish (-1), can SELL with existing bearish structure")
        
        if htf_bias == -1:
            print("\n  HTF is bearish - this IS a trend-following setup!")
            print("  The current code should allow this trade.")
        elif htf_bias == 1:
            print("\n  HTF is BULLISH - this is a COUNTER-TREND trade!")
            print("  Need bearish BOS/CHoCH to confirm reversal.")
            bearish = all_bos_nonzero[all_bos_nonzero < 0] if 'all_bos_nonzero' in dir() else []
            if len(bearish) == 0:
                print("  *** NO bearish structure found - THIS IS WHY TRADE IS BLOCKED ***")
        else:
            print("\n  HTF is NEUTRAL - structure confirmation required.")
            
    elif zone == 'discount':
        print("\nPrice in DISCOUNT zone:")
        print("  - Standard SMC: Look for BUY -> need bullish structure (BOS/CHoCH > 0)")
        print("  - Trend-following: If HTF bias is bullish (1), can BUY with existing bullish structure")
        
        if htf_bias == 1:
            print("\n  HTF is bullish - this IS a trend-following setup!")
            print("  The current code should allow this trade.")
        elif htf_bias == -1:
            print("\n  HTF is BEARISH - this is a COUNTER-TREND trade!")
            print("  Need bullish BOS/CHoCH to confirm reversal.")
        else:
            print("\n  HTF is NEUTRAL - structure confirmation required.")


if __name__ == "__main__":
    debug_structure()
