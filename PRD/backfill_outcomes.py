#!/usr/bin/env python3
"""
Historical Outcome Backfill Tool

Matches historical MT5 trades to existing signals in the database
that were sent before the outcome tracking system was implemented.

Usage:
    python backfill_outcomes.py [--days=N] [--dry-run] [--symbol=X]
"""

import argparse
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from models import Signal, SignalOutcome
from database import get_all_signals, update_signal_outcome
from outcome_tracker import (
    get_mt5_trade_history,
    match_signal_to_trade,
    MT5Trade,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def backfill_outcomes(
    days: int = 30,
    symbol: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, int]:
    """
    Backfill outcomes for historical signals.
    
    Args:
        days: Number of days to look back
        symbol: Filter by symbol (optional)
        dry_run: If True, don't actually update database
    
    Returns:
        Dict with statistics
    """
    stats = {
        "signals_checked": 0,
        "already_matched": 0,
        "newly_matched": 0,
        "no_match": 0,
        "errors": 0,
    }
    
    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(days=days)
    
    logger.info(f"Fetching signals from {start_time.date()} to {end_time.date()}")
    
    signals = get_all_signals(
        start_date=start_time,
        end_date=end_time,
        symbol=symbol,
    )
    
    if not signals:
        logger.info("No signals found in date range")
        return stats
    
    logger.info(f"Found {len(signals)} signals to check")
    
    pending_signals = [
        s for s in signals
        if s.outcome is None or s.outcome == SignalOutcome.PENDING
    ]
    
    stats["signals_checked"] = len(signals)
    stats["already_matched"] = len(signals) - len(pending_signals)
    
    if not pending_signals:
        logger.info("All signals already have outcomes")
        return stats
    
    logger.info(f"Fetching MT5 trade history for {days} days")
    
    trades = get_mt5_trade_history(
        start_time=start_time - timedelta(hours=1),
        end_time=end_time,
        symbol=symbol,
    )
    
    logger.info(f"Found {len(trades)} trades in MT5 history")
    
    for signal in pending_signals:
        try:
            result = match_signal_to_trade(signal, trades)
            
            if result.matched and result.trade:
                if dry_run:
                    logger.info(
                        f"[DRY RUN] Would match signal {signal.db_id} "
                        f"({signal.symbol} {signal.signal_type}) to trade {result.trade.ticket}: "
                        f"{result.outcome.value} (RR: {result.outcome_rr_achieved:.2f})"
                    )
                else:
                    success = update_signal_outcome(
                        signal_id=signal.db_id,
                        outcome=result.outcome,
                        outcome_pnl=result.outcome_pnl,
                        outcome_rr_achieved=result.outcome_rr_achieved,
                        outcome_details=result.outcome_details,
                        closed_at=result.trade.close_time,
                        mt5_ticket=result.trade.ticket,
                        mt5_entry_price=result.trade.open_price,
                        mt5_exit_price=result.trade.close_price,
                    )
                    if success:
                        logger.info(
                            f"Matched signal {signal.db_id} to trade {result.trade.ticket}: "
                            f"{result.outcome.value}"
                        )
                        stats["newly_matched"] += 1
                    else:
                        stats["errors"] += 1
            else:
                stats["no_match"] += 1
                
        except Exception as e:
            logger.error(f"Error processing signal {signal.db_id}: {e}")
            stats["errors"] += 1
    
    return stats


def print_summary(stats: Dict[str, int], dry_run: bool = False):
    """Print backfill summary."""
    print("\n" + "=" * 50)
    print("  BACKFILL SUMMARY" + (" (DRY RUN)" if dry_run else ""))
    print("=" * 50)
    print(f"  Signals checked:    {stats['signals_checked']}")
    print(f"  Already matched:    {stats['already_matched']}")
    print(f"  Newly matched:      {stats['newly_matched']}")
    print(f"  No match found:     {stats['no_match']}")
    print(f"  Errors:             {stats['errors']}")
    print("=" * 50 + "\n")


def main():
    parser = argparse.ArgumentParser(
        description="Backfill signal outcomes from MT5 trade history"
    )
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="Number of days to look back (default: 30)",
    )
    parser.add_argument(
        "--symbol",
        type=str,
        default=None,
        help="Filter by symbol (default: all)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview matches without updating database",
    )
    
    args = parser.parse_args()
    
    print(f"\nBackfilling outcomes for last {args.days} days")
    if args.symbol:
        print(f"Filtering by symbol: {args.symbol}")
    if args.dry_run:
        print("DRY RUN MODE - no changes will be made")
    print()
    
    stats = backfill_outcomes(
        days=args.days,
        symbol=args.symbol,
        dry_run=args.dry_run,
    )
    
    print_summary(stats, args.dry_run)


if __name__ == "__main__":
    main()
