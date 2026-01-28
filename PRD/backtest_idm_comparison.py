"""
IDM (Inducement) A/B Comparison Backtest

Compares signal generator performance WITH and WITHOUT IDM enforcement
to determine the impact of the SMC IDM filter on trading outcomes.

SMC CONCEPT: The first pullback after BOS/CHoCH is a "trap zone" (IDM).
Retail traders get caught here. Strict SMC says to wait for IDM sweep,
then enter on fresh OB/FVG formed after the sweep/displacement.

This script runs two backtests:
A) Baseline: No IDM enforcement (current default)
B) IDM Enforced: require_idm_sweep=True, entry zones must form after sweep

NOTE: Displacement check is disabled for this test to isolate IDM impact.
"""

import logging
import os
from datetime import datetime, timezone
from typing import Dict, Any

# Disable displacement check to isolate IDM impact
from config import DISPLACEMENT, TradingMode, SMC_MIN_RR_RATIO
DISPLACEMENT.min_score = 0.0  # Disable displacement requirement

from backtest_engine import (
    BacktestConfig,
    BacktestResult,
    run_backtest,
    print_backtest_summary,
    export_trades_to_csv,
)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def run_comparison_backtest(
    symbols: list = None,
    trading_mode: TradingMode = TradingMode.INTRADAY,
    min_confluence: int = 3,
    min_rr: float = SMC_MIN_RR_RATIO,
    max_bars_open: int = 100,
    step_size: int = 5,
) -> Dict[str, BacktestResult]:
    """
    Run A/B comparison backtest: with vs without IDM enforcement.

    Args:
        symbols: List of symbols to test (default: ["XAUUSD"])
        trading_mode: Trading mode to use
        min_confluence: Minimum confluence score
        min_rr: Minimum risk:reward ratio
        max_bars_open: Maximum bars before trade expires
        step_size: Step size for walking through bars

    Returns:
        Dictionary with 'baseline' and 'idm_enforced' BacktestResult objects
    """
    if symbols is None:
        symbols = ["XAUUSD"]

    results = {}

    # ===== BASELINE: No IDM enforcement =====
    print("\n" + "="*70)
    print("BASELINE BACKTEST (No IDM Enforcement)")
    print("="*70)

    baseline_config = BacktestConfig(
        symbols=symbols,
        trading_mode=trading_mode,
        account_balance=10000.0,
        risk_percent=1.0,
        min_confluence=min_confluence,
        min_rr=min_rr,
        require_liquidity_sweep=False,
        require_htf_bias_alignment=False,
        allow_trend_following=True,
        allow_extreme_zone_entries=False,
        allow_near_zone=True,
        skip_mitigation_check=True,
        max_bars_open=max_bars_open,
        step_size=step_size,
        min_bars_history=200,
        # IDM Settings - DISABLED
        require_idm_sweep=False,
        require_entry_after_sweep=False,
        require_entry_after_displacement=False,
    )

    results['baseline'] = run_backtest(baseline_config)
    print_backtest_summary(results['baseline'])

    # ===== IDM ENFORCED: Strict SMC compliance =====
    print("\n" + "="*70)
    print("IDM ENFORCED BACKTEST (Strict SMC - Must have IDM sweep)")
    print("="*70)

    idm_config = BacktestConfig(
        symbols=symbols,
        trading_mode=trading_mode,
        account_balance=10000.0,
        risk_percent=1.0,
        min_confluence=min_confluence,
        min_rr=min_rr,
        require_liquidity_sweep=False,
        require_htf_bias_alignment=False,
        allow_trend_following=True,
        allow_extreme_zone_entries=False,
        allow_near_zone=True,
        skip_mitigation_check=True,
        max_bars_open=max_bars_open,
        step_size=step_size,
        min_bars_history=200,
        # IDM Settings - ENFORCED
        require_idm_sweep=True,           # Block entries without IDM sweep
        require_entry_after_sweep=True,    # Entry zones must form after sweep
        require_entry_after_displacement=False,  # Don't require displacement (too strict)
    )

    results['idm_enforced'] = run_backtest(idm_config)
    print_backtest_summary(results['idm_enforced'])

    return results


