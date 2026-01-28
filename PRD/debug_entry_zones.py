"""
Debug script to deeply analyze and test OB/FVG entry zone detection for LIVE trading.
This script examines the actual data structures, index types, and logic flow.
"""

import logging
import sys
import os
import pandas as pd

# Fix encoding for Windows
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    os.environ['PYTHONIOENCODING'] = 'utf-8'

# Set up verbose logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    stream=sys.stdout
)

for module in ['signal_engine', 'confluence', 'entry', 'mtf_analyzer',
               'smc_detector', 'zones', 'bias', 'risk_management', 'data_fetcher']:
    logging.getLogger(module).setLevel(logging.DEBUG)

from config import TradingMode, get_timeframes, get_pip_value, get_pip_size
from data_fetcher import fetch_ohlc
from mtf_analyzer import analyze_mtf_from_ohlc
from entry import (
    find_entry_zone, _is_zone_mitigated, _count_zone_touches, 
    _check_fvg_fill_percentage, _price_in_zone, _price_near_zone
)
from signal_engine import generate_signal_from_analysis, _extract_htf_swing_range
from zones import calculate_equilibrium, get_zone
from confluence import has_structure_confirmation

logger = logging.getLogger(__name__)


def print_separator(title: str):
    print("\n" + "=" * 80)
    print(f"  {title}")
    print("=" * 80)


def inspect_dataframe_indices(df: pd.DataFrame, name: str):
    """Inspect DataFrame index type and sample values."""
    if df is None or df.empty:
        print(f"  {name}: EMPTY or None")
        return
    
    print(f"\n  {name}:")
    print(f"    Index type: {type(df.index).__name__}")
    print(f"    Index dtype: {df.index.dtype}")
    print(f"    Total rows: {len(df)}")
    print(f"    First index: {df.index[0]} (type: {type(df.index[0]).__name__})")
    print(f"    Last index: {df.index[-1]} (type: {type(df.index[-1]).__name__})")
    if len(df) > 2:
        print(f"    Sample indices: {list(df.index[:3])} ... {list(df.index[-3:])}")


def inspect_smc_columns(df: pd.DataFrame, name: str, key_cols: list):
    """Inspect SMC-specific columns for values and types."""
    if df is None or df.empty:
        print(f"  {name}: No data")
        return
    
    print(f"\n  {name} columns: {list(df.columns)}")
    
    for col in key_cols:
        if col not in df.columns:
            print(f"    {col}: MISSING")
            continue
        
        series = df[col]
        non_null = series.dropna()
        non_zero = non_null[non_null != 0] if pd.api.types.is_numeric_dtype(series) else non_null
        
        print(f"    {col}:")
        print(f"      Non-null: {len(non_null)}, Non-zero: {len(non_zero)}")
        if len(non_zero) > 0:
            print(f"      Value counts: {non_zero.value_counts().to_dict()}")
            print(f"      Sample values (last 5): {list(non_zero.tail(5).values)}")
            if col in ['MitigatedIndex', 'BrokenIndex']:
                # Check index types for mitigation columns
                sample_val = non_zero.iloc[-1] if len(non_zero) > 0 else None
                if sample_val is not None:
                    print(f"      Index value type: {type(sample_val).__name__}")


