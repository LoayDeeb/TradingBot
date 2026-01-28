"""
Feature Analyzer Module

Analyzes signal features to identify which correlate with winning trades.
Provides feature importance, gate performance, and confluence factor analysis.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from models import Signal, SignalOutcome
from database import get_signals_with_outcomes
from feature_snapshot import extract_ml_features

logger = logging.getLogger(__name__)


@dataclass
class FeatureImportance:
    """Feature importance analysis result."""
    feature_name: str
    win_rate_when_high: float
    win_rate_when_low: float
    lift: float  # Difference between high and low
    correlation: float  # Correlation with win outcome
    sample_size: int


@dataclass
class GatePerformance:
    """Gate performance analysis result."""
    gate_name: str
    pass_count: int
    fail_count: int
    win_rate_when_passed: float
    win_rate_when_failed: float
    lift: float
    recommendation: Optional[str]


@dataclass
class ConfluenceFactorPerformance:
    """Confluence factor performance analysis result."""
    factor_name: str
    presence_count: int
    absence_count: int
    win_rate_when_present: float
    win_rate_when_absent: float
    lift: float


def analyze_feature_importance(
    days: int = 30,
    symbol: Optional[str] = None,
    min_samples: int = 20,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
) -> List[FeatureImportance]:
    """
    Analyze which features correlate most strongly with winning trades.
    
    For each numeric feature, splits signals into "high" and "low" buckets
    (above/below median) and calculates win rate for each bucket.
    
    Args:
        days: Number of days to analyze
        symbol: Filter by symbol (None = all)
        min_samples: Minimum samples required for analysis
    
    Returns:
        List of FeatureImportance sorted by absolute lift
    """
    # Get signals with outcomes (exclude pending/expired)
    outcome_filter = [SignalOutcome.WIN, SignalOutcome.LOSS]
    signals = get_signals_with_outcomes(
        days=days,
        outcome_filter=outcome_filter,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )
    
    if len(signals) < min_samples:
        logger.warning(f"Insufficient samples ({len(signals)} < {min_samples})")
        return []
    
    # Extract features from each signal
    feature_data: Dict[str, List[Tuple[float, bool]]] = defaultdict(list)
    
    for signal in signals:
        if not signal.feature_snapshot:
            continue
        
        is_win = signal.outcome == SignalOutcome.WIN
        features = extract_ml_features(signal.feature_snapshot)
        
        for name, value in features.items():
            if isinstance(value, (int, float)) and value is not None:
                feature_data[name].append((float(value), is_win))
    
    # Analyze each feature
    results: List[FeatureImportance] = []
    
    for feature_name, data in feature_data.items():
        if len(data) < min_samples:
            continue
        
        # Sort by value and find median
        sorted_data = sorted(data, key=lambda x: x[0])
        median_idx = len(sorted_data) // 2
        
        low_bucket = sorted_data[:median_idx]
        high_bucket = sorted_data[median_idx:]
        
        if not low_bucket or not high_bucket:
            continue
        
        # Calculate win rates
        low_wins = sum(1 for _, is_win in low_bucket if is_win)
        high_wins = sum(1 for _, is_win in high_bucket if is_win)
        
        low_win_rate = (low_wins / len(low_bucket)) * 100 if low_bucket else 0
        high_win_rate = (high_wins / len(high_bucket)) * 100 if high_bucket else 0
        
        lift = high_win_rate - low_win_rate
        
        # Calculate correlation
        values = [v for v, _ in data]
        outcomes = [1.0 if w else 0.0 for _, w in data]
        correlation = _calculate_correlation(values, outcomes)
        
        results.append(FeatureImportance(
            feature_name=feature_name,
            win_rate_when_high=round(high_win_rate, 2),
            win_rate_when_low=round(low_win_rate, 2),
            lift=round(lift, 2),
            correlation=round(correlation, 4),
            sample_size=len(data),
        ))
    
    # Sort by absolute lift
    results.sort(key=lambda x: abs(x.lift), reverse=True)
    
    return results


def analyze_gate_performance(
    days: int = 30,
    symbol: Optional[str] = None,
    min_samples: int = 10,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
) -> List[GatePerformance]:
    """
    Analyze which gates correlate with winning trades.
    
    For each gate, calculates win rate when the gate passed vs failed.
    
    Args:
        days: Number of days to analyze
        symbol: Filter by symbol
        min_samples: Minimum samples required
    
    Returns:
        List of GatePerformance sorted by lift
    """
    outcome_filter = [SignalOutcome.WIN, SignalOutcome.LOSS]
    signals = get_signals_with_outcomes(
        days=days,
        outcome_filter=outcome_filter,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )
    
    if len(signals) < min_samples:
        return []
    
    # Aggregate gate results
    gate_data: Dict[str, Dict[str, List[bool]]] = defaultdict(
        lambda: {"passed": [], "failed": []}
    )
    
    for signal in signals:
        if not signal.feature_snapshot:
            continue
        
        is_win = signal.outcome == SignalOutcome.WIN
        gates = signal.feature_snapshot.get("gates", [])
        
        for gate in gates:
            name = gate.get("name", "unknown")
            passed = gate.get("passed", False)
            
            if passed:
                gate_data[name]["passed"].append(is_win)
            else:
                gate_data[name]["failed"].append(is_win)
    
    # Analyze each gate
    results: List[GatePerformance] = []
    
    for gate_name, data in gate_data.items():
        passed_list = data["passed"]
        failed_list = data["failed"]
        
        if len(passed_list) < min_samples // 2:
            continue
        
        pass_wins = sum(1 for w in passed_list if w)
        fail_wins = sum(1 for w in failed_list if w)
        
        pass_win_rate = (pass_wins / len(passed_list)) * 100 if passed_list else 0
        fail_win_rate = (fail_wins / len(failed_list)) * 100 if failed_list else 0
        
        lift = pass_win_rate - fail_win_rate
        
        # Generate recommendation
        recommendation = None
        if len(passed_list) > len(failed_list) * 5 and pass_win_rate < 50:
            recommendation = f"Consider making {gate_name} stricter - high pass rate with low win rate"
        elif len(failed_list) > len(passed_list) * 2 and fail_win_rate > 40:
            recommendation = f"Consider relaxing {gate_name} - blocking many potentially good signals"
        
        results.append(GatePerformance(
            gate_name=gate_name,
            pass_count=len(passed_list),
            fail_count=len(failed_list),
            win_rate_when_passed=round(pass_win_rate, 2),
            win_rate_when_failed=round(fail_win_rate, 2),
            lift=round(lift, 2),
            recommendation=recommendation,
        ))
    
    results.sort(key=lambda x: abs(x.lift), reverse=True)
    
    return results


def analyze_confluence_factors(
    days: int = 30,
    symbol: Optional[str] = None,
    min_samples: int = 10,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
) -> List[ConfluenceFactorPerformance]:
    """
    Analyze which confluence factors correlate with winning trades.
    
    Args:
        days: Number of days to analyze
        symbol: Filter by symbol
        min_samples: Minimum samples required
    
    Returns:
        List of ConfluenceFactorPerformance sorted by lift
    """
    outcome_filter = [SignalOutcome.WIN, SignalOutcome.LOSS]
    signals = get_signals_with_outcomes(
        days=days,
        outcome_filter=outcome_filter,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )
    
    if len(signals) < min_samples:
        return []
    
    # Collect all unique factors
    all_factors: set = set()
    for signal in signals:
        all_factors.update(signal.confluence_factors or [])
    
    # Analyze each factor
    results: List[ConfluenceFactorPerformance] = []
    
    for factor in all_factors:
        present_wins = 0
        present_total = 0
        absent_wins = 0
        absent_total = 0
        
        for signal in signals:
            is_win = signal.outcome == SignalOutcome.WIN
            has_factor = factor in (signal.confluence_factors or [])
            
            if has_factor:
                present_total += 1
                if is_win:
                    present_wins += 1
            else:
                absent_total += 1
                if is_win:
                    absent_wins += 1
        
        if present_total < min_samples // 2:
            continue
        
        present_win_rate = (present_wins / present_total) * 100 if present_total else 0
        absent_win_rate = (absent_wins / absent_total) * 100 if absent_total else 0
        
        lift = present_win_rate - absent_win_rate
        
        results.append(ConfluenceFactorPerformance(
            factor_name=factor,
            presence_count=present_total,
            absence_count=absent_total,
            win_rate_when_present=round(present_win_rate, 2),
            win_rate_when_absent=round(absent_win_rate, 2),
            lift=round(lift, 2),
        ))
    
    results.sort(key=lambda x: abs(x.lift), reverse=True)
    
    return results


def get_analytics_summary(
    days: int = 30,
    symbol: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Get a comprehensive analytics summary.
    
    Returns:
        Dict containing feature importance, gate performance, and confluence analysis
    """
    from outcome_tracker import get_outcome_summary
    
    # Get outcome summary
    outcome_summary = get_outcome_summary(days=days, start_date=start_date, end_date=end_date)

    # Snapshot coverage
    all_signals = get_signals_with_outcomes(
        days=days,
        outcome_filter=None,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )
    snapshot_total = len(all_signals)
    snapshot_with_data = sum(1 for s in all_signals if s.feature_snapshot)
    snapshot_coverage_pct = (
        round(snapshot_with_data / snapshot_total * 100, 2)
        if snapshot_total > 0 else 0.0
    )
    warnings: List[str] = []
    if snapshot_total > 0 and snapshot_coverage_pct < 95.0:
        warnings.append(
            f"Low feature snapshot coverage: {snapshot_coverage_pct:.1f}% "
            f"({snapshot_with_data}/{snapshot_total})"
        )

    # Get feature importance (top 10)
    feature_importance = analyze_feature_importance(
        days=days,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )[:10]
    
    # Get gate performance
    gate_performance = analyze_gate_performance(
        days=days,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )
    
    # Get confluence factors
    confluence_performance = analyze_confluence_factors(
        days=days,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )
    
    # Find pain points (features that predict losses)
    pain_points = [
        f for f in feature_importance
        if f.lift < -10  # More than 10% lower win rate when high
    ]
    
    # Find strengths (features that predict wins)
    strengths = [
        f for f in feature_importance
        if f.lift > 10  # More than 10% higher win rate when high
    ]
    
    return {
        "period_days": days,
        "symbol": symbol,
        "outcomes": outcome_summary,
        "snapshot_coverage": {
            "total": snapshot_total,
            "with_snapshot": snapshot_with_data,
            "coverage_pct": snapshot_coverage_pct,
        },
        "warnings": warnings,
        "top_predictive_features": [
            {
                "name": f.feature_name,
                "win_rate_high": f.win_rate_when_high,
                "win_rate_low": f.win_rate_when_low,
                "lift": f.lift,
                "correlation": f.correlation,
            }
            for f in feature_importance[:5]
        ],
        "pain_points": [
            {
                "name": f.feature_name,
                "issue": f"High values reduce win rate by {abs(f.lift):.1f}%",
                "correlation": f.correlation,
            }
            for f in pain_points[:3]
        ],
        "strengths": [
            {
                "name": f.feature_name,
                "benefit": f"High values increase win rate by {f.lift:.1f}%",
                "correlation": f.correlation,
            }
            for f in strengths[:3]
        ],
        "gate_recommendations": [
            {
                "gate": g.gate_name,
                "recommendation": g.recommendation,
                "lift": g.lift,
            }
            for g in gate_performance
            if g.recommendation
        ][:3],
        "best_confluence_factors": [
            {
                "factor": c.factor_name,
                "win_rate_when_present": c.win_rate_when_present,
                "lift": c.lift,
            }
            for c in confluence_performance[:3]
        ],
    }


