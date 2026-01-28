"""
Parameter Recommendation Engine

Analyzes feature distributions for wins vs losses and generates
parameter threshold change recommendations.
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from models import Signal, SignalOutcome
from database import get_signals_with_outcomes
from feature_snapshot import extract_ml_features

logger = logging.getLogger(__name__)


@dataclass
class ParameterRecommendation:
    """A recommendation for a parameter threshold change."""
    parameter_name: str
    current_value: Optional[float]
    recommended_value: float
    expected_impact: str
    confidence: str  # high, medium, low
    sample_size: int
    win_rate_improvement: float
    rationale: str


@dataclass
class ThresholdAnalysis:
    """Analysis of a feature at different threshold values."""
    feature_name: str
    thresholds: List[float]
    win_rates: List[float]
    sample_sizes: List[int]
    optimal_threshold: float
    optimal_win_rate: float


def analyze_feature_thresholds(
    feature_name: str,
    signals: List[Signal],
    num_buckets: int = 5,
) -> Optional[ThresholdAnalysis]:
    """
    Analyze win rates at different threshold values for a feature.
    
    Args:
        feature_name: Name of the feature to analyze
        signals: List of signals with outcomes
        num_buckets: Number of threshold buckets to create
    
    Returns:
        ThresholdAnalysis or None if insufficient data
    """
    values_outcomes: List[Tuple[float, bool]] = []
    
    for signal in signals:
        if not signal.feature_snapshot:
            continue
        
        features = extract_ml_features(signal.feature_snapshot)
        value = features.get(feature_name)
        
        if value is None:
            continue
        
        is_win = signal.outcome == SignalOutcome.WIN
        values_outcomes.append((float(value), is_win))
    
    if len(values_outcomes) < 20:
        return None
    
    values_outcomes.sort(key=lambda x: x[0])
    
    min_val = values_outcomes[0][0]
    max_val = values_outcomes[-1][0]
    
    if max_val <= min_val:
        return None
    
    step = (max_val - min_val) / num_buckets
    thresholds: List[float] = []
    win_rates: List[float] = []
    sample_sizes: List[int] = []
    
    for i in range(num_buckets):
        threshold = min_val + step * (i + 1)
        thresholds.append(round(threshold, 4))
        
        above = [(v, w) for v, w in values_outcomes if v >= threshold]
        if above:
            wr = sum(1 for _, w in above if w) / len(above) * 100
            win_rates.append(round(wr, 2))
            sample_sizes.append(len(above))
        else:
            win_rates.append(0.0)
            sample_sizes.append(0)
    
    valid_indices = [i for i, s in enumerate(sample_sizes) if s >= 10]
    if not valid_indices:
        return None
    
    best_idx = max(valid_indices, key=lambda i: win_rates[i])
    
    return ThresholdAnalysis(
        feature_name=feature_name,
        thresholds=thresholds,
        win_rates=win_rates,
        sample_sizes=sample_sizes,
        optimal_threshold=thresholds[best_idx],
        optimal_win_rate=win_rates[best_idx],
    )


FEATURE_TO_PARAM_MAP = {
    "displacement_score": ("DISPLACEMENT.min_score", 0.50),
    "displacement_body_ratio": ("DISPLACEMENT.min_body_ratio", 0.60),
    "displacement_atr_multiple": ("DISPLACEMENT.min_atr_multiple", 1.5),
    "confluence_score": ("min_confluence", 3),
    "risk_reward": ("SMC_MIN_RR_RATIO", 1.5),
    "zone_touches": ("max_zone_touches", 3),
    "ote_alignment_pct": ("OTE.sweet_spot_pct", 0.705),
    "gates_pass_rate": (None, None),
    "price_position_pct": ("PREMIUM_DISCOUNT.premium_threshold", 0.70),
}


def generate_recommendations(
    days: int = 30,
    symbol: Optional[str] = None,
    min_samples: int = 50,
) -> List[ParameterRecommendation]:
    """
    Generate parameter recommendations based on historical performance.
    
    Args:
        days: Number of days to analyze
        symbol: Filter by symbol
        min_samples: Minimum samples required
    
    Returns:
        List of ParameterRecommendation sorted by expected impact
    """
    outcome_filter = [SignalOutcome.WIN, SignalOutcome.LOSS]
    signals = get_signals_with_outcomes(
        days=days,
        outcome_filter=outcome_filter,
        symbol=symbol,
    )
    
    signals_with_snapshots = [s for s in signals if s.feature_snapshot]
    
    if len(signals_with_snapshots) < min_samples:
        logger.warning(
            "Insufficient data for recommendations: %d signals (need %d)",
            len(signals_with_snapshots),
            min_samples,
        )
        return []
    
    baseline_win_rate = (
        sum(1 for s in signals_with_snapshots if s.outcome == SignalOutcome.WIN)
        / len(signals_with_snapshots)
        * 100
    )
    
    recommendations: List[ParameterRecommendation] = []
    
    for feature_name, (param_name, current_value) in FEATURE_TO_PARAM_MAP.items():
        if param_name is None:
            continue
        
        analysis = analyze_feature_thresholds(feature_name, signals_with_snapshots)
        
        if analysis is None:
            continue
        
        if analysis.optimal_win_rate <= baseline_win_rate + 2:
            continue
        
        improvement = analysis.optimal_win_rate - baseline_win_rate
        
        best_idx = analysis.thresholds.index(analysis.optimal_threshold)
        sample_at_threshold = analysis.sample_sizes[best_idx]
        
        if sample_at_threshold < 15:
            confidence = "low"
        elif sample_at_threshold < 30:
            confidence = "medium"
        else:
            confidence = "high"
        
        if improvement >= 10:
            expected_impact = "high"
        elif improvement >= 5:
            expected_impact = "medium"
        else:
            expected_impact = "low"
        
        trade_off = len(signals_with_snapshots) - sample_at_threshold
        trade_off_pct = trade_off / len(signals_with_snapshots) * 100
        
        rationale = (
            f"Signals with {feature_name} >= {analysis.optimal_threshold:.3f} have "
            f"{analysis.optimal_win_rate:.1f}% win rate vs {baseline_win_rate:.1f}% baseline. "
            f"This would filter out {trade_off_pct:.0f}% of signals."
        )
        
        recommendations.append(ParameterRecommendation(
            parameter_name=param_name,
            current_value=current_value,
            recommended_value=analysis.optimal_threshold,
            expected_impact=expected_impact,
            confidence=confidence,
            sample_size=sample_at_threshold,
            win_rate_improvement=round(improvement, 2),
            rationale=rationale,
        ))
    
    recommendations.sort(key=lambda r: r.win_rate_improvement, reverse=True)
    
    return recommendations


def format_recommendations_markdown(
    recommendations: List[ParameterRecommendation],
    days: int = 30,
) -> str:
    """
    Format recommendations as markdown for display.
    
    Args:
        recommendations: List of recommendations
        days: Period analyzed
    
    Returns:
        Markdown formatted string
    """
    if not recommendations:
        return f"No parameter recommendations available for the last {days} days."
    
    lines = [
        f"# Parameter Recommendations ({days} days)",
        "",
        "Based on analysis of historical signal outcomes:",
        "",
    ]
    
    for i, rec in enumerate(recommendations, 1):
        impact_emoji = {"high": "***", "medium": "**", "low": "*"}
        confidence_emoji = {"high": "(High confidence)", "medium": "(Medium confidence)", "low": "(Low confidence)"}
        
        lines.append(f"## {i}. {rec.parameter_name}")
        lines.append("")
        if rec.current_value is not None:
            lines.append(f"- Current: `{rec.current_value}`")
        lines.append(f"- Recommended: `{rec.recommended_value:.4f}`")
        lines.append(f"- Expected improvement: +{rec.win_rate_improvement:.1f}% win rate {impact_emoji[rec.expected_impact]}")
        lines.append(f"- {confidence_emoji[rec.confidence]} (n={rec.sample_size})")
        lines.append("")
        lines.append(f"> {rec.rationale}")
        lines.append("")
    
    return "\n".join(lines)


def format_recommendations_telegram(
    recommendations: List[ParameterRecommendation],
    limit: int = 3,
) -> str:
    """
    Format recommendations for Telegram message.
    
    Args:
        recommendations: List of recommendations
        limit: Maximum recommendations to include
    
    Returns:
        Telegram formatted string
    """
    if not recommendations:
        return "No parameter recommendations available."
    
    lines = ["Parameter Recommendations:", ""]
    
    for i, rec in enumerate(recommendations[:limit], 1):
        impact_icon = "***" if rec.expected_impact == "high" else "**" if rec.expected_impact == "medium" else "*"
        lines.append(
            f"{i}. {rec.parameter_name}: "
            f"{rec.current_value} -> {rec.recommended_value:.3f} "
            f"(+{rec.win_rate_improvement:.1f}% WR) {impact_icon}"
        )
    
    return "\n".join(lines)


def get_recommendations_summary(
    days: int = 30,
    symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Get recommendations as a structured dict.
    
    Returns:
        Dict with recommendations data
    """
    recommendations = generate_recommendations(days=days, symbol=symbol)
    
    return {
        "period_days": days,
        "symbol": symbol,
        "recommendation_count": len(recommendations),
        "recommendations": [
            {
                "parameter": rec.parameter_name,
                "current": rec.current_value,
                "recommended": rec.recommended_value,
                "improvement": rec.win_rate_improvement,
                "impact": rec.expected_impact,
                "confidence": rec.confidence,
                "sample_size": rec.sample_size,
                "rationale": rec.rationale,
            }
            for rec in recommendations
        ],
    }