def test_zone_helpers(ob_row: pd.Series, ohlc: pd.DataFrame, ob_index):
    """Test individual zone helper functions."""
    print_separator("TESTING ZONE HELPER FUNCTIONS")
    
    current_bar_index = ohlc.index[-1] if not ohlc.empty else 0
    print(f"\nCurrent bar index: {current_bar_index} (type: {type(current_bar_index).__name__})")
    print(f"OB index: {ob_index} (type: {type(ob_index).__name__})")
    
    # Test _is_zone_mitigated
    print("\n--- _is_zone_mitigated test ---")
    is_mitigated = _is_zone_mitigated(ob_row, current_bar_index)
    print(f"  MitigatedIndex in row: {'MitigatedIndex' in ob_row.index}")
    if 'MitigatedIndex' in ob_row.index:
        mit_val = ob_row['MitigatedIndex']
        print(f"  MitigatedIndex value: {mit_val} (type: {type(mit_val).__name__}, isna: {pd.isna(mit_val)})")
    if 'BrokenIndex' in ob_row.index:
        brk_val = ob_row['BrokenIndex']
        print(f"  BrokenIndex value: {brk_val} (type: {type(brk_val).__name__}, isna: {pd.isna(brk_val)})")
    print(f"  Result (is mitigated): {is_mitigated}")
    
    # Test _count_zone_touches
    print("\n--- _count_zone_touches test ---")
    ob_top = float(ob_row['Top'])
    ob_bottom = float(ob_row['Bottom'])
    touches = _count_zone_touches(ob_top, ob_bottom, ohlc, ob_index)
    print(f"  Zone: [{ob_bottom:.2f} - {ob_top:.2f}]")
    print(f"  Touches: {touches} (-1 means unknown)")


def test_fvg_helpers(fvg_row: pd.Series, ohlc: pd.DataFrame, fvg_index):
    """Test FVG-specific helper functions."""
    print_separator("TESTING FVG HELPER FUNCTIONS")
    
    current_bar_index = ohlc.index[-1] if not ohlc.empty else 0
    fvg_top = float(fvg_row['Top'])
    fvg_bottom = float(fvg_row['Bottom'])
    
    print(f"\nFVG: [{fvg_bottom:.2f} - {fvg_top:.2f}]")
    print(f"FVG index: {fvg_index} (type: {type(fvg_index).__name__})")
    
    # Test fill percentage
    print("\n--- _check_fvg_fill_percentage test ---")
    fill_pct = _check_fvg_fill_percentage(fvg_top, fvg_bottom, ohlc, fvg_index)
    print(f"  Fill percentage: {fill_pct * 100:.1f}%")
    
    # Test mitigation
    print("\n--- _is_zone_mitigated test (FVG) ---")
    is_mitigated = _is_zone_mitigated(
        fvg_row, current_bar_index,
        fully_mitigated_only=True,
        is_fvg=True,
        fill_percentage=fill_pct
    )
    print(f"  Is mitigated (with partial logic): {is_mitigated}")