def export_for_ai_analysis(
    days: int = 30,
    outcome_filter: Optional[List[SignalOutcome]] = None,
    symbol: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Export signal data in a format optimized for AI analysis.
    
    Returns a dict containing:
    - Summary statistics
    - Data dictionary explaining fields
    - Full signal data with feature snapshots
    
    Args:
        days: Number of days to export
        outcome_filter: Filter by outcomes (None = all closed)
        symbol: Filter by symbol
    
    Returns:
        Dict ready for JSON export
    """
    if outcome_filter is None:
        outcome_filter = [SignalOutcome.WIN, SignalOutcome.LOSS, SignalOutcome.BREAKEVEN]
    
    signals = get_signals_with_outcomes(
        days=days,
        outcome_filter=outcome_filter,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )
    
    # Build export
    export = {
        "metadata": {
            "export_date": __import__("datetime").datetime.now().isoformat(),
            "period_days": days,
            "symbol_filter": symbol,
            "outcome_filter": [o.value for o in outcome_filter],
            "total_signals": len(signals),
        },
        "summary": get_analytics_summary(
            days=days,
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
        ),
        "data_dictionary": {
            "signal": {
                "symbol": "Trading symbol (e.g., EURUSD)",
                "type": "BUY or SELL",
                "entry_price": "Price at which trade was entered",
                "stop_loss": "Stop loss price",
                "tp1": "First take profit target",
                "tp2": "Second take profit target",
                "risk_reward": "Expected risk:reward ratio",
            },
            "zone": {
                "type": "premium or discount",
                "source": "order_block, fvg, or inverse_fvg",
                "touches": "Number of times price touched zone",
                "is_fresh": "True if zone never touched before",
            },
            "market": {
                "price_position_pct": "Price position in dealing range (0=discount, 1=premium)",
                "session": "Trading session (london, new_york, asia)",
                "htf_bias": "Higher timeframe bias (1=bullish, -1=bearish)",
            },
            "displacement": {
                "score": "Displacement quality score (0-1)",
                "body_ratio": "Candle body / total range",
                "fvg_created": "Whether FVG was created",
            },
            "outcome": {
                "result": "win, loss, breakeven, expired",
                "rr_achieved": "Actual R:R achieved",
                "pnl": "Profit/loss in account currency",
            },
        },
        "signals": [],
    }
    
    for signal in signals:
        signal_data = {
            "id": signal.db_id,
            "timestamp": signal.timestamp.isoformat() if signal.timestamp else None,
            "symbol": signal.symbol,
            "type": signal.signal_type,
            "entry_zone": list(signal.entry_zone),
            "entry_price": signal.entry_price,
            "stop_loss": signal.stop_loss,
            "tp1": signal.tp1,
            "tp2": signal.tp2,
            "risk_reward": signal.risk_reward,
            "confluence_score": signal.confluence_score,
            "confluence_factors": signal.confluence_factors,
            "outcome": signal.outcome.value if signal.outcome else None,
            "outcome_pnl": signal.outcome_pnl,
            "outcome_rr_achieved": signal.outcome_rr_achieved,
            "outcome_details": signal.outcome_details,
            "feature_snapshot": signal.feature_snapshot,
        }
        export["signals"].append(signal_data)
    
    return export


def _calculate_correlation(x: List[float], y: List[float]) -> float:
    """Calculate Pearson correlation coefficient."""
    if len(x) != len(y) or len(x) < 2:
        return 0.0
    
    n = len(x)
    mean_x = sum(x) / n
    mean_y = sum(y) / n
    
    var_x = sum((xi - mean_x) ** 2 for xi in x)
    var_y = sum((yi - mean_y) ** 2 for yi in y)
    
    if var_x == 0 or var_y == 0:
        return 0.0
    
    covar = sum((x[i] - mean_x) * (y[i] - mean_y) for i in range(n))
    
    return covar / ((var_x * var_y) ** 0.5)
