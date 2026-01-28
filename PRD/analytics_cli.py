#!/usr/bin/env python3
"""
Analytics CLI

Command-line interface for viewing signal analytics and recommendations.

Usage:
    python analytics_cli.py summary [--days=N] [--symbol=X] [--start=ISO] [--end=ISO]
    python analytics_cli.py features [--days=N] [--symbol=X] [--start=ISO] [--end=ISO]
    python analytics_cli.py gates [--days=N] [--symbol=X] [--start=ISO] [--end=ISO]
    python analytics_cli.py confluence [--days=N] [--symbol=X] [--start=ISO] [--end=ISO]
    python analytics_cli.py recommendations [--days=N] [--symbol=X] [--start=ISO] [--end=ISO]
    python analytics_cli.py export [--days=N] [--symbol=X] [--start=ISO] [--end=ISO] [--format=json|ai|ai-jsonl]
    python analytics_cli.py match  # Run outcome matching
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone

from models import SignalOutcome
from outcome_tracker import match_pending_signals, get_outcome_summary
from feature_analyzer import (
    analyze_feature_importance,
    analyze_gate_performance,
    analyze_confluence_factors,
    get_analytics_summary,
    export_for_ai_analysis,
)
from signal_scorer import train_model, get_scorer_metrics, is_scorer_ready
from param_recommender import generate_recommendations, format_recommendations_markdown

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def _parse_datetime(value: str):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        print(f"Invalid datetime: {value}")
        sys.exit(1)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def cmd_summary(args):
    """Show overall performance summary."""
    print(f"\n{'='*60}")
    print(f"  SIGNAL PERFORMANCE SUMMARY ({args.days} days)")
    if args.symbol:
        print(f"  Symbol: {args.symbol}")
    print(f"{'='*60}\n")
    
    start_date = _parse_datetime(args.start)
    end_date = _parse_datetime(args.end)
    summary = get_outcome_summary(days=args.days, start_date=start_date, end_date=end_date)
    
    print(f"  Total Signals:    {summary['total']}")
    print(f"  Wins:             {summary['win']}")
    print(f"  Losses:           {summary['loss']}")
    print(f"  Breakeven:        {summary['breakeven']}")
    print(f"  Pending:          {summary['pending']}")
    print(f"  Expired:          {summary['expired']}")
    print()
    print(f"  Win Rate:         {summary['win_rate']:.1f}%")
    print(f"  Avg R:R Achieved: {summary['avg_rr']:.2f}")
    print(f"  Expectancy:       {summary['expectancy']:.3f}R")
    print(f"  Total P&L:        ${summary['total_pnl']:.2f}")
    print()


def cmd_features(args):
    """Show feature importance analysis."""
    print(f"\n{'='*60}")
    print(f"  FEATURE IMPORTANCE ANALYSIS ({args.days} days)")
    if args.symbol:
        print(f"  Symbol: {args.symbol}")
    print(f"{'='*60}\n")
    
    start_date = _parse_datetime(args.start)
    end_date = _parse_datetime(args.end)
    features = analyze_feature_importance(
        days=args.days,
        symbol=args.symbol,
        start_date=start_date,
        end_date=end_date,
    )
    
    if not features:
        print("  Insufficient data for analysis (need 20+ closed signals)")
        return
    
    print(f"  {'Feature':<35} {'High WR':>8} {'Low WR':>8} {'Lift':>8} {'Corr':>8}")
    print(f"  {'-'*35} {'-'*8} {'-'*8} {'-'*8} {'-'*8}")
    
    for f in features[:15]:
        lift_color = "\033[92m" if f.lift > 0 else "\033[91m"
        reset = "\033[0m"
        print(
            f"  {f.feature_name:<35} "
            f"{f.win_rate_when_high:>7.1f}% "
            f"{f.win_rate_when_low:>7.1f}% "
            f"{lift_color}{f.lift:>+7.1f}%{reset} "
            f"{f.correlation:>+7.3f}"
        )
    
    print()


def cmd_gates(args):
    """Show gate performance analysis."""
    print(f"\n{'='*60}")
    print(f"  GATE PERFORMANCE ANALYSIS ({args.days} days)")
    if args.symbol:
        print(f"  Symbol: {args.symbol}")
    print(f"{'='*60}\n")
    
    start_date = _parse_datetime(args.start)
    end_date = _parse_datetime(args.end)
    gates = analyze_gate_performance(
        days=args.days,
        symbol=args.symbol,
        start_date=start_date,
        end_date=end_date,
    )
    
    if not gates:
        print("  Insufficient data for analysis")
        return
    
    print(f"  {'Gate':<25} {'Pass':>6} {'Fail':>6} {'Pass WR':>8} {'Fail WR':>8} {'Lift':>8}")
    print(f"  {'-'*25} {'-'*6} {'-'*6} {'-'*8} {'-'*8} {'-'*8}")
    
    for g in gates:
        lift_color = "\033[92m" if g.lift > 0 else "\033[91m"
        reset = "\033[0m"
        print(
            f"  {g.gate_name:<25} "
            f"{g.pass_count:>6} "
            f"{g.fail_count:>6} "
            f"{g.win_rate_when_passed:>7.1f}% "
            f"{g.win_rate_when_failed:>7.1f}% "
            f"{lift_color}{g.lift:>+7.1f}%{reset}"
        )
    
    print("\n  RECOMMENDATIONS:")
    print(f"  {'-'*55}")
    has_recs = False
    for g in gates:
        if g.recommendation:
            print(f"  - {g.recommendation}")
            has_recs = True
    
    if not has_recs:
        print("  No recommendations at this time")
    
    print()


def cmd_confluence(args):
    """Show confluence factor performance."""
    print(f"\n{'='*60}")
    print(f"  CONFLUENCE FACTOR ANALYSIS ({args.days} days)")
    if args.symbol:
        print(f"  Symbol: {args.symbol}")
    print(f"{'='*60}\n")
    
    start_date = _parse_datetime(args.start)
    end_date = _parse_datetime(args.end)
    factors = analyze_confluence_factors(
        days=args.days,
        symbol=args.symbol,
        start_date=start_date,
        end_date=end_date,
    )
    
    if not factors:
        print("  Insufficient data for analysis")
        return
    
    print(f"  {'Factor':<30} {'Present':>8} {'Absent':>8} {'Pres WR':>8} {'Abs WR':>8} {'Lift':>8}")
    print(f"  {'-'*30} {'-'*8} {'-'*8} {'-'*8} {'-'*8} {'-'*8}")
    
    for c in factors:
        lift_color = "\033[92m" if c.lift > 0 else "\033[91m"
        reset = "\033[0m"
        print(
            f"  {c.factor_name:<30} "
            f"{c.presence_count:>8} "
            f"{c.absence_count:>8} "
            f"{c.win_rate_when_present:>7.1f}% "
            f"{c.win_rate_when_absent:>7.1f}% "
            f"{lift_color}{c.lift:>+7.1f}%{reset}"
        )
    
    print()


def cmd_recommendations(args):
    """Show all recommendations."""
    print(f"\n{'='*60}")
    print(f"  PARAMETER RECOMMENDATIONS ({args.days} days)")
    if args.symbol:
        print(f"  Symbol: {args.symbol}")
    print(f"{'='*60}\n")
    
    start_date = _parse_datetime(args.start)
    end_date = _parse_datetime(args.end)
    summary = get_analytics_summary(
        days=args.days,
        symbol=args.symbol,
        start_date=start_date,
        end_date=end_date,
    )

    if summary.get("warnings"):
        print("  WARNINGS:")
        print(f"  {'-'*55}")
        for warning in summary["warnings"]:
            print(f"  - {warning}")
        print()

    # Pain points
    print("  PAIN POINTS (features hurting win rate):")
    print(f"  {'-'*55}")
    if summary["pain_points"]:
        for p in summary["pain_points"]:
            print(f"  - {p['name']}: {p['issue']}")
    else:
        print("  No significant pain points identified")
    
    print()
    
    # Strengths
    print("  STRENGTHS (features helping win rate):")
    print(f"  {'-'*55}")
    if summary["strengths"]:
        for s in summary["strengths"]:
            print(f"  - {s['name']}: {s['benefit']}")
    else:
        print("  No significant strengths identified")
    
    print()
    
    # Gate recommendations
    print("  GATE RECOMMENDATIONS:")
    print(f"  {'-'*55}")
    if summary["gate_recommendations"]:
        for g in summary["gate_recommendations"]:
            print(f"  - {g['gate']}: {g['recommendation']}")
    else:
        print("  No gate recommendations at this time")
    
    print()
    
    # Best confluence factors
    print("  BEST CONFLUENCE FACTORS:")
    print(f"  {'-'*55}")
    if summary["best_confluence_factors"]:
        for c in summary["best_confluence_factors"]:
            print(f"  - {c['factor']}: {c['win_rate_when_present']:.1f}% win rate (lift: {c['lift']:+.1f}%)")
    else:
        print("  No confluence factors analyzed")
    
    print()


def cmd_export(args):
    """Export data for analysis."""
    print(f"Exporting signal data ({args.days} days)...")

    if args.format in ("ai", "ai-jsonl"):
        data = export_for_ai_analysis(
            days=args.days,
            symbol=args.symbol if args.symbol else None,
            start_date=_parse_datetime(args.start),
            end_date=_parse_datetime(args.end),
        )
        if args.format == "ai-jsonl":
            filename = f"signal_export_ai_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jsonl"
        else:
            filename = f"signal_export_ai_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    else:
        data = get_analytics_summary(
            days=args.days,
            symbol=args.symbol,
            start_date=_parse_datetime(args.start),
            end_date=_parse_datetime(args.end),
        )
        filename = f"analytics_summary_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"

    if args.format == "ai-jsonl":
        with open(filename, "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "summary", "data": data.get("summary", {})}, default=str) + "\n")
            f.write(json.dumps({"type": "data_dictionary", "data": data.get("data_dictionary", {})}, default=str) + "\n")
            for signal in data.get("signals", []):
                f.write(json.dumps({"type": "signal", "data": signal}, default=str) + "\n")
    else:
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, default=str)
    
    print(f"Exported to: {filename}")
    
    if args.format in ("ai", "ai-jsonl"):
        print(f"Total signals: {data['metadata']['total_signals']}")
        print("\nThis export includes:")
        print("- Summary statistics")
        print("- Data dictionary explaining all fields")
        print("- Full signal data with feature snapshots")
        print("\nYou can provide this to an AI for pain point analysis.")


def cmd_match(args):
    """Run outcome matching for pending signals."""
    print("Running outcome matching...")
    
    stats = match_pending_signals()
    
    print(f"\nMatching Results:")
    print(f"  Matched:  {stats['matched']}")
    print(f"  Pending:  {stats['pending']}")
    print(f"  Expired:  {stats['expired']}")
    print(f"  Errors:   {stats['errors']}")


def cmd_train(args):
    """Train or retrain the ML signal scorer."""
    print(f"\n{'='*60}")
    print(f"  ML MODEL TRAINING")
    print(f"{'='*60}\n")
    
    print(f"Training on last {args.days} days of data...")
    if args.gradient_boosting:
        print("Using Gradient Boosting classifier")
    else:
        print("Using Logistic Regression classifier")
    
    metrics = train_model(
        days=args.days,
        min_samples=args.min_samples,
        use_gradient_boosting=args.gradient_boosting,
    )
    
    if metrics is None:
        print(f"\nTraining failed - need at least {args.min_samples} closed signals with feature snapshots")
        return
    
    print(f"\n  Training complete!")
    print(f"  {'-'*40}")
    print(f"  Samples:        {metrics.samples_total} ({metrics.samples_wins} wins, {metrics.samples_losses} losses)")
    print(f"  Accuracy:       {metrics.accuracy:.1%}")
    print(f"  Precision:      {metrics.precision:.1%}")
    print(f"  Recall:         {metrics.recall:.1%}")
    print(f"  F1 Score:       {metrics.f1:.1%}")
    print(f"  AUC:            {metrics.auc:.3f}")
    print(f"  Features:       {metrics.feature_count}")
    print()
    print("  Top Features:")
    for name, importance in metrics.top_features[:5]:
        print(f"    - {name}: {importance:.4f}")
    print()


def cmd_scorer(args):
    """Show ML scorer status."""
    print(f"\n{'='*60}")
    print(f"  ML SIGNAL SCORER STATUS")
    print(f"{'='*60}\n")
    
    metrics = get_scorer_metrics()
    
    if metrics.get("status") != "ready":
        print("  Scorer not trained yet.")
        print("  Run: python analytics_cli.py train")
        return
    
    print(f"  Status:         Ready")
    print(f"  Trained at:     {metrics['trained_at']}")
    print(f"  Training data:  {metrics['samples']} signals")
    print(f"  Training WR:    {metrics['win_rate_training']:.1f}%")
    print()
    print(f"  Accuracy:       {metrics['accuracy']:.1%}")
    print(f"  Precision:      {metrics['precision']:.1%}")
    print(f"  Recall:         {metrics['recall']:.1%}")
    print(f"  F1 Score:       {metrics['f1']:.1%}")
    print(f"  AUC:            {metrics['auc']:.3f}")
    print()
    print("  Top Features:")
    for name, importance in metrics.get('top_features', []):
        print(f"    - {name}: {importance:.4f}")
    print()


def cmd_params(args):
    """Show parameter recommendations."""
    print(f"\n{'='*60}")
    print(f"  PARAMETER RECOMMENDATIONS ({args.days} days)")
    if args.symbol:
        print(f"  Symbol: {args.symbol}")
    print(f"{'='*60}\n")

    recommendations = generate_recommendations(days=args.days, symbol=args.symbol)
    
    if not recommendations:
        print("  No recommendations available (need more closed signals)")
        return
    
    for i, rec in enumerate(recommendations, 1):
        impact_icon = "***" if rec.expected_impact == "high" else "**" if rec.expected_impact == "medium" else "*"
        conf_icon = "(high)" if rec.confidence == "high" else "(med)" if rec.confidence == "medium" else "(low)"
        
        print(f"  {i}. {rec.parameter_name}")
        if rec.current_value is not None:
            print(f"     Current:     {rec.current_value}")
        print(f"     Recommended: {rec.recommended_value:.4f}")
        print(f"     Improvement: +{rec.win_rate_improvement:.1f}% win rate {impact_icon}")
        print(f"     Confidence:  {conf_icon} (n={rec.sample_size})")
        print(f"     Rationale:   {rec.rationale[:80]}...")
        print()
    
    if args.markdown:
        md = format_recommendations_markdown(recommendations, args.days)
        filename = f"recommendations_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(md)
        print(f"Saved markdown to: {filename}")


def main():
    parser = argparse.ArgumentParser(
        description="Signal Analytics CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    
    subparsers = parser.add_subparsers(dest="command", help="Available commands")
    
    # Common arguments
    def add_common_args(subparser):
        subparser.add_argument(
            "--days", type=int, default=30,
            help="Number of days to analyze (default: 30)"
        )
        subparser.add_argument(
            "--symbol", type=str, default=None,
            help="Filter by symbol (default: all)"
        )
        subparser.add_argument(
            "--start", type=str, default=None,
            help="Start datetime (ISO format, overrides --days)"
        )
        subparser.add_argument(
            "--end", type=str, default=None,
            help="End datetime (ISO format, overrides --days)"
        )
    
    # Summary command
    summary_parser = subparsers.add_parser("summary", help="Show performance summary")
    add_common_args(summary_parser)
    
    # Features command
    features_parser = subparsers.add_parser("features", help="Show feature importance")
    add_common_args(features_parser)
    
    # Gates command
    gates_parser = subparsers.add_parser("gates", help="Show gate performance")
    add_common_args(gates_parser)
    
    # Confluence command
    confluence_parser = subparsers.add_parser("confluence", help="Show confluence analysis")
    add_common_args(confluence_parser)
    
    # Recommendations command
    recs_parser = subparsers.add_parser("recommendations", help="Show recommendations")
    add_common_args(recs_parser)
    
    # Export command
    export_parser = subparsers.add_parser("export", help="Export data")
    add_common_args(export_parser)
    export_parser.add_argument(
        "--format", choices=["json", "ai", "ai-jsonl"], default="ai",
        help="Export format (default: ai)"
    )
    
    # Match command
    match_parser = subparsers.add_parser("match", help="Run outcome matching")
    
    # Train command
    train_parser = subparsers.add_parser("train", help="Train ML signal scorer")
    train_parser.add_argument(
        "--days", type=int, default=90,
        help="Days of data to use for training (default: 90)"
    )
    train_parser.add_argument(
        "--min-samples", type=int, default=100,
        help="Minimum samples required (default: 100)"
    )
    train_parser.add_argument(
        "--gradient-boosting", action="store_true",
        help="Use Gradient Boosting instead of Logistic Regression"
    )
    
    # Scorer command
    scorer_parser = subparsers.add_parser("scorer", help="Show ML scorer status")
    
    # Params command
    params_parser = subparsers.add_parser("params", help="Show parameter recommendations")
    add_common_args(params_parser)
    params_parser.add_argument(
        "--markdown", action="store_true",
        help="Save recommendations as markdown file"
    )
    
    args = parser.parse_args()
    
    if args.command is None:
        parser.print_help()
        return
    
    commands = {
        "summary": cmd_summary,
        "features": cmd_features,
        "gates": cmd_gates,
        "confluence": cmd_confluence,
        "recommendations": cmd_recommendations,
        "export": cmd_export,
        "match": cmd_match,
        "train": cmd_train,
        "scorer": cmd_scorer,
        "params": cmd_params,
    }
    
    if args.command in commands:
        commands[args.command](args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
