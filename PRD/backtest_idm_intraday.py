"""
IDM Intraday Backtest

Forward-walks historical data and evaluates IDM intraday intents.
"""

import logging
import csv
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Dict, Optional, Tuple

import numpy as np
import pandas as pd

from config import TradingMode, get_timeframes, MARKET_SESSIONS
from data_fetcher import fetch_ohlc, ensure_mt5_initialized, get_mt5_version
from mtf_analyzer import analyze_mtf_from_ohlc, MTFAnalysis
from idm_intraday import generate_idm_intraday_intent_with_reason, IDMIntent

logger = logging.getLogger(__name__)


@dataclass
class IDMBacktestConfig:
    symbols: List[str]
    trading_mode: TradingMode
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    step_size: int = 5
    min_bars_history: int = 200
    max_bars_open: Optional[int] = 100
    require_reclaim: bool = False
    max_minutes_after_sweep: int = 120
    bars: int = 2000
    max_steps: Optional[int] = None
    progress_interval_steps: int = 200


@dataclass
class IDMTradeResult:
    symbol: str
    direction: str
    entry_time: datetime
    entry_price: float
    stop_loss: float
    tp1: float
    tp2: Optional[float]
    exit_time: datetime
    exit_price: float
    outcome: str
    risk_multiple: float
    bars_held: int
    session: str


@dataclass
class IDMBacktestResult:
    config: IDMBacktestConfig
    trades: List[IDMTradeResult]
    summary: Dict[str, float]
    session_breakdown: Dict[str, Dict[str, float]] = field(default_factory=dict)


def _get_price_columns(ohlc: pd.DataFrame) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    high_col = "high" if "high" in ohlc.columns else ("High" if "High" in ohlc.columns else None)
    low_col = "low" if "low" in ohlc.columns else ("Low" if "Low" in ohlc.columns else None)
    close_col = "close" if "close" in ohlc.columns else ("Close" if "Close" in ohlc.columns else None)
    return high_col, low_col, close_col


def _load_historical_ohlc(symbol: str, timeframe: str, bars: int) -> Optional[pd.DataFrame]:
    logger.info(f"[{symbol}] Fetching {timeframe} ({bars} bars)...")
    df = fetch_ohlc(symbol, timeframe, bars=bars)
    if df is None or df.empty:
        logger.warning(f"Failed to load data for {symbol} {timeframe}")
        return None
    if "time" in df.columns and not pd.api.types.is_datetime64_any_dtype(df["time"]):
        df["time"] = pd.to_datetime(df["time"], utc=True, errors="coerce")
    df = df.sort_values("time").reset_index(drop=True)
    return df


def _slice_ohlc_until(df: pd.DataFrame, current_time: datetime) -> pd.DataFrame:
    if df is None or df.empty or "time" not in df.columns:
        return pd.DataFrame()
    return df[df["time"] <= current_time].copy()


def _build_mtf_analysis_at_bar(
    all_ohlc: Dict[str, pd.DataFrame],
    trading_mode: TradingMode,
    current_time: datetime,
    min_bars: int,
) -> Optional[MTFAnalysis]:
    timeframes = get_timeframes(trading_mode)
    htf_ohlc = _slice_ohlc_until(all_ohlc.get(timeframes["htf"]), current_time)
    mtf_ohlc = _slice_ohlc_until(all_ohlc.get(timeframes["mtf"]), current_time)
    ltf_ohlc = _slice_ohlc_until(all_ohlc.get(timeframes["ltf"]), current_time)

    if len(htf_ohlc) < min_bars or len(mtf_ohlc) < min_bars or len(ltf_ohlc) < min_bars:
        return None

    return analyze_mtf_from_ohlc(
        htf_ohlc=htf_ohlc,
        mtf_ohlc=mtf_ohlc,
        ltf_ohlc=ltf_ohlc,
        trading_mode=trading_mode,
        symbol=None,
        use_cache=False,
    )


def _classify_session(entry_time: datetime) -> str:
    hour = entry_time.hour
    for name, window in MARKET_SESSIONS.items():
        if window["start"] <= hour < window["end"]:
            return name
    return "off_hours"


