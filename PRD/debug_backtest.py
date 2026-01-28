"""
Debug script to identify why backtest is generating zero trades.
This script runs the backtest with verbose logging to identify blocking points.
"""

import logging
import sys
import os
from datetime import datetime, timezone

# Fix encoding for Windows
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    os.environ['PYTHONIOENCODING'] = 'utf-8'

# Set up verbose logging BEFORE imports
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    stream=sys.stdout
)

# Enable debug logging for all relevant modules
for module in ['signal_engine', 'confluence', 'entry', 'mtf_analyzer',
               'smc_detector', 'zones', 'backtest_engine', 'bias',
               'risk_management', 'data_fetcher']:
    logging.getLogger(module).setLevel(logging.DEBUG)

from config import TradingMode, get_timeframes
from backtest_engine import BacktestConfig, run_backtest, print_backtest_summary
from data_fetcher import fetch_ohlc
from mtf_analyzer import analyze_mtf_from_ohlc
from signal_engine import generate_signal_from_analysis

logger = logging.getLogger(__name__)


def debug_single_bar_analysis():
    """
    Debug signal generation for a single bar to understand blocking points.
    """
    symbol = "XAUUSD"
    trading_mode = TradingMode.INTRADAY

    print("\n" + "="*80)
    print("DEBUGGING SINGLE BAR ANALYSIS")
    print("="*80)

    timeframes = get_timeframes(trading_mode)
    print(f"\nTimeframes: HTF={timeframes['htf']}, MTF={timeframes['mtf']}, LTF={timeframes['ltf']}")

    # Fetch data
    print("\n--- Fetching OHLC Data ---")
    htf_ohlc = fetch_ohlc(symbol, timeframes["htf"], bars=500)
    mtf_ohlc = fetch_ohlc(symbol, timeframes["mtf"], bars=500)
    ltf_ohlc = fetch_ohlc(symbol, timeframes["ltf"], bars=500)

    if htf_ohlc is None or mtf_ohlc is None or ltf_ohlc is None:
        print("ERROR: Failed to fetch OHLC data!")
        return

    print(f"HTF data: {len(htf_ohlc)} bars, range: {htf_ohlc['time'].iloc[0]} to {htf_ohlc['time'].iloc[-1]}")
    print(f"MTF data: {len(mtf_ohlc)} bars, range: {mtf_ohlc['time'].iloc[0]} to {mtf_ohlc['time'].iloc[-1]}")
    print(f"LTF data: {len(ltf_ohlc)} bars, range: {ltf_ohlc['time'].iloc[0]} to {ltf_ohlc['time'].iloc[-1]}")

    # Run MTF analysis
    print("\n--- Running MTF Analysis ---")
    mtf_analysis = analyze_mtf_from_ohlc(htf_ohlc, mtf_ohlc, ltf_ohlc, trading_mode)

    if mtf_analysis is None:
        print("ERROR: MTF analysis returned None!")
        return

    # Examine detected structures
    print("\n--- Detected SMC Structures ---")

    # HTF structures
    print(f"\nHTF Swing Points: {len(mtf_analysis.htf.swing_hl) if mtf_analysis.htf.swing_hl is not None else 0} rows")
    if mtf_analysis.htf.swing_hl is not None and not mtf_analysis.htf.swing_hl.empty:
        swing_vals = mtf_analysis.htf.swing_hl['HighLow'].value_counts()
        print(f"  Swing Highs (1): {swing_vals.get(1, 0)}, Swing Lows (-1): {swing_vals.get(-1, 0)}")

    print(f"\nHTF BOS/CHoCH: {len(mtf_analysis.htf.bos_choch) if mtf_analysis.htf.bos_choch is not None else 0} rows")
    if mtf_analysis.htf.bos_choch is not None and not mtf_analysis.htf.bos_choch.empty:
        if 'BOS' in mtf_analysis.htf.bos_choch.columns:
            bos_vals = mtf_analysis.htf.bos_choch['BOS'].dropna()
            print(f"  BOS count: {len(bos_vals)}, values: {bos_vals.value_counts().to_dict() if not bos_vals.empty else 'none'}")
        if 'CHOCH' in mtf_analysis.htf.bos_choch.columns:
            choch_vals = mtf_analysis.htf.bos_choch['CHOCH'].dropna()
            print(f"  CHoCH count: {len(choch_vals)}, values: {choch_vals.value_counts().to_dict() if not choch_vals.empty else 'none'}")

    # MTF structures
    print(f"\nMTF Swing Points: {len(mtf_analysis.mtf.swing_hl) if mtf_analysis.mtf.swing_hl is not None else 0} rows")
    if mtf_analysis.mtf.swing_hl is not None and not mtf_analysis.mtf.swing_hl.empty:
        swing_vals = mtf_analysis.mtf.swing_hl['HighLow'].value_counts()
        print(f"  Swing Highs (1): {swing_vals.get(1, 0)}, Swing Lows (-1): {swing_vals.get(-1, 0)}")

    print(f"\nMTF BOS/CHoCH: {len(mtf_analysis.mtf.bos_choch) if mtf_analysis.mtf.bos_choch is not None else 0} rows")
    if mtf_analysis.mtf.bos_choch is not None and not mtf_analysis.mtf.bos_choch.empty:
        if 'BOS' in mtf_analysis.mtf.bos_choch.columns:
            bos_vals = mtf_analysis.mtf.bos_choch['BOS'].dropna()
            print(f"  BOS count: {len(bos_vals)}, values: {bos_vals.value_counts().to_dict() if not bos_vals.empty else 'none'}")
            # Show last few BOS events
            if not bos_vals.empty:
                print(f"  Recent BOS values: {list(bos_vals.tail(5).values)}")
        if 'CHOCH' in mtf_analysis.mtf.bos_choch.columns:
            choch_vals = mtf_analysis.mtf.bos_choch['CHOCH'].dropna()
            print(f"  CHoCH count: {len(choch_vals)}, values: {choch_vals.value_counts().to_dict() if not choch_vals.empty else 'none'}")
            if not choch_vals.empty:
                print(f"  Recent CHoCH values: {list(choch_vals.tail(5).values)}")

    # LTF structures
    print(f"\nLTF Order Blocks: {len(mtf_analysis.ltf.order_blocks) if mtf_analysis.ltf.order_blocks is not None else 0} rows")
    if mtf_analysis.ltf.order_blocks is not None and not mtf_analysis.ltf.order_blocks.empty:
        if 'OB' in mtf_analysis.ltf.order_blocks.columns:
            ob_vals = mtf_analysis.ltf.order_blocks['OB'].dropna()
            ob_vals_nonzero = ob_vals[ob_vals != 0]
            print(f"  OB count (non-zero): {len(ob_vals_nonzero)}")
            if not ob_vals_nonzero.empty:
                print(f"  OB values: {ob_vals_nonzero.value_counts().to_dict()}")

    print(f"\nLTF FVGs: {len(mtf_analysis.ltf.fvg) if mtf_analysis.ltf.fvg is not None else 0} rows")
    if mtf_analysis.ltf.fvg is not None and not mtf_analysis.ltf.fvg.empty:
        if 'FVG' in mtf_analysis.ltf.fvg.columns:
            fvg_vals = mtf_analysis.ltf.fvg['FVG'].dropna()
            fvg_vals_nonzero = fvg_vals[fvg_vals != 0]
            print(f"  FVG count (non-zero): {len(fvg_vals_nonzero)}")
            if not fvg_vals_nonzero.empty:
                print(f"  FVG values: {fvg_vals_nonzero.value_counts().to_dict()}")

    print(f"\nLTF Liquidity: {len(mtf_analysis.ltf.liquidity) if mtf_analysis.ltf.liquidity is not None else 0} rows")

    # Current price info
    current_price = float(ltf_ohlc['close'].iloc[-1])
    print(f"\n--- Current Price Analysis ---")
    print(f"Current price: {current_price}")

    # Extract swing range
    from signal_engine import _extract_htf_swing_range, _extract_ltf_swing_range
    htf_swing_high, htf_swing_low = _extract_htf_swing_range(mtf_analysis)
    print(f"HTF Swing Range: high={htf_swing_high}, low={htf_swing_low}")

    if htf_swing_high is not None and htf_swing_low is not None:
        from zones import calculate_equilibrium, get_zone, calculate_price_position
        equilibrium = calculate_equilibrium(htf_swing_high, htf_swing_low)
        print(f"Equilibrium: {equilibrium}")

        price_position = calculate_price_position(current_price, htf_swing_high, htf_swing_low)
        print(f"Price position in range: {price_position*100:.1f}%")

        zone = get_zone(current_price, equilibrium, htf_swing_high, htf_swing_low)
        print(f"Current zone: {zone}")
        print(f"  (Premium threshold: 70%, Discount threshold: 30%)")

    # Try to generate a signal
    print("\n--- Signal Generation Attempt ---")
    from config import get_pip_value, get_pip_size

    signal = generate_signal_from_analysis(
        symbol=symbol,
        trading_mode=trading_mode,
        account_balance=10000.0,
        mtf_analysis=mtf_analysis,
        risk_percent=1.0,
        min_confluence=3,
        min_rr=2.0,
        pip_value=get_pip_value(symbol),
        pip_size=get_pip_size(symbol),
        using_default_balance=False,
        require_liquidity_sweep=False,
        require_htf_bias_alignment=False,
        skip_freshness_check=True,
        allow_trend_following=True  # Enable trend-following mode
    )

    if signal:
        print(f"\nSIGNAL GENERATED!")
        print(f"  Type: {signal.signal_type}")
        print(f"  Entry Zone: {signal.entry_zone}")
        print(f"  SL: {signal.stop_loss}")
        print(f"  TP1: {signal.tp1}, TP2: {signal.tp2}")
        print(f"  RR: {signal.risk_reward:.2f}")
        print(f"  Confluence: {signal.confluence_score}, Factors: {signal.confluence_factors}")
    else:
        print("\nNO SIGNAL GENERATED - check logs above for blocking reason")


