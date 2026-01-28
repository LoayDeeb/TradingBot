"""
Backtesting Engine for SMC Trading Signal Generator.

This module provides a comprehensive backtesting framework that simulates
forward-walking through historical data to test the signal generator's
performance without look-ahead bias.

Key Features:
- Forward-walking simulation (no peeking at future data)
- Trade outcome simulation (TP1, TP2, SL, Expired)
- R-multiple based performance metrics
- Multi-symbol and multi-trading-mode support
- CSV export for detailed trade logs
"""

import logging
import csv
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Dict, Optional, Tuple
import numpy as np
import pandas as pd

from config import TradingMode, get_timeframes, get_pip_value, get_pip_size, SMC_MIN_RR_RATIO
from data_fetcher import fetch_ohlc
from mtf_analyzer import analyze_mtf_from_ohlc, MTFAnalysis
from signal_engine import generate_signal_from_analysis
from models import Signal

logger = logging.getLogger(__name__)


@dataclass
class BacktestConfig:
    """Configuration for a backtest run."""
    symbols: List[str]
    trading_mode: TradingMode
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    account_balance: float = 10_000.0
    risk_percent: float = 1.0
    min_confluence: int = 3
    min_rr: float = SMC_MIN_RR_RATIO
    require_liquidity_sweep: bool = True
    require_htf_bias_alignment: bool = False
    allow_trend_following: bool = True  # Allow WITH-trend entries from discount/premium zones
    allow_extreme_zone_entries: bool = False  # Allow entries at extreme zones (>75% or <25%)
    allow_near_zone: bool = True  # Allow entries when price is NEAR a zone (essential for backtesting)
    skip_mitigation_check: bool = True  # Skip zone mitigation check for backtesting (avoids look-ahead bias)
    max_bars_open: Optional[int] = None
    step_size: int = 1
    min_bars_history: int = 200
    # IDM (Inducement) SMC Settings
    require_idm_sweep: bool = False  # SMC: Block entries without IDM sweep
    require_entry_after_sweep: bool = True  # Entry zones must form after IDM sweep
    require_entry_after_displacement: bool = False  # Stricter: require displacement too


@dataclass
class TradeResult:
    """Result of a simulated trade."""
    symbol: str
    trading_mode: TradingMode
    direction: str
    entry_time: datetime
    entry_price: float
    stop_loss: float
    tp1: float
    tp2: float
    exit_time: datetime
    exit_price: float
    outcome: str
    risk_multiple: float
    bars_held: int
    confluence_score: float
    confluence_factors: List[str]
    signal: Signal


@dataclass
class BacktestResult:
    """Complete backtest results with trades and metrics."""
    config: BacktestConfig
    trades: List[TradeResult]
    summary: Dict[str, float]
    per_symbol: Dict[str, Dict[str, float]] = field(default_factory=dict)
    equity_curve: List[float] = field(default_factory=list)


def _load_historical_ohlc(
    symbol: str,
    timeframe: str,
    bars: int = 2000
) -> Optional[pd.DataFrame]:
    """
    Load historical OHLC data for backtesting.
    
    Uses MT5 fetch_ohlc for now. Can be extended to support CSV files.
    """
    df = fetch_ohlc(symbol, timeframe, bars=bars)
    if df is None or df.empty:
        logger.warning(f"Failed to load historical data for {symbol} {timeframe}")
        return None
    
    if 'time' in df.columns and not pd.api.types.is_datetime64_any_dtype(df['time']):
        df['time'] = pd.to_datetime(df['time'])
    
    df = df.sort_values('time').reset_index(drop=True)
    return df


def _slice_ohlc_until(df: pd.DataFrame, current_time: datetime) -> pd.DataFrame:
    """Slice OHLC data up to and including current_time."""
    if df is None or df.empty or 'time' not in df.columns:
        return pd.DataFrame()
    return df[df['time'] <= current_time].copy()