def _simulate_trade(
    ltf: pd.DataFrame,
    intent: IDMIntent,
    signal_index: int,
    max_bars_open: Optional[int],
) -> Optional[IDMTradeResult]:
    high_col, low_col, close_col = _get_price_columns(ltf)
    if high_col is None or low_col is None or close_col is None:
        return None

    entry_price = intent.entry_price
    stop_loss = intent.stop_loss
    tp1 = intent.targets[0].price if intent.targets else None
    tp2 = intent.targets[1].price if len(intent.targets) > 1 else None
    if tp1 is None:
        return None

    if signal_index >= len(ltf) - 1:
        return None

    entry_time = ltf.loc[signal_index, "time"]
    direction = 1 if intent.direction == "LONG" else -1

    outcome = None
    exit_price = None
    exit_time = None
    exit_index = None

    start = signal_index + 1
    end = len(ltf)
    if max_bars_open is not None:
        end = min(end, start + max_bars_open)

    for idx in range(start, end):
        bar = ltf.loc[idx]
        bar_high = bar.get(high_col)
        bar_low = bar.get(low_col)
        bar_close = bar.get(close_col)
        if pd.isna(bar_high) or pd.isna(bar_low) or pd.isna(bar_close):
            continue

        if direction == 1:
            if bar_low <= stop_loss:
                outcome = "SL"
                exit_price = stop_loss
                exit_time = bar["time"]
                exit_index = idx
                break
            if tp2 is not None and bar_high >= tp2:
                outcome = "TP2"
                exit_price = tp2
                exit_time = bar["time"]
                exit_index = idx
                break
            if bar_high >= tp1:
                outcome = "TP1"
                exit_price = tp1
                exit_time = bar["time"]
                exit_index = idx
                break
        else:
            if bar_high >= stop_loss:
                outcome = "SL"
                exit_price = stop_loss
                exit_time = bar["time"]
                exit_index = idx
                break
            if tp2 is not None and bar_low <= tp2:
                outcome = "TP2"
                exit_price = tp2
                exit_time = bar["time"]
                exit_index = idx
                break
            if bar_low <= tp1:
                outcome = "TP1"
                exit_price = tp1
                exit_time = bar["time"]
                exit_index = idx
                break

    if outcome is None:
        last_idx = min(end - 1, len(ltf) - 1)
        outcome = "EXPIRED"
        exit_price = float(ltf.loc[last_idx, close_col])
        exit_time = ltf.loc[last_idx, "time"]
        exit_index = last_idx

    risk = abs(entry_price - stop_loss)
    if risk <= 0:
        return None

    if direction == 1:
        r_mult = (exit_price - entry_price) / risk
    else:
        r_mult = (entry_price - exit_price) / risk

    bars_held = exit_index - signal_index if exit_index is not None else 0
    session = _classify_session(entry_time)

    return IDMTradeResult(
        symbol=intent.metadata.get("symbol", "UNKNOWN"),
        direction=intent.direction,
        entry_time=entry_time,
        entry_price=entry_price,
        stop_loss=stop_loss,
        tp1=tp1,
        tp2=tp2,
        exit_time=exit_time,
        exit_price=exit_price,
        outcome=outcome,
        risk_multiple=round(float(r_mult), 3),
        bars_held=bars_held,
        session=session,
    )