def print_comparison(results: Dict[str, BacktestResult]) -> None:
    """Print side-by-side comparison of baseline vs IDM enforced results."""
    baseline = results['baseline'].summary
    idm = results['idm_enforced'].summary

    print("\n" + "="*70)
    print("A/B COMPARISON: BASELINE vs IDM ENFORCED")
    print("="*70)

    print(f"\n{'Metric':<25} {'Baseline':>15} {'IDM Enforced':>15} {'Delta':>12}")
    print("-"*70)

    metrics = [
        ("Total Trades", "num_trades", "{:.0f}", False),
        ("Win Rate", "win_rate", "{:.1%}", True),
        ("TP1 Rate", "tp1_rate", "{:.1%}", True),
        ("TP2 Rate", "tp2_rate", "{:.1%}", True),
        ("Avg Winner (R)", "avg_winner", "{:+.2f}R", True),
        ("Avg Loser (R)", "avg_loser", "{:.2f}R", False),
        ("Profit Factor", "profit_factor", "{:.2f}", True),
        ("Expectancy (R)", "expectancy", "{:+.3f}R", True),
        ("Total R", "total_r", "{:+.2f}R", True),
        ("Max Drawdown (R)", "max_drawdown", "{:.2f}R", False),
        ("Avg Bars Held", "avg_bars_held", "{:.1f}", False),
    ]

    for label, key, fmt, higher_is_better in metrics:
        b_val = baseline.get(key, 0)
        i_val = idm.get(key, 0)

        # Handle special cases
        if key == "win_rate" or key == "tp1_rate" or key == "tp2_rate":
            b_str = f"{b_val*100:.1f}%"
            i_str = f"{i_val*100:.1f}%"
            delta = (i_val - b_val) * 100
            delta_str = f"{delta:+.1f}pp"
        elif key == "num_trades":
            b_str = f"{b_val:.0f}"
            i_str = f"{i_val:.0f}"
            delta = i_val - b_val
            delta_str = f"{delta:+.0f}"
        elif "R" in fmt:
            b_str = fmt.format(b_val)
            i_str = fmt.format(i_val)
            delta = i_val - b_val
            delta_str = f"{delta:+.2f}R"
        else:
            b_str = fmt.format(b_val)
            i_str = fmt.format(i_val)
            delta = i_val - b_val
            delta_str = f"{delta:+.2f}"

        # Color indicator (text-based)
        if key == "max_drawdown" or key == "avg_loser":
            indicator = "[-]" if i_val < b_val else "[+]" if i_val > b_val else "[=]"
        elif key == "num_trades":
            indicator = ""  # Neutral - fewer trades isn't inherently bad
        else:
            indicator = "[+]" if i_val > b_val else "[-]" if i_val < b_val else "[=]"

        print(f"{label:<25} {b_str:>15} {i_str:>15} {delta_str:>10} {indicator}")

    # Summary assessment
    print("\n" + "-"*70)
    print("ASSESSMENT:")

    baseline_trades = baseline.get("num_trades", 0)
    idm_trades = idm.get("num_trades", 0)

    if idm_trades == 0:
        print("  [!] IDM enforcement blocked ALL signals - filter may be too strict")
        print("      Consider relaxing require_entry_after_displacement or checking data quality")
    elif idm_trades < baseline_trades * 0.1:
        print(f"  [!] IDM enforcement reduced trades by {(1 - idm_trades/baseline_trades)*100:.0f}%")
        print("      Very selective filtering - fewer but potentially higher quality setups")

    # Quality comparison
    baseline_exp = baseline.get("expectancy", 0)
    idm_exp = idm.get("expectancy", 0)

    if idm_trades > 0:
        if idm_exp > baseline_exp and idm_exp > 0:
            print(f"  [+] IDM enforcement IMPROVED expectancy: {baseline_exp:.3f}R -> {idm_exp:.3f}R")
            print("      Filtering out low-quality setups appears beneficial")
        elif idm_exp < baseline_exp:
            print(f"  [-] IDM enforcement REDUCED expectancy: {baseline_exp:.3f}R -> {idm_exp:.3f}R")
            print("      IDM filter may be blocking valid setups")

        # Win rate comparison
        baseline_wr = baseline.get("win_rate", 0)
        idm_wr = idm.get("win_rate", 0)

        if idm_wr > baseline_wr + 0.05:  # 5% improvement
            print(f"  [+] Win rate improved significantly: {baseline_wr*100:.1f}% -> {idm_wr*100:.1f}%")
        elif idm_wr < baseline_wr - 0.05:
            print(f"  [-] Win rate decreased: {baseline_wr*100:.1f}% -> {idm_wr*100:.1f}%")

    print("="*70)


def main():
    """Run the IDM A/B comparison backtest."""
    print("\n" + "="*70)
    print("SMC IDM (INDUCEMENT) A/B COMPARISON BACKTEST")
    print("="*70)
    print("""
SMC CONCEPT BEING TESTED:
- The first pullback after BOS/CHoCH is the "trap zone" (IDM)
- Retail traders get caught here
- Smart money sweeps this liquidity before continuing
- Entry zones are only valid AFTER the IDM sweep

COMPARISON:
A) BASELINE: No IDM enforcement (entries allowed anytime)
B) IDM ENFORCED: Entries only after IDM sweep + fresh zones
""")

    # Run comparison
    results = run_comparison_backtest(
        symbols=["XAUUSD", "US100_Spot"],
        trading_mode=TradingMode.INTRADAY,
        min_confluence=3,
        min_rr=SMC_MIN_RR_RATIO,
        max_bars_open=100,
        step_size=5,
    )

    # Print comparison
    print_comparison(results)

    # Export trade logs
    os.makedirs("backtest_results", exist_ok=True)
    export_trades_to_csv(
        results['baseline'],
        "backtest_results/baseline_no_idm.csv"
    )
    export_trades_to_csv(
        results['idm_enforced'],
        "backtest_results/idm_enforced.csv"
    )

    print("\nTrade logs exported to backtest_results/")

    return results


if __name__ == "__main__":
    main()