def analyze_entry_zone_flow(
    current_price: float,
    order_blocks: pd.DataFrame,
    fvgs: pd.DataFrame,
    zone_type: str,
    swing_high: float,
    swing_low: float,
    trade_direction: int,
    ohlc: pd.DataFrame
):
    """Trace through find_entry_zone logic step by step."""
    print_separator("ENTRY ZONE FLOW ANALYSIS")
    
    print(f"\nInputs:")
    print(f"  Current price: {current_price}")
    print(f"  Zone type: {zone_type}")
    print(f"  Trade direction: {trade_direction} ({'LONG' if trade_direction == 1 else 'SHORT'})")
    print(f"  Swing high: {swing_high}")
    print(f"  Swing low: {swing_low}")
    
    # Step 1: Count valid OBs manually
    print("\n--- Order Block Analysis ---")
    ob_stats = {'total': 0, 'matching_dir': 0, 'not_mitigated': 0, 'fresh': 0, 'price_near': 0}
    
    if order_blocks is not None and not order_blocks.empty and 'OB' in order_blocks.columns:
        current_bar_index = ohlc.index[-1] if not ohlc.empty else 0
        
        for idx in range(len(order_blocks) - 1, -1, -1):
            row = order_blocks.iloc[idx]
            ob_val = row.get('OB', 0)
            
            if pd.isna(ob_val) or ob_val == 0:
                continue
            
            ob_stats['total'] += 1
            
            try:
                ob_dir = int(ob_val)
            except:
                continue
            
            if ob_dir == trade_direction:
                ob_stats['matching_dir'] += 1
                
                ob_index = order_blocks.index[idx]
                if not _is_zone_mitigated(row, current_bar_index):
                    ob_stats['not_mitigated'] += 1
                    
                    ob_top = float(row['Top'])
                    ob_bottom = float(row['Bottom'])
                    touches = _count_zone_touches(ob_top, ob_bottom, ohlc, ob_index)
                    
                    if touches <= 2 or touches == -1:
                        ob_stats['fresh'] += 1
                        
                        if _price_near_zone(current_price, ob_bottom, ob_top):
                            ob_stats['price_near'] += 1
                            print(f"\n  VALID OB FOUND: [{ob_bottom:.2f} - {ob_top:.2f}]")
                            print(f"    Direction: {ob_dir}, Touches: {touches}")
                            print(f"    Distance from price: {abs(current_price - (ob_top + ob_bottom)/2):.2f}")
    
    print(f"\n  OB Stats: {ob_stats}")
    
    # Step 2: Count valid FVGs manually
    print("\n--- FVG Analysis ---")
    fvg_stats = {'total': 0, 'matching_dir': 0, 'not_mitigated': 0, 'not_overfilled': 0, 'fresh': 0, 'price_near': 0}
    
    if fvgs is not None and not fvgs.empty and 'FVG' in fvgs.columns:
        current_bar_index = ohlc.index[-1] if not ohlc.empty else 0
        
        for idx in range(len(fvgs) - 1, -1, -1):
            row = fvgs.iloc[idx]
            fvg_val = row.get('FVG', 0)
            
            if pd.isna(fvg_val) or fvg_val == 0:
                continue
            
            fvg_stats['total'] += 1
            
            try:
                fvg_dir = int(fvg_val)
            except:
                continue
            
            if fvg_dir == trade_direction:
                fvg_stats['matching_dir'] += 1
                
                fvg_index = fvgs.index[idx]
                fvg_top = float(row['Top'])
                fvg_bottom = float(row['Bottom'])
                
                fill_pct = _check_fvg_fill_percentage(fvg_top, fvg_bottom, ohlc, fvg_index)
                
                if not _is_zone_mitigated(row, current_bar_index, fully_mitigated_only=True, is_fvg=True, fill_percentage=fill_pct):
                    fvg_stats['not_mitigated'] += 1
                    
                    if fill_pct <= 0.75:
                        fvg_stats['not_overfilled'] += 1
                        
                        touches = _count_zone_touches(fvg_top, fvg_bottom, ohlc, fvg_index)
                        if touches <= 2 or touches == -1:
                            fvg_stats['fresh'] += 1
                            
                            if _price_near_zone(current_price, fvg_bottom, fvg_top):
                                fvg_stats['price_near'] += 1
                                print(f"\n  VALID FVG FOUND: [{fvg_bottom:.2f} - {fvg_top:.2f}]")
                                print(f"    Direction: {fvg_dir}, Fill: {fill_pct*100:.0f}%, Touches: {touches}")
                                print(f"    Distance from price: {abs(current_price - (fvg_top + fvg_bottom)/2):.2f}")
    
    print(f"\n  FVG Stats: {fvg_stats}")
    
    # Step 3: Call actual function
    print("\n--- Actual find_entry_zone Result ---")
    result = find_entry_zone(
        current_price=current_price,
        order_blocks=order_blocks,
        fvgs=fvgs,
        zone_type=zone_type,
        swing_high=swing_high,
        swing_low=swing_low,
        trade_direction=trade_direction,
        ohlc=ohlc,
        max_touches=2,
        check_mitigation=True,  # For live trading, check mitigation
        allow_near_zone=True  # More permissive for live trading
    )
    
    if result:
        print(f"  ENTRY ZONE FOUND!")
        print(f"    Zone: [{result['bottom']:.2f} - {result['top']:.2f}]")
        print(f"    Entry price: {result['entry_price']:.2f}")
        print(f"    Source: {result.get('zone_source', 'unknown')}")
        print(f"    Touches: {result.get('touches', 'unknown')}")
        print(f"    Fresh: {result.get('is_fresh', 'unknown')}")
    else:
        print("  NO ENTRY ZONE FOUND!")
    
    return result