def _build_mtf_analysis_at_bar(
    all_ohlc: Dict[str, pd.DataFrame],
    trading_mode: TradingMode,
    current_time: datetime,
    min_bars: int = 100
) -> Optional[Tuple[MTFAnalysis, pd.DataFrame]]:
    """
    Build MTFAnalysis from historical data sliced up to current_time.
    
    This ensures no look-ahead bias - only data available at that moment is used.
    """
    timeframes = get_timeframes(trading_mode)
    htf_tf = timeframes["htf"]
    mtf_tf = timeframes["mtf"]
    ltf_tf = timeframes["ltf"]
    
    htf_ohlc = _slice_ohlc_until(all_ohlc.get(htf_tf), current_time)
    mtf_ohlc = _slice_ohlc_until(all_ohlc.get(mtf_tf), current_time)
    ltf_ohlc = _slice_ohlc_until(all_ohlc.get(ltf_tf), current_time)
    
    if len(htf_ohlc) < min_bars or len(mtf_ohlc) < min_bars or len(ltf_ohlc) < min_bars:
        return None
    
    mtf_analysis = analyze_mtf_from_ohlc(
        htf_ohlc=htf_ohlc,
        mtf_ohlc=mtf_ohlc,
        ltf_ohlc=ltf_ohlc,
        trading_mode=trading_mode
    )
    
    if mtf_analysis is None:
        return None
    
    return mtf_analysis, ltf_ohlc


def _simulate_trade(
    ltf: pd.DataFrame,
    signal: Signal,
    signal_index: int,
    trading_mode: TradingMode,
    max_bars_open: Optional[int] = None
) -> Optional[TradeResult]:
    """
    Simulate a trade by walking forward through LTF bars after signal.
    
    Conservative assumption: SL is checked before TP within each bar.
    """
    direction = signal.signal_type
    entry_price = signal.entry_price
    if entry_price is None:
        entry_price = (signal.entry_zone[0] + signal.entry_zone[1]) / 2.0
    stop_loss = signal.stop_loss
    tp1 = signal.tp1
    tp2 = signal.tp2
    
    if signal_index >= len(ltf) - 1:
        return None
    
    entry_time = ltf.loc[signal_index, 'time']
    
    if direction == "BUY":
        def hit_sl(bar): return bar['low'] <= stop_loss
        def hit_tp1(bar): return bar['high'] >= tp1
        def hit_tp2(bar): return bar['high'] >= tp2
    else:
        def hit_sl(bar): return bar['high'] >= stop_loss
        def hit_tp1(bar): return bar['low'] <= tp1
        def hit_tp2(bar): return bar['low'] <= tp2
    
    outcome = None
    exit_price = None
    exit_time = None
    exit_index = None
    
    start = signal_index + 1
    end = len(ltf)
    
    if max_bars_open is not None:
        end = min(end, start + max_bars_open)
    
    for i in range(start, end):
        bar = ltf.loc[i]
        
        if hit_sl(bar):
            outcome = "SL"
            exit_price = stop_loss
            exit_time = bar['time']
            exit_index = i
            break
        
        if hit_tp2(bar):
            outcome = "TP2"
            exit_price = tp2
            exit_time = bar['time']
            exit_index = i
            break
        
        if hit_tp1(bar):
            outcome = "TP1"
            exit_price = tp1
            exit_time = bar['time']
            exit_index = i
            break
    
    if outcome is None:
        last_idx = min(end - 1, len(ltf) - 1)
        outcome = "EXPIRED"
        exit_price = float(ltf.loc[last_idx, 'close'])
        exit_time = ltf.loc[last_idx, 'time']
        exit_index = last_idx
    
    risk = abs(entry_price - stop_loss)
    if risk < 1e-10:
        return None
    
    if outcome == "SL":
        r_mult = -1.0
    elif outcome == "TP1":
        if direction == "BUY":
            r_mult = (tp1 - entry_price) / risk
        else:
            r_mult = (entry_price - tp1) / risk
    elif outcome == "TP2":
        if direction == "BUY":
            r_mult = (tp2 - entry_price) / risk
        else:
            r_mult = (entry_price - tp2) / risk
    else:
        if direction == "BUY":
            r_mult = (exit_price - entry_price) / risk
        else:
            r_mult = (entry_price - exit_price) / risk
    
    bars_held = exit_index - signal_index if exit_index else 0
    
    return TradeResult(
        symbol=signal.symbol,
        trading_mode=trading_mode,
        direction=direction,
        entry_time=entry_time,
        entry_price=entry_price,
        stop_loss=stop_loss,
        tp1=tp1,
        tp2=tp2,
        exit_time=exit_time,
        exit_price=exit_price,
        outcome=outcome,
        risk_multiple=round(r_mult, 3),
        bars_held=bars_held,
        confluence_score=signal.confluence_score,
        confluence_factors=signal.confluence_factors,
        signal=signal
    )