def run_debug_backtest():
    """
    Run backtest with minimal constraints to find any trades.
    """
    print("\n" + "="*80)
    print("RUNNING DEBUG BACKTEST")
    print("="*80)

    # Use very loose settings to maximize chance of finding trades
    config = BacktestConfig(
        symbols=["XAUUSD"],
        trading_mode=TradingMode.INTRADAY,
        account_balance=10000.0,
        risk_percent=1.0,
        min_confluence=2,  # Lower threshold
        min_rr=1.5,        # Lower RR threshold
        max_bars_open=200,
        step_size=1,       # Check every bar
        min_bars_history=100,  # Reduced from 200
        require_liquidity_sweep=False,
        require_htf_bias_alignment=False,
        allow_trend_following=True,  # Enable trend-following mode!
        allow_extreme_zone_entries=True,  # Enable extreme zone entries for reversals!
        allow_near_zone=True  # Allow entries when price is NEAR a zone!
    )

    print(f"\nBacktest config:")
    print(f"  Symbols: {config.symbols}")
    print(f"  Mode: {config.trading_mode}")
    print(f"  Min confluence: {config.min_confluence}")
    print(f"  Min RR: {config.min_rr}")
    print(f"  Step size: {config.step_size}")
    print(f"  Min history: {config.min_bars_history}")

    result = run_backtest(config)
    print_backtest_summary(result)


if __name__ == "__main__":
    # First, debug single bar analysis
    debug_single_bar_analysis()

    # Then run full backtest
    print("\n\n")
    run_debug_backtest()