def run_live_trading_test():
    """Run comprehensive test for live trading signal generation."""
    print_separator("LIVE TRADING ENTRY ZONE ANALYSIS")
    
    symbol = "XAUUSD"
    trading_mode = TradingMode.INTRADAY
    
    timeframes = get_timeframes(trading_mode)
    print(f"\nSymbol: {symbol}")
    print(f"Trading Mode: {trading_mode.value}")
    print(f"Timeframes: HTF={timeframes['htf']}, MTF={timeframes['mtf']}, LTF={timeframes['ltf']}")
    
    # Fetch data
    print("\n--- Fetching OHLC Data ---")
    htf_ohlc = fetch_ohlc(symbol, timeframes["htf"], bars=500)
    mtf_ohlc = fetch_ohlc(symbol, timeframes["mtf"], bars=500)
    ltf_ohlc = fetch_ohlc(symbol, timeframes["ltf"], bars=500)
    
    if htf_ohlc is None or mtf_ohlc is None or ltf_ohlc is None:
        print("ERROR: Failed to fetch OHLC data!")
        return
    
    print(f"HTF: {len(htf_ohlc)} bars")
    print(f"MTF: {len(mtf_ohlc)} bars")
    print(f"LTF: {len(ltf_ohlc)} bars")
    
    # Run MTF analysis
    print_separator("SMC STRUCTURE DETECTION")
    mtf_analysis = analyze_mtf_from_ohlc(htf_ohlc, mtf_ohlc, ltf_ohlc, trading_mode)
    
    if mtf_analysis is None:
        print("ERROR: MTF analysis failed!")
        return
    
    # Inspect index types for all SMC DataFrames
    print("\n--- DataFrame Index Types ---")
    inspect_dataframe_indices(ltf_ohlc, "LTF OHLC")
    inspect_dataframe_indices(mtf_analysis.ltf.order_blocks, "LTF Order Blocks")
    inspect_dataframe_indices(mtf_analysis.ltf.fvg, "LTF FVGs")
    
    # Inspect SMC column values
    print("\n--- SMC Column Values ---")
    inspect_smc_columns(mtf_analysis.ltf.order_blocks, "Order Blocks", ['OB', 'Top', 'Bottom', 'MitigatedIndex', 'BrokenIndex'])
    inspect_smc_columns(mtf_analysis.ltf.fvg, "FVGs", ['FVG', 'Top', 'Bottom', 'MitigatedIndex'])
    
    # Get current price and zone info
    current_price = float(ltf_ohlc['close'].iloc[-1])
    htf_swing_high, htf_swing_low = _extract_htf_swing_range(mtf_analysis)
    
    print_separator("PRICE AND ZONE ANALYSIS")
    print(f"\nCurrent price: {current_price}")
    print(f"HTF swing high: {htf_swing_high}")
    print(f"HTF swing low: {htf_swing_low}")
    
    if htf_swing_high and htf_swing_low:
        equilibrium = calculate_equilibrium(htf_swing_high, htf_swing_low)
        zone = get_zone(current_price, equilibrium, htf_swing_high, htf_swing_low)
        trade_direction = -1 if zone == 'premium' else 1
        
        print(f"Equilibrium: {equilibrium}")
        print(f"Current zone: {zone}")
        print(f"Trade direction: {trade_direction} ({'SELL' if trade_direction == -1 else 'BUY'})")
        
        # Test individual OB helper functions with first valid OB
        if mtf_analysis.ltf.order_blocks is not None and not mtf_analysis.ltf.order_blocks.empty:
            obs = mtf_analysis.ltf.order_blocks
            for idx in range(len(obs) - 1, -1, -1):
                row = obs.iloc[idx]
                if not pd.isna(row.get('OB', 0)) and row.get('OB', 0) != 0:
                    test_zone_helpers(row, ltf_ohlc, obs.index[idx])
                    break
        
        # Test FVG helpers with first valid FVG
        if mtf_analysis.ltf.fvg is not None and not mtf_analysis.ltf.fvg.empty:
            fvgs = mtf_analysis.ltf.fvg
            for idx in range(len(fvgs) - 1, -1, -1):
                row = fvgs.iloc[idx]
                if not pd.isna(row.get('FVG', 0)) and row.get('FVG', 0) != 0:
                    test_fvg_helpers(row, ltf_ohlc, fvgs.index[idx])
                    break
        
        # Analyze entry zone flow
        analyze_entry_zone_flow(
            current_price=current_price,
            order_blocks=mtf_analysis.ltf.order_blocks,
            fvgs=mtf_analysis.ltf.fvg,
            zone_type=zone,
            swing_high=htf_swing_high,
            swing_low=htf_swing_low,
            trade_direction=trade_direction,
            ohlc=ltf_ohlc
        )
        
        # Full signal generation test
        print_separator("FULL SIGNAL GENERATION TEST")
        
        signal = generate_signal_from_analysis(
            symbol=symbol,
            trading_mode=trading_mode,
            account_balance=10000.0,
            mtf_analysis=mtf_analysis,
            risk_percent=1.0,
            min_confluence=2,  # Lower for testing
            min_rr=1.5,        # Lower for testing
            pip_value=get_pip_value(symbol),
            pip_size=get_pip_size(symbol),
            using_default_balance=False,
            require_liquidity_sweep=False,
            require_htf_bias_alignment=False,
            skip_freshness_check=False,  # Real-time mode
            allow_trend_following=True,
            allow_near_zone=True
        )
        
        if signal:
            print("\n*** SIGNAL GENERATED! ***")
            print(f"  Type: {signal.signal_type}")
            print(f"  Entry Zone: {signal.entry_zone}")
            print(f"  Stop Loss: {signal.stop_loss}")
            print(f"  TP1: {signal.tp1}, TP2: {signal.tp2}")
            print(f"  R:R: {signal.risk_reward:.2f}")
            print(f"  Position Size: {signal.position_size}")
            print(f"  Confluence: {signal.confluence_score}")
            print(f"  Factors: {signal.confluence_factors}")
        else:
            print("\n*** NO SIGNAL - Check logs above for blocking reason ***")
    else:
        print("ERROR: Could not extract HTF swing range!")