def _compute_performance_metrics(trades: List[TradeResult]) -> Dict[str, float]:
    """
    Compute performance metrics from trade results.
    
    Uses R-multiples for position-size-independent analysis.
    """
    if not trades:
        return {
            "num_trades": 0,
            "win_rate": 0.0,
            "tp1_rate": 0.0,
            "tp2_rate": 0.0,
            "avg_winner": 0.0,
            "avg_loser": 0.0,
            "profit_factor": 0.0,
            "expectancy": 0.0,
            "total_r": 0.0,
            "max_drawdown": 0.0,
            "avg_bars_held": 0.0,
        }
    
    rs = np.array([t.risk_multiple for t in trades])
    
    wins_mask = rs > 0
    losses_mask = rs < 0
    
    num_trades = len(trades)
    wins = rs[wins_mask]
    losses = rs[losses_mask]
    
    win_rate = len(wins) / num_trades if num_trades else 0.0
    
    tp1_hits = sum(1 for t in trades if t.outcome == "TP1")
    tp2_hits = sum(1 for t in trades if t.outcome == "TP2")
    sl_hits = sum(1 for t in trades if t.outcome == "SL")
    
    tp1_rate = tp1_hits / num_trades if num_trades else 0.0
    tp2_rate = tp2_hits / num_trades if num_trades else 0.0
    
    avg_winner = float(wins.mean()) if len(wins) else 0.0
    avg_loser = float(abs(losses.mean())) if len(losses) else 0.0
    
    gross_profit = float(wins.sum()) if len(wins) else 0.0
    gross_loss = float(abs(losses.sum())) if len(losses) else 0.0
    
    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    else:
        profit_factor = float('inf') if gross_profit > 0 else 0.0
    
    total_r = float(rs.sum())
    expectancy = total_r / num_trades if num_trades else 0.0
    
    equity_curve = np.cumsum(rs)
    peaks = np.maximum.accumulate(equity_curve)
    drawdowns = peaks - equity_curve
    max_dd = float(drawdowns.max()) if len(drawdowns) else 0.0
    
    avg_bars = float(np.mean([t.bars_held for t in trades]))
    
    return {
        "num_trades": float(num_trades),
        "win_rate": round(win_rate, 4),
        "tp1_rate": round(tp1_rate, 4),
        "tp2_rate": round(tp2_rate, 4),
        "avg_winner": round(avg_winner, 3),
        "avg_loser": round(avg_loser, 3),
        "profit_factor": round(profit_factor, 3) if profit_factor != float('inf') else float('inf'),
        "expectancy": round(expectancy, 3),
        "total_r": round(total_r, 3),
        "max_drawdown": round(max_dd, 3),
        "avg_bars_held": round(avg_bars, 1),
    }