def _compute_metrics(trades: List[IDMTradeResult]) -> Dict[str, float]:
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
    wins = rs[rs > 0]
    losses = rs[rs < 0]

    num_trades = len(trades)
    win_rate = len(wins) / num_trades if num_trades else 0.0
    tp1_rate = sum(1 for t in trades if t.outcome == "TP1") / num_trades
    tp2_rate = sum(1 for t in trades if t.outcome == "TP2") / num_trades

    avg_winner = float(wins.mean()) if len(wins) else 0.0
    avg_loser = float(abs(losses.mean())) if len(losses) else 0.0

    gross_profit = float(wins.sum()) if len(wins) else 0.0
    gross_loss = float(abs(losses.sum())) if len(losses) else 0.0
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (float("inf") if gross_profit > 0 else 0.0)

    total_r = float(rs.sum())
    expectancy = total_r / num_trades if num_trades else 0.0

    equity_curve = np.cumsum(rs)
    peaks = np.maximum.accumulate(equity_curve)
    max_dd = float((peaks - equity_curve).max()) if len(equity_curve) else 0.0
    avg_bars = float(np.mean([t.bars_held for t in trades])) if trades else 0.0

    return {
        "num_trades": float(num_trades),
        "win_rate": round(win_rate, 4),
        "tp1_rate": round(tp1_rate, 4),
        "tp2_rate": round(tp2_rate, 4),
        "avg_winner": round(avg_winner, 3),
        "avg_loser": round(avg_loser, 3),
        "profit_factor": round(profit_factor, 3) if profit_factor != float("inf") else float("inf"),
        "expectancy": round(expectancy, 3),
        "total_r": round(total_r, 3),
        "max_drawdown": round(max_dd, 3),
        "avg_bars_held": round(avg_bars, 1),
    }


def _session_breakdown(trades: List[IDMTradeResult]) -> Dict[str, Dict[str, float]]:
    breakdown: Dict[str, List[IDMTradeResult]] = {}
    for trade in trades:
        breakdown.setdefault(trade.session, []).append(trade)

    return {session: _compute_metrics(session_trades) for session, session_trades in breakdown.items()}


def run_idm_backtest(config: IDMBacktestConfig) -> IDMBacktestResult:
    all_trades: List[IDMTradeResult] = []
    timeframes = get_timeframes(config.trading_mode)
    skip_reasons: Dict[str, int] = {}

    for symbol in config.symbols:
        logger.info(f"[{symbol}] Starting IDM intraday backtest")
        all_ohlc: Dict[str, pd.DataFrame] = {}
        for tf in (timeframes["htf"], timeframes["mtf"], timeframes["ltf"]):
            df = _load_historical_ohlc(symbol, tf, bars=config.bars)
            if df is None or df.empty:
                logger.error(f"Failed to load {tf} data for {symbol}")
                all_ohlc = {}
                break
            all_ohlc[tf] = df
        if all_ohlc:
            logger.info(f"[{symbol}] Data loaded (HTF/MTF/LTF)")

        if not all_ohlc:
            continue

        ltf = all_ohlc[timeframes["ltf"]].copy()
        if config.start_time:
            ltf = ltf[ltf["time"] >= config.start_time]
        if config.end_time:
            ltf = ltf[ltf["time"] <= config.end_time]
        ltf = ltf.sort_values("time").reset_index(drop=True)

        if len(ltf) < config.min_bars_history:
            logger.warning(f"Insufficient data for {symbol}: {len(ltf)} bars")
            continue

        last_trade_exit_idx = -1
        steps_run = 0
        for idx in range(config.min_bars_history, len(ltf), config.step_size):
            if idx <= last_trade_exit_idx:
                continue
            steps_run += 1
            if config.max_steps is not None and steps_run > config.max_steps:
                logger.info(f"[{symbol}] Reached max_steps={config.max_steps}, stopping early")
                break
            if steps_run % 100 == 0:
                logger.info(f"[{symbol}] Progress: step {steps_run} at {ltf.loc[idx, 'time']}")
            if steps_run <= 3:
                logger.info(f"[{symbol}] Step {steps_run} start at {ltf.loc[idx, 'time']}")

            current_time = ltf.loc[idx, "time"]
            step_start = datetime.utcnow()
            mtf_analysis = _build_mtf_analysis_at_bar(
                all_ohlc,
                config.trading_mode,
                current_time,
                config.min_bars_history,
            )
            elapsed = (datetime.utcnow() - step_start).total_seconds()
            if steps_run <= 3:
                logger.info(f"[{symbol}] Step {steps_run} analysis time: {elapsed:.2f}s")
            if mtf_analysis is None:
                skip_reasons["mtf_analysis_none"] = skip_reasons.get("mtf_analysis_none", 0) + 1
                continue

            intent, reason = generate_idm_intraday_intent_with_reason(
                symbol,
                mtf_analysis,
                require_reclaim=config.require_reclaim,
                max_minutes_after_sweep=config.max_minutes_after_sweep,
            )
            if intent is None:
                skip_reasons[reason] = skip_reasons.get(reason, 0) + 1
                continue

            trade_result = _simulate_trade(
                ltf=ltf,
                intent=intent,
                signal_index=idx,
                max_bars_open=config.max_bars_open,
            )
            if trade_result is None:
                trade_result = None

            if trade_result is not None:
                all_trades.append(trade_result)
                last_trade_exit_idx = idx + trade_result.bars_held

            if config.progress_interval_steps > 0 and steps_run % config.progress_interval_steps == 0:
                interim = _compute_metrics(all_trades)
                logger.info(
                    f"[{symbol}] Interim: trades={int(interim['num_trades'])}, "
                    f"win_rate={interim['win_rate']*100:.1f}%, "
                    f"total_r={interim['total_r']:+.2f}"
                )

    summary = _compute_metrics(all_trades)
    session_summary = _session_breakdown(all_trades)

    if skip_reasons:
        logger.info("IDM backtest skip reasons:")
        for reason, count in sorted(skip_reasons.items(), key=lambda item: item[1], reverse=True):
            logger.info(f"  {reason}: {count}")

    return IDMBacktestResult(
        config=config,
        trades=all_trades,
        summary=summary,
        session_breakdown=session_summary,
    )