def test_index_type_comparison():
    """Test different index type comparison scenarios."""
    print_separator("INDEX TYPE COMPARISON TESTS")
    
    import numpy as np
    from datetime import datetime
    
    test_cases = [
        ("int vs int", 5, 10),
        ("float vs int", 5.0, 10),
        ("Timestamp vs Timestamp", pd.Timestamp('2024-01-01'), pd.Timestamp('2024-01-02')),
        ("numpy int vs python int", np.int64(5), 10),
        ("numpy int vs Timestamp", np.int64(5), pd.Timestamp('2024-01-01')),
    ]
    
    for name, idx1, idx2 in test_cases:
        print(f"\n  {name}:")
        print(f"    idx1: {idx1} (type: {type(idx1).__name__})")
        print(f"    idx2: {idx2} (type: {type(idx2).__name__})")
        
        # Test comparison strategies
        try:
            # Strategy 1: Both timestamps
            if hasattr(idx1, 'timestamp') and hasattr(idx2, 'timestamp'):
                result = idx1 < idx2
                print(f"    Strategy 1 (timestamp): {result}")
            # Strategy 2: Both convertible to int
            elif not hasattr(idx1, 'timestamp') and not hasattr(idx2, 'timestamp'):
                try:
                    result = int(idx1) < int(idx2)
                    print(f"    Strategy 2 (int): {result}")
                except (ValueError, TypeError) as e:
                    print(f"    Strategy 2 (int): FAILED - {e}")
            else:
                print(f"    Mixed types - trying fallback...")
                try:
                    if isinstance(idx2, (int, float)):
                        result = int(idx1) < int(idx2)
                        print(f"    Fallback to int: {result}")
                    else:
                        print(f"    Fallback failed - incompatible types")
                except Exception as e:
                    print(f"    Fallback exception: {e}")
        except Exception as e:
            print(f"    Comparison failed: {e}")


if __name__ == "__main__":
    # Run index type comparison tests first
    test_index_type_comparison()
    
    # Run main live trading test
    run_live_trading_test()