def _run_symbol_backtest(
    symbol: str,
    config: BacktestConfig
) -> List[TradeResult]:
    """Run backtest for a single symbol."""
    timeframes = get_timeframes(config.trading_mode)
    htf_tf = timeframes["htf"]
    mtf_tf = timeframes["mtf"]
    ltf_tf = timeframes["ltf"]
    
    all_ohlc: Dict[str, pd.DataFrame] = {}
    for tf in [htf_tf, mtf_tf, ltf_tf]:
        df = _load_historical_ohlc(symbol, tf, bars=2000)
        if df is None or df.empty:
            logger.error(f"Failed to load {tf} data for {symbol}")
            return []
        all_ohlc[tf] = df
    
    ltf = all_ohlc[ltf_tf].copy()
    
    if config.start_time:
        ltf = ltf[ltf['time'] >= config.start_time]
    if config.end_time:
        ltf = ltf[ltf['time'] <= config.end_time]
    
    ltf = ltf.sort_values('time').reset_index(drop=True)
    
    if len(ltf) < config.min_bars_history:
        logger.warning(f"Insufficient data for {symbol}: {len(ltf)} bars")
        return []
    
    pip_value = get_pip_value(symbol)
    pip_size = get_pip_size(symbol)
    
    trades: List[TradeResult] = []
    last_trade_exit_idx = -1
    
    logger.info(f"[{symbol}] Starting backtest: {len(ltf)} bars from {ltf['time'].iloc[0]} to {ltf['time'].iloc[-1]}")
    
    for idx in range(config.min_bars_history, len(ltf), config.step_size):
        if idx <= last_trade_exit_idx:
            continue
        
        current_time = ltf.loc[idx, 'time']
        
        result = _build_mtf_analysis_at_bar(
            all_ohlc=all_ohlc,
            trading_mode=config.trading_mode,
            current_time=current_time,
            min_bars=config.min_bars_history
        )
        
        if result is None:
            continue
        
        mtf_analysis, ltf_slice = result
        
        signal = generate_signal_from_analysis(
            symbol=symbol,
            trading_mode=config.trading_mode,
            account_balance=config.account_balance,
            mtf_analysis=mtf_analysis,
            risk_percent=config.risk_percent,
            min_confluence=config.min_confluence,
            min_rr=config.min_rr,
            pip_value=pip_value,
            pip_size=pip_size,
            using_default_balance=False,
            require_liquidity_sweep=config.require_liquidity_sweep,
            require_htf_bias_alignment=config.require_htf_bias_alignment,
            skip_freshness_check=True,
            allow_trend_following=config.allow_trend_following,
            allow_extreme_zone_entries=config.allow_extreme_zone_entries,
            allow_near_zone=config.allow_near_zone,
            skip_mitigation_check=config.skip_mitigation_check,
            # IDM (Inducement) SMC settings
            require_idm_sweep=config.require_idm_sweep,
            require_entry_after_sweep=config.require_entry_after_sweep,
            require_entry_after_displacement=config.require_entry_after_displacement,
        )
        
        if signal is None:
            continue
        
        trade_result = _simulate_trade(
            ltf=ltf,
            signal=signal,
            signal_index=idx,
            trading_mode=config.trading_mode,
            max_bars_open=config.max_bars_open
        )
        
        if trade_result is not None:
            trades.append(trade_result)
            last_trade_exit_idx = idx + trade_result.bars_held
            logger.debug(
                f"[{symbol}] Trade {len(trades)}: {trade_result.direction} -> {trade_result.outcome} "
                f"({trade_result.risk_multiple:+.2f}R) @ {trade_result.entry_time}"
            )
    
    logger.info(f"[{symbol}] Backtest complete: {len(trades)} trades")
    return trades


def run_backtest(config: BacktestConfig) -> BacktestResult:
    """
    Run a complete backtest across all configured symbols.
    
    This is the main entry point for backtesting.
    """
    all_trades: List[TradeResult] = []
    per_symbol_trades: Dict[str, List[TradeResult]] = {}
    
    for symbol in config.symbols:
        logger.info(f"Backtesting {symbol}...")
        symbol_trades = _run_symbol_backtest(symbol, config)
        per_symbol_trades[symbol] = symbol_trades
        all_trades.extend(symbol_trades)
    
    summary = _compute_performance_metrics(all_trades)
    per_symbol_summary = {
        symbol: _compute_performance_metrics(trades)
        for symbol, trades in per_symbol_trades.items()
    }
    
    equity_curve = [0.0]
    for trade in sorted(all_trades, key=lambda t: t.exit_time):
        equity_curve.append(equity_curve[-1] + trade.risk_multiple)
    
    return BacktestResult(
        config=config,
        trades=all_trades,
        summary=summary,
        per_symbol=per_symbol_summary,
        equity_curve=equity_curve
    )


