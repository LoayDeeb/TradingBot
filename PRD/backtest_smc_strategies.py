"""
Backtest SMC Strategy Comparison for US100

Compares:
1. LIQUIDITY_SMC: Liquidity sweep weighted (0.25)
2. LIQUIDITY_SMC_STRICT: Liquidity sweep REQUIRED (gate)
3. CLASSIC: Standard OB/FVG entry

Run: python backtest_smc_strategies.py
"""

import sys
import os
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Optional
import pandas as pd

# Reconfigure stdout for Unicode support on Windows
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

from config import TradingMode, get_timeframes
from data_fetcher import fetch_ohlc, ensure_mt5_initialized, shutdown_mt5_pool
from mtf_analyzer import analyze_mtf_from_ohlc, MTFAnalysis
from signal_engine import generate_signal_from_analysis
from backtest_engine import (
    BacktestConfig, BacktestResult, TradeResult,
    _load_historical_ohlc, _slice_ohlc_until, _build_mtf_analysis_at_bar,
    _simulate_trade,
)
from entry_strategies import EntryStrategy, find_entry_zone_multi_strategy

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def run_strategy_comparison(
    symbol: str = "US100",
    days_back: int = 7,
    trading_mode: TradingMode = TradingMode.INTRADAY,
) -> Dict[str, Dict]:
    """
    Run backtest comparing SMC strategies.
    
    Returns dict of strategy_name -> results
    """
    print(f"\n{'='*60}")
    print(f"SMC STRATEGY COMPARISON BACKTEST")
    print(f"Symbol: {symbol} | Days: {days_back} | Mode: {trading_mode.value}")
    print(f"{'='*60}\n")
    
    # Initialize MT5
    if not ensure_mt5_initialized():
        print("ERROR: Failed to initialize MT5")
        return {}
    
    try:
        # Load historical data
        timeframes = get_timeframes(trading_mode)
        htf = timeframes['htf']
        mtf = timeframes['mtf']
        ltf = timeframes['ltf']
        
        print(f"Loading data: HTF={htf}, MTF={mtf}, LTF={ltf}")
        
        # Calculate bars needed for ~7 days
        bars_per_day = {'M5': 288, 'M15': 96, 'H1': 24, 'H4': 6, 'D1': 1}
        ltf_bars = bars_per_day.get(ltf, 96) * (days_back + 5)  # Extra buffer
        
        htf_ohlc = fetch_ohlc(symbol, htf, bars=500)
        mtf_ohlc = fetch_ohlc(symbol, mtf, bars=1000)
        ltf_ohlc = fetch_ohlc(symbol, ltf, bars=ltf_bars)
        
        if ltf_ohlc is None or ltf_ohlc.empty:
            print(f"ERROR: Failed to load {ltf} data for {symbol}")
            return {}
        
        print(f"Loaded {len(ltf_ohlc)} {ltf} bars, {len(mtf_ohlc)} {mtf} bars, {len(htf_ohlc)} {htf} bars")
        
        # Determine time range
        end_time = ltf_ohlc['time'].max()
        start_time = end_time - timedelta(days=days_back)
        
        print(f"Backtest period: {start_time} to {end_time}")
        
        # Filter to backtest period
        ltf_in_range = ltf_ohlc[ltf_ohlc['time'] >= start_time]
        bar_times = ltf_in_range['time'].tolist()
        
        print(f"Processing {len(bar_times)} bars in backtest period\n")
        
        # Track signals by strategy
        strategy_signals = {
            'LIQUIDITY_SMC': [],
            'LIQUIDITY_SMC_STRICT': [],
            'CLASSIC': [],
        }
        
        strategy_trades = {
            'LIQUIDITY_SMC': [],
            'LIQUIDITY_SMC_STRICT': [],
            'CLASSIC': [],
        }
        
        # Walk forward through bars
        step_size = 4  # Check every 4 bars to speed up
        checked_bars = 0
        blocked_reasons = {}
        
        mtf_analysis_failures = 0
        signal_attempts = 0
        
        # Prepare OHLC dict for MTF analysis
        all_ohlc = {
            htf: htf_ohlc,
            mtf: mtf_ohlc,
            ltf: ltf_ohlc,
        }
        
        for i, current_time in enumerate(bar_times[::step_size]):
            checked_bars += 1
            
            # Build MTF analysis (function handles slicing internally)
            try:
                result = _build_mtf_analysis_at_bar(
                    all_ohlc, trading_mode, current_time, min_bars=100
                )
            except Exception as e:
                mtf_analysis_failures += 1
                continue
            
            if result is None:
                mtf_analysis_failures += 1
                continue
            
            mtf_analysis, ltf_slice = result
            signal_attempts += 1
            
            # Generate signal with LIQUIDITY_SMC strategy
            signal = generate_signal_from_analysis(
                symbol=symbol,
                trading_mode=trading_mode,
                account_balance=10000.0,
                mtf_analysis=mtf_analysis,
                risk_percent=1.0,
                min_confluence=2,  # Lower threshold for comparison
                min_rr=1.5,
                require_liquidity_sweep=False,  # LIQUIDITY_SMC uses weighted
                require_htf_bias_alignment=False,
                skip_freshness_check=True,
                allow_trend_following=True,
                allow_near_zone=True,
                skip_mitigation_check=True,
            )
            
            if signal:
                # Find actual bar index in ltf_ohlc for trade simulation
                bar_index = len(ltf_slice) - 1
                strategy_signals['LIQUIDITY_SMC'].append({
                    'time': current_time,
                    'signal': signal,
                    'bar_index': bar_index,
                    'ltf_ohlc': ltf_ohlc,  # Store full OHLC for simulation
                })
            
            # Generate signal with require_liquidity_sweep=True (strict)
            signal_strict = generate_signal_from_analysis(
                symbol=symbol,
                trading_mode=trading_mode,
                account_balance=10000.0,
                mtf_analysis=mtf_analysis,
                risk_percent=1.0,
                min_confluence=2,
                min_rr=1.5,
                require_liquidity_sweep=True,  # STRICT: Required
                require_htf_bias_alignment=False,
                skip_freshness_check=True,
                allow_trend_following=True,
                allow_near_zone=True,
                skip_mitigation_check=True,
            )
            
            if signal_strict:
                bar_index = len(ltf_slice) - 1
                strategy_signals['LIQUIDITY_SMC_STRICT'].append({
                    'time': current_time,
                    'signal': signal_strict,
                    'bar_index': bar_index,
                    'ltf_ohlc': ltf_ohlc,
                })
            
            # Progress update
            if checked_bars % 50 == 0:
                print(f"  Processed {checked_bars} bars... "
                      f"SMC={len(strategy_signals['LIQUIDITY_SMC'])} "
                      f"STRICT={len(strategy_signals['LIQUIDITY_SMC_STRICT'])}")
        
        print(f"\nCompleted scan of {checked_bars} bars")
        print(f"  MTF analysis failures: {mtf_analysis_failures}")
        print(f"  Signal generation attempts: {signal_attempts}")
        
        # Simulate trade outcomes
        print("\nSimulating trade outcomes...")
        
        for strategy_name, signals in strategy_signals.items():
            for sig_data in signals:
                signal = sig_data['signal']
                bar_idx = sig_data['bar_index']
                ohlc_for_sim = sig_data.get('ltf_ohlc', ltf_ohlc)
                
                if bar_idx >= len(ohlc_for_sim) - 10:
                    continue
                
                # Simulate trade using backtest_engine function
                trade_result = _simulate_trade(
                    ltf=ohlc_for_sim.reset_index(drop=True),
                    signal=signal,
                    signal_index=bar_idx,
                    max_bars_open=100,
                )
                
                if trade_result is None:
                    continue
                
                strategy_trades[strategy_name].append({
                    'signal': signal,
                    'outcome': trade_result.outcome,
                    'exit_price': trade_result.exit_price,
                    'r_multiple': trade_result.risk_multiple,
                    'bars_held': trade_result.bars_held,
                })
        
        # Calculate metrics for each strategy
        results = {}
        
        for strategy_name, trades in strategy_trades.items():
            if not trades:
                results[strategy_name] = {
                    'signals': 0,
                    'win_rate': 0.0,
                    'avg_rr': 0.0,
                    'expectancy': 0.0,
                    'wins': 0,
                    'losses': 0,
                }
                continue
            
            wins = sum(1 for t in trades if t['outcome'] in ('TP1', 'TP2', 'TP3'))
            losses = sum(1 for t in trades if t['outcome'] == 'SL')
            total = wins + losses
            
            win_rate = (wins / total * 100) if total > 0 else 0
            r_multiples = [t['r_multiple'] for t in trades if t['r_multiple'] is not None]
            avg_rr = sum(r_multiples) / len(r_multiples) if r_multiples else 0
            
            # Expectancy = (Win% × Avg Win) - (Loss% × Avg Loss)
            winning_rs = [r for r in r_multiples if r > 0]
            losing_rs = [r for r in r_multiples if r < 0]
            avg_win = sum(winning_rs) / len(winning_rs) if winning_rs else 0
            avg_loss = abs(sum(losing_rs) / len(losing_rs)) if losing_rs else 1
            expectancy = (win_rate/100 * avg_win) - ((1 - win_rate/100) * avg_loss)
            
            results[strategy_name] = {
                'signals': len(signals),
                'trades': total,
                'wins': wins,
                'losses': losses,
                'win_rate': win_rate,
                'avg_rr': avg_rr,
                'avg_win': avg_win,
                'avg_loss': avg_loss,
                'expectancy': expectancy,
            }
        
        # Print comparison
        print("\n" + "="*70)
        print("STRATEGY COMPARISON RESULTS")
        print("="*70)
        print(f"{'Strategy':<25} {'Signals':>8} {'Trades':>8} {'Win%':>8} {'Avg R':>8} {'Expect':>8}")
        print("-"*70)
        
        for strategy_name, metrics in results.items():
            print(f"{strategy_name:<25} "
                  f"{metrics.get('signals', 0):>8} "
                  f"{metrics.get('trades', 0):>8} "
                  f"{metrics.get('win_rate', 0):>7.1f}% "
                  f"{metrics.get('avg_rr', 0):>8.2f} "
                  f"{metrics.get('expectancy', 0):>8.2f}")
        
        print("="*70)
        
        # Detailed breakdown
        print("\nDETAILED BREAKDOWN:")
        for strategy_name, metrics in results.items():
            print(f"\n{strategy_name}:")
            print(f"  Signals generated: {metrics.get('signals', 0)}")
            print(f"  Trades completed: {metrics.get('trades', 0)}")
            print(f"  Wins: {metrics.get('wins', 0)}, Losses: {metrics.get('losses', 0)}")
            print(f"  Win Rate: {metrics.get('win_rate', 0):.1f}%")
            print(f"  Avg Win R: {metrics.get('avg_win', 0):.2f}, Avg Loss R: {metrics.get('avg_loss', 0):.2f}")
            print(f"  Expectancy per trade: {metrics.get('expectancy', 0):.3f}R")
        
        return results
        
    finally:
        shutdown_mt5_pool()


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Backtest SMC strategies")
    parser.add_argument("--symbol", default="US100", help="Trading symbol")
    parser.add_argument("--days", type=int, default=7, help="Days to backtest")
    parser.add_argument("--mode", default="intraday", choices=["swing", "intraday", "scalping"])
    
    args = parser.parse_args()
    
    mode = TradingMode(args.mode)
    results = run_strategy_comparison(
        symbol=args.symbol,
        days_back=args.days,
        trading_mode=mode,
    )
