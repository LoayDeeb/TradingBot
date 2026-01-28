"""
Performance Report Module

Generates automated performance reports for Telegram.
Reports include win rate, expectancy, best/worst symbols,
top features, and parameter recommendations.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from models import SignalOutcome
from database import get_signals_with_outcomes
from outcome_tracker import get_outcome_summary
from feature_analyzer import (
    analyze_feature_importance,
    analyze_confluence_factors,
    get_analytics_summary,
)
from param_recommender import generate_recommendations, format_recommendations_telegram
from signal_scorer import get_scorer_metrics

logger = logging.getLogger(__name__)


def generate_weekly_report(days: int = 7) -> str:
    """
    Generate a weekly performance report for Telegram.
    
    Args:
        days: Number of days to include in report
    
    Returns:
        Formatted report string for Telegram
    """
    lines = ["Weekly Performance Report", "=" * 25, ""]
    
    summary = get_outcome_summary(days=days)
    
    lines.append("OVERALL PERFORMANCE")
    lines.append(f"  Total signals: {summary['total']}")
    lines.append(f"  Wins: {summary['win']} | Losses: {summary['loss']} | BE: {summary['breakeven']}")
    lines.append(f"  Win Rate: {summary['win_rate']:.1f}%")
    lines.append(f"  Avg R:R: {summary['avg_rr']:.2f}")
    lines.append(f"  Expectancy: {summary['expectancy']:.3f}R")
    lines.append(f"  Total P&L: ${summary['total_pnl']:.2f}")
    lines.append("")
    
    symbol_stats = _get_symbol_performance(days)
    if symbol_stats:
        lines.append("SYMBOL PERFORMANCE")
        sorted_symbols = sorted(
            symbol_stats.items(),
            key=lambda x: x[1]['win_rate'],
            reverse=True
        )
        for symbol, stats in sorted_symbols[:5]:
            wr = stats['win_rate']
            icon = "+" if wr >= 50 else "-"
            lines.append(f"  {icon} {symbol}: {wr:.0f}% WR ({stats['total']} trades)")
        lines.append("")
    
    conf_factors = analyze_confluence_factors(days=days)[:3]
    if conf_factors:
        lines.append("TOP CONFLUENCE FACTORS")
        for cf in conf_factors:
            lines.append(f"  - {cf.factor_name}: {cf.win_rate_when_present:.0f}% WR")
        lines.append("")
    
    recommendations = generate_recommendations(days=days)[:3]
    if recommendations:
        lines.append("RECOMMENDATIONS")
        for rec in recommendations:
            lines.append(f"  - {rec.parameter_name}: +{rec.win_rate_improvement:.1f}% WR potential")
        lines.append("")
    
    scorer_metrics = get_scorer_metrics()
    if scorer_metrics.get("status") == "ready":
        lines.append("ML SCORER STATUS")
        lines.append(f"  Accuracy: {scorer_metrics['accuracy']:.1%}")
        lines.append(f"  AUC: {scorer_metrics['auc']:.3f}")
        lines.append(f"  Training samples: {scorer_metrics['samples']}")
        lines.append("")
    
    lines.append(f"Report generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
    
    return "\n".join(lines)


def generate_daily_report() -> str:
    """
    Generate a daily performance report for Telegram.
    
    Returns:
        Formatted report string for Telegram
    """
    lines = ["Daily Performance Summary", "-" * 25, ""]
    
    summary = get_outcome_summary(days=1)
    
    lines.append(f"Signals: {summary['total']}")
    lines.append(f"Wins: {summary['win']} | Losses: {summary['loss']}")
    lines.append(f"Win Rate: {summary['win_rate']:.1f}%")
    lines.append(f"P&L: ${summary['total_pnl']:.2f}")
    
    return "\n".join(lines)


def _get_symbol_performance(days: int = 7) -> Dict[str, Dict[str, Any]]:
    """
    Get performance breakdown by symbol.
    
    Args:
        days: Number of days to analyze
    
    Returns:
        Dict mapping symbol to performance stats
    """
    outcome_filter = [SignalOutcome.WIN, SignalOutcome.LOSS]
    signals = get_signals_with_outcomes(days=days, outcome_filter=outcome_filter)
    
    symbol_stats: Dict[str, Dict[str, Any]] = {}
    
    for signal in signals:
        symbol = signal.symbol
        if symbol not in symbol_stats:
            symbol_stats[symbol] = {"wins": 0, "losses": 0, "total": 0}
        
        symbol_stats[symbol]["total"] += 1
        if signal.outcome == SignalOutcome.WIN:
            symbol_stats[symbol]["wins"] += 1
        else:
            symbol_stats[symbol]["losses"] += 1
    
    for symbol, stats in symbol_stats.items():
        if stats["total"] > 0:
            stats["win_rate"] = stats["wins"] / stats["total"] * 100
        else:
            stats["win_rate"] = 0.0
    
    return symbol_stats


def format_stats_message(days: int = 7) -> str:
    """
    Format a stats message for /stats Telegram command.
    
    Args:
        days: Number of days to include
    
    Returns:
        Formatted message string
    """
    summary = get_outcome_summary(days=days)
    
    lines = [
        f"Performance Stats ({days}d)",
        "",
        f"Signals: {summary['total']}",
        f"Wins: {summary['win']} ({summary['win_rate']:.1f}%)",
        f"Losses: {summary['loss']}",
        f"Breakeven: {summary['breakeven']}",
        f"Pending: {summary['pending']}",
        "",
        f"Avg R:R: {summary['avg_rr']:.2f}",
        f"Expectancy: {summary['expectancy']:.3f}R",
        f"Total P&L: ${summary['total_pnl']:.2f}",
    ]
    
    return "\n".join(lines)


def format_symbol_performance_message(symbol: str, days: int = 30) -> str:
    """
    Format a performance message for a specific symbol.
    
    Args:
        symbol: Trading symbol
        days: Number of days to include
    
    Returns:
        Formatted message string
    """
    outcome_filter = [SignalOutcome.WIN, SignalOutcome.LOSS, SignalOutcome.BREAKEVEN]
    signals = get_signals_with_outcomes(
        days=days,
        outcome_filter=outcome_filter,
        symbol=symbol,
    )
    
    if not signals:
        return f"No closed trades for {symbol} in the last {days} days."
    
    wins = sum(1 for s in signals if s.outcome == SignalOutcome.WIN)
    losses = sum(1 for s in signals if s.outcome == SignalOutcome.LOSS)
    total = wins + losses
    win_rate = wins / total * 100 if total > 0 else 0
    
    rr_values = [s.outcome_rr_achieved for s in signals if s.outcome_rr_achieved is not None]
    avg_rr = sum(rr_values) / len(rr_values) if rr_values else 0
    
    pnl_values = [s.outcome_pnl for s in signals if s.outcome_pnl is not None]
    total_pnl = sum(pnl_values)
    
    lines = [
        f"{symbol} Performance ({days}d)",
        "",
        f"Trades: {total}",
        f"Wins: {wins} ({win_rate:.1f}%)",
        f"Losses: {losses}",
        "",
        f"Avg R:R: {avg_rr:.2f}",
        f"Total P&L: ${total_pnl:.2f}",
    ]
    
    return "\n".join(lines)