def export_trades_to_csv(
    result: BacktestResult,
    filepath: str = "backtest_trades.csv"
) -> None:
    """Export trade results to CSV file."""
    if not result.trades:
        logger.warning("No trades to export")
        return
    
    os.makedirs(os.path.dirname(filepath) if os.path.dirname(filepath) else '.', exist_ok=True)
    
    with open(filepath, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow([
            'Symbol', 'Direction', 'Entry Time', 'Entry Price',
            'Stop Loss', 'TP1', 'TP2', 'Exit Time', 'Exit Price',
            'Outcome', 'R-Multiple', 'Bars Held', 'Confluence Score',
            'Confluence Factors'
        ])
        
        for trade in result.trades:
            writer.writerow([
                trade.symbol,
                trade.direction,
                trade.entry_time.isoformat() if trade.entry_time else '',
                f"{trade.entry_price:.5f}",
                f"{trade.stop_loss:.5f}",
                f"{trade.tp1:.5f}",
                f"{trade.tp2:.5f}",
                trade.exit_time.isoformat() if trade.exit_time else '',
                f"{trade.exit_price:.5f}",
                trade.outcome,
                f"{trade.risk_multiple:+.3f}",
                trade.bars_held,
                trade.confluence_score,
                '; '.join(trade.confluence_factors)
            ])
    
    logger.info(f"Exported {len(result.trades)} trades to {filepath}")


def print_backtest_summary(result: BacktestResult) -> None:
    """Print a formatted summary of backtest results."""
    print("\n" + "=" * 60)
    print("BACKTEST RESULTS SUMMARY")
    print("=" * 60)
    
    s = result.summary
    print(f"\nTotal Trades:     {int(s['num_trades'])}")
    print(f"Win Rate:         {s['win_rate']*100:.1f}%")
    print(f"TP1 Rate:         {s['tp1_rate']*100:.1f}%")
    print(f"TP2 Rate:         {s['tp2_rate']*100:.1f}%")
    print(f"Avg Winner:       {s['avg_winner']:+.2f}R")
    print(f"Avg Loser:        {s['avg_loser']:.2f}R")
    print(f"Profit Factor:    {s['profit_factor']:.2f}")
    print(f"Expectancy:       {s['expectancy']:+.3f}R per trade")
    print(f"Total R:          {s['total_r']:+.2f}R")
    print(f"Max Drawdown:     {s['max_drawdown']:.2f}R")
    print(f"Avg Bars Held:    {s['avg_bars_held']:.1f}")
    
    if result.per_symbol:
        print("\n" + "-" * 40)
        print("PER-SYMBOL BREAKDOWN")
        print("-" * 40)
        
        for symbol, stats in result.per_symbol.items():
            print(f"\n{symbol}:")
            print(f"  Trades: {int(stats['num_trades'])}, "
                  f"Win Rate: {stats['win_rate']*100:.1f}%, "
                  f"Total R: {stats['total_r']:+.2f}, "
                  f"Expectancy: {stats['expectancy']:+.3f}R")
    
    print("\n" + "=" * 60)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s'
    )
    
    config = BacktestConfig(
        symbols=["XAUUSD"],
        trading_mode=TradingMode.INTRADAY,
        account_balance=10000.0,
        risk_percent=1.0,
        min_confluence=3,
        min_rr=SMC_MIN_RR_RATIO,
        max_bars_open=100,
        step_size=5,
        min_bars_history=200
    )
    
    result = run_backtest(config)
    print_backtest_summary(result)
    export_trades_to_csv(result, "backtest_results/trades.csv")