def export_trades_to_csv(result: IDMBacktestResult, filepath: str) -> None:
    if not result.trades:
        logger.warning("No trades to export")
        return

    os.makedirs(os.path.dirname(filepath) if os.path.dirname(filepath) else ".", exist_ok=True)
    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "Symbol", "Direction", "Entry Time", "Entry Price",
            "Stop Loss", "TP1", "TP2", "Exit Time", "Exit Price",
            "Outcome", "R-Multiple", "Bars Held", "Session"
        ])
        for trade in result.trades:
            writer.writerow([
                trade.symbol,
                trade.direction,
                trade.entry_time.isoformat() if trade.entry_time else "",
                f"{trade.entry_price:.5f}",
                f"{trade.stop_loss:.5f}",
                f"{trade.tp1:.5f}",
                f"{trade.tp2:.5f}" if trade.tp2 is not None else "",
                trade.exit_time.isoformat() if trade.exit_time else "",
                f"{trade.exit_price:.5f}",
                trade.outcome,
                f"{trade.risk_multiple:+.3f}",
                trade.bars_held,
                trade.session,
            ])


def print_summary(result: IDMBacktestResult) -> None:
    s = result.summary
    print("\n" + "=" * 60)
    print("IDM INTRADAY BACKTEST SUMMARY")
    print("=" * 60)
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

    if result.session_breakdown:
        print("\n" + "-" * 40)
        print("SESSION BREAKDOWN")
        print("-" * 40)
        for session, stats in result.session_breakdown.items():
            print(
                f"\n{session}: Trades {int(stats['num_trades'])}, "
                f"Win Rate {stats['win_rate']*100:.1f}%, "
                f"Total R {stats['total_r']:+.2f}"
            )
    print("\n" + "=" * 60)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
    )

    if not ensure_mt5_initialized():
        logger.error("MT5 initialization failed; cannot run IDM backtest.")
    else:
        logger.info(f"MT5 version: {get_mt5_version()}")

    config = IDMBacktestConfig(
        symbols=[
            "XAUUSD",
            "XAGUSD",
            "US30_SPOT",
            "US500_SPOT",
            "GER30_SPOT",
            "USOIL",
            "US100_Spot",
            "EURUSD",
            "GBPUSD",
            "USDJPY",
        ],
        trading_mode=TradingMode.INTRADAY,
        step_size=5,
        min_bars_history=200,
        max_bars_open=100,
        bars=4000,
    )

    result = run_idm_backtest(config)
    print_summary(result)
    export_trades_to_csv(result, "backtest_results/idm_intraday_trades.csv")
