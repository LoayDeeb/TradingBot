"""
Outcome Tracker Module

Matches trading signals to MT5 trade history to track outcomes.
Classifies trades as WIN/LOSS/BREAKEVEN/PARTIAL_WIN/EXPIRED.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from models import Signal, SignalOutcome
from database import get_pending_signals, update_signal_outcome
from data_fetcher import ensure_mt5_initialized

logger = logging.getLogger(__name__)

# Configuration
MATCH_WINDOW_HOURS = 24  # How long after signal to look for matching trade
ENTRY_PRICE_TOLERANCE_PCT = 0.005  # 0.5% tolerance for entry price matching
BREAKEVEN_TOLERANCE_PCT = 0.001  # 0.1% tolerance for breakeven classification
EXPIRED_AFTER_HOURS = 48  # Mark signals as expired after this time


@dataclass
class MT5Trade:
    """Represents a closed trade from MT5 history."""
    ticket: int
    symbol: str
    order_type: int  # 0=BUY, 1=SELL
    volume: float
    open_price: float
    close_price: float
    sl: float
    tp: float
    open_time: datetime
    close_time: datetime
    profit: float
    commission: float
    swap: float
    comment: str
    close_deal_prices: List[float]
    close_deal_profits: List[float]


@dataclass
class MatchResult:
    """Result of matching a signal to a trade."""
    signal: Signal
    trade: Optional[MT5Trade]
    outcome: SignalOutcome
    outcome_pnl: Optional[float]
    outcome_rr_achieved: Optional[float]
    outcome_details: Dict[str, Any]
    matched: bool


def get_mt5_trade_history(
    start_time: datetime,
    end_time: Optional[datetime] = None,
    symbol: Optional[str] = None,
) -> List[MT5Trade]:
    """
    Fetch closed trades from MT5 history.
    
    Args:
        start_time: Start of the time range
        end_time: End of the time range (default: now)
        symbol: Filter by symbol (optional)
    
    Returns:
        List of MT5Trade objects
    """
    import MetaTrader5 as mt5
    
    if not ensure_mt5_initialized():
        logger.error("MT5 connection not available")
        return []
    
    if end_time is None:
        end_time = datetime.now(timezone.utc)
    
    try:
        # Get deals from history
        deals = mt5.history_deals_get(start_time, end_time)
        if deals is None or len(deals) == 0:
            return []
        
        # Group deals by position ticket to reconstruct trades
        position_deals: Dict[int, List[Any]] = {}
        for deal in deals:
            if deal.entry == 1:  # Entry deal (DEAL_ENTRY_OUT = close)
                continue
            pos_id = deal.position_id
            if pos_id not in position_deals:
                position_deals[pos_id] = []
            position_deals[pos_id].append(deal)
        
        # Get positions from history
        positions = mt5.history_orders_get(start_time, end_time)
        if positions is None:
            positions = []
        
        # Build trade list from closed deals
        trades: List[MT5Trade] = []
        
        # Use history_deals to reconstruct trades
        close_deals = mt5.history_deals_get(start_time, end_time)
        if close_deals is None:
            return []
        
        # Group by position_id
        pos_trades: Dict[int, Dict[str, Any]] = {}
        for deal in close_deals:
            pos_id = deal.position_id
            if pos_id == 0:
                continue
            
            if pos_id not in pos_trades:
                pos_trades[pos_id] = {
                    "symbol": deal.symbol,
                    "volume": 0.0,
                    "profit": 0.0,
                    "commission": 0.0,
                    "swap": 0.0,
                    "open_price": 0.0,
                    "close_price": 0.0,
                    "open_time": None,
                    "close_time": None,
                    "order_type": None,
                    "sl": 0.0,
                    "tp": 0.0,
                    "comment": "",
                    "close_deal_prices": [],
                    "close_deal_profits": [],
                }
            
            pt = pos_trades[pos_id]
            pt["profit"] += deal.profit
            pt["commission"] += deal.commission
            pt["swap"] += deal.swap
            
            # Entry deal (DEAL_ENTRY_IN = 0)
            if deal.entry == 0:
                pt["open_price"] = deal.price
                pt["volume"] = deal.volume
                pt["open_time"] = datetime.fromtimestamp(deal.time, tz=timezone.utc)
                pt["order_type"] = deal.type  # 0=BUY, 1=SELL
                pt["comment"] = deal.comment or ""
            # Exit deal (DEAL_ENTRY_OUT = 1)
            elif deal.entry == 1:
                pt["close_price"] = deal.price
                pt["close_time"] = datetime.fromtimestamp(deal.time, tz=timezone.utc)
                pt["close_deal_prices"].append(deal.price)
                pt["close_deal_profits"].append(deal.profit)
        
        # Convert to MT5Trade objects
        for ticket, pt in pos_trades.items():
            if pt["open_time"] is None or pt["close_time"] is None:
                continue
            
            if symbol and pt["symbol"] != symbol:
                continue
            
            trades.append(MT5Trade(
                ticket=ticket,
                symbol=pt["symbol"],
                order_type=pt["order_type"] or 0,
                volume=pt["volume"],
                open_price=pt["open_price"],
                close_price=pt["close_price"],
                sl=pt["sl"],
                tp=pt["tp"],
                open_time=pt["open_time"],
                close_time=pt["close_time"],
                profit=pt["profit"],
                commission=pt["commission"],
                swap=pt["swap"],
                comment=pt["comment"],
                close_deal_prices=pt["close_deal_prices"],
                close_deal_profits=pt["close_deal_profits"],
            ))
        
        return trades
        
    except Exception as e:
        logger.error(f"Failed to get MT5 trade history: {e}")
        return []


def match_signal_to_trade(
    signal: Signal,
    trades: List[MT5Trade],
) -> MatchResult:
    """
    Match a signal to a trade from MT5 history.
    
    Matching criteria:
    - Same symbol
    - Same direction (BUY/SELL)
    - Trade opened within MATCH_WINDOW_HOURS of signal
    - Entry price within ENTRY_PRICE_TOLERANCE_PCT of signal's entry zone
    
    Args:
        signal: The signal to match
        trades: List of MT5 trades to search
    
    Returns:
        MatchResult with outcome classification
    """
    signal_time = signal.timestamp
    if signal_time.tzinfo is None:
        signal_time = signal_time.replace(tzinfo=timezone.utc)
    
    window_end = signal_time + timedelta(hours=MATCH_WINDOW_HOURS)
    now = datetime.now(timezone.utc)
    
    # Expected direction based on signal type
    expected_type = 0 if signal.signal_type == "BUY" else 1
    
    # Entry zone bounds
    zone_top = signal.entry_zone[0]
    zone_bottom = signal.entry_zone[1]
    zone_mid = (zone_top + zone_bottom) / 2
    tolerance = abs(zone_mid * ENTRY_PRICE_TOLERANCE_PCT)
    
    # Also consider signal.entry_price if set
    entry_ref = signal.entry_price if signal.entry_price else zone_mid
    
    # Find matching trades
    candidates: List[Tuple[MT5Trade, float]] = []
    
    for trade in trades:
        # Symbol match
        if trade.symbol != signal.symbol:
            continue
        
        # Direction match
        if trade.order_type != expected_type:
            continue
        
        # Time window match (trade opened after signal, within window)
        if trade.open_time < signal_time:
            continue
        if trade.open_time > window_end:
            continue
        
        # Entry price match (within zone or tolerance of entry_price)
        in_zone = zone_bottom <= trade.open_price <= zone_top
        near_entry = abs(trade.open_price - entry_ref) <= tolerance
        
        if not (in_zone or near_entry):
            continue
        
        # Calculate match score (closer in time = better match)
        time_diff = (trade.open_time - signal_time).total_seconds()
        price_diff = abs(trade.open_price - entry_ref)
        score = time_diff + (price_diff * 1000)  # Weight price difference
        
        candidates.append((trade, score))
    
    if not candidates:
        # No match found - check if signal is expired
        if now > signal_time + timedelta(hours=EXPIRED_AFTER_HOURS):
            return MatchResult(
                signal=signal,
                trade=None,
                outcome=SignalOutcome.EXPIRED,
                outcome_pnl=None,
                outcome_rr_achieved=None,
                outcome_details={"reason": "no_trade_within_window"},
                matched=False,
            )
        else:
            return MatchResult(
                signal=signal,
                trade=None,
                outcome=SignalOutcome.PENDING,
                outcome_pnl=None,
                outcome_rr_achieved=None,
                outcome_details={"reason": "awaiting_trade"},
                matched=False,
            )
    
    # Use best match (lowest score)
    candidates.sort(key=lambda x: x[1])
    matched_trade = candidates[0][0]
    
    # Classify outcome
    outcome, rr_achieved, details = classify_trade_outcome(signal, matched_trade)
    
    # Calculate total P&L including commission and swap
    total_pnl = matched_trade.profit + matched_trade.commission + matched_trade.swap
    
    return MatchResult(
        signal=signal,
        trade=matched_trade,
        outcome=outcome,
        outcome_pnl=total_pnl,
        outcome_rr_achieved=rr_achieved,
        outcome_details=details,
        matched=True,
    )


def classify_trade_outcome(
    signal: Signal,
    trade: MT5Trade,
) -> Tuple[SignalOutcome, float, Dict[str, Any]]:
    """
    Classify a trade outcome based on entry, exit, and signal parameters.
    
    Args:
        signal: The original signal
        trade: The matched MT5 trade
    
    Returns:
        Tuple of (outcome, rr_achieved, details_dict)
    """
    entry_price = trade.open_price
    exit_price = trade.close_price
    sl = signal.stop_loss
    tp1 = signal.tp1
    tp2 = signal.tp2
    
    # Calculate risk (distance to SL)
    risk = abs(entry_price - sl)
    if risk == 0:
        risk = 0.0001  # Prevent division by zero
    
    # Calculate actual movement
    if signal.signal_type == "BUY":
        movement = exit_price - entry_price
    else:
        movement = entry_price - exit_price
    
    # Calculate R:R achieved
    rr_achieved = movement / risk
    
    # Breakeven tolerance
    be_tolerance = abs(entry_price * BREAKEVEN_TOLERANCE_PCT)
    
    details: Dict[str, Any] = {
        "entry_price": entry_price,
        "exit_price": exit_price,
        "signal_sl": sl,
        "signal_tp1": tp1,
        "signal_tp2": tp2,
        "movement": movement,
        "risk": risk,
        "rr_achieved": rr_achieved,
    }
    
    # Classify based on exit location
    if abs(exit_price - entry_price) <= be_tolerance:
        return SignalOutcome.BREAKEVEN, rr_achieved, {**details, "reason": "closed_at_entry"}

    total_pnl = trade.profit + trade.commission + trade.swap

    if movement > 0:
        # Profitable trade
        if signal.signal_type == "BUY":
            if exit_price >= tp2:
                return SignalOutcome.WIN, rr_achieved, {**details, "reason": "tp2_hit"}
            elif exit_price >= tp1:
                return SignalOutcome.WIN, rr_achieved, {**details, "reason": "tp1_hit"}
            else:
                return SignalOutcome.WIN, rr_achieved, {**details, "reason": "partial_profit"}
        else:
            if exit_price <= tp2:
                return SignalOutcome.WIN, rr_achieved, {**details, "reason": "tp2_hit"}
            elif exit_price <= tp1:
                return SignalOutcome.WIN, rr_achieved, {**details, "reason": "tp1_hit"}
            else:
                return SignalOutcome.WIN, rr_achieved, {**details, "reason": "partial_profit"}
    else:
        # Loss trade
        if total_pnl < 0 and trade.close_deal_profits:
            if any(p > 0 for p in trade.close_deal_profits):
                return SignalOutcome.PARTIAL_WIN, rr_achieved, {
                    **details,
                    "reason": "partial_tp_then_loss",
                    "close_deal_prices": trade.close_deal_prices,
                    "close_deal_profits": trade.close_deal_profits,
                    "total_pnl": total_pnl,
                }
        if signal.signal_type == "BUY":
            if exit_price <= sl:
                return SignalOutcome.LOSS, rr_achieved, {**details, "reason": "sl_hit"}
            else:
                return SignalOutcome.LOSS, rr_achieved, {**details, "reason": "closed_at_loss"}
        else:
            if exit_price >= sl:
                return SignalOutcome.LOSS, rr_achieved, {**details, "reason": "sl_hit"}
            else:
                return SignalOutcome.LOSS, rr_achieved, {**details, "reason": "closed_at_loss"}


def match_pending_signals() -> Dict[str, int]:
    """
    Match all pending signals to MT5 trades.
    
    This function should be called periodically (e.g., every 15 minutes)
    to update signal outcomes.
    
    Returns:
        Dict with counts: {"matched": N, "pending": N, "expired": N, "errors": N}
    """
    stats = {"matched": 0, "pending": 0, "expired": 0, "errors": 0}
    
    # Get pending signals
    pending_signals = get_pending_signals(days=3)
    if not pending_signals:
        logger.debug("No pending signals to match")
        return stats
    
    logger.info(f"Matching {len(pending_signals)} pending signals to MT5 trades")
    
    # Determine time range for trade history
    oldest_signal = min(s.timestamp for s in pending_signals)
    if oldest_signal.tzinfo is None:
        oldest_signal = oldest_signal.replace(tzinfo=timezone.utc)
    
    start_time = oldest_signal - timedelta(hours=1)
    end_time = datetime.now(timezone.utc)
    
    # Fetch all relevant trades
    trades = get_mt5_trade_history(start_time, end_time)
    logger.info(f"Fetched {len(trades)} trades from MT5 history")
    
    # Match each signal
    for signal in pending_signals:
        try:
            result = match_signal_to_trade(signal, trades)
            
            if result.matched:
                # Update signal with outcome
                success = update_signal_outcome(
                    signal_id=signal.db_id,
                    outcome=result.outcome,
                    outcome_pnl=result.outcome_pnl,
                    outcome_rr_achieved=result.outcome_rr_achieved,
                    outcome_details=result.outcome_details,
                    closed_at=result.trade.close_time if result.trade else None,
                    mt5_ticket=result.trade.ticket if result.trade else None,
                    mt5_entry_price=result.trade.open_price if result.trade else None,
                    mt5_exit_price=result.trade.close_price if result.trade else None,
                )
                if success:
                    stats["matched"] += 1
                    logger.info(
                        f"Matched signal {signal.db_id} to trade {result.trade.ticket}: "
                        f"{result.outcome.value} (RR: {result.outcome_rr_achieved:.2f})"
                    )
                else:
                    stats["errors"] += 1
            elif result.outcome == SignalOutcome.EXPIRED:
                # Mark as expired
                success = update_signal_outcome(
                    signal_id=signal.db_id,
                    outcome=SignalOutcome.EXPIRED,
                    outcome_details=result.outcome_details,
                )
                if success:
                    stats["expired"] += 1
                else:
                    stats["errors"] += 1
            else:
                stats["pending"] += 1
                
        except Exception as e:
            logger.error(f"Error matching signal {signal.db_id}: {e}")
            stats["errors"] += 1
    
    logger.info(
        f"Matching complete: {stats['matched']} matched, "
        f"{stats['pending']} pending, {stats['expired']} expired, "
        f"{stats['errors']} errors"
    )
    
    return stats


def get_outcome_summary(
    days: int = 7,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Get a summary of signal outcomes for the given period.
    
    Args:
        days: Number of days to look back
        start_date: Start of date range (overrides days when provided)
        end_date: End of date range (overrides days when provided)
    
    Returns:
        Dict with outcome statistics
    """
    from database import get_signals_with_outcomes
    
    signals = get_signals_with_outcomes(
        days=days,
        start_date=start_date,
        end_date=end_date,
    )
    
    if not signals:
        return {
            "total": 0,
            "win": 0,
            "loss": 0,
            "breakeven": 0,
            "pending": 0,
            "expired": 0,
            "win_rate": 0.0,
            "avg_rr": 0.0,
            "expectancy": 0.0,
        }
    
    # Count outcomes
    counts = {outcome: 0 for outcome in SignalOutcome}
    rr_values: List[float] = []
    pnl_values: List[float] = []
    
    for signal in signals:
        if signal.outcome:
            counts[signal.outcome] = counts.get(signal.outcome, 0) + 1
        else:
            counts[SignalOutcome.PENDING] = counts.get(SignalOutcome.PENDING, 0) + 1
        
        if signal.outcome_rr_achieved is not None:
            rr_values.append(signal.outcome_rr_achieved)
        if signal.outcome_pnl is not None:
            pnl_values.append(signal.outcome_pnl)
    
    # Calculate metrics
    total = len(signals)
    wins = counts.get(SignalOutcome.WIN, 0)
    losses = counts.get(SignalOutcome.LOSS, 0)
    closed = wins + losses
    
    win_rate = (wins / closed * 100) if closed > 0 else 0.0
    avg_rr = sum(rr_values) / len(rr_values) if rr_values else 0.0
    
    # Expectancy = (Win% * Avg Win) - (Loss% * Avg Loss)
    if closed > 0:
        win_rrs = [r for r in rr_values if r > 0]
        loss_rrs = [abs(r) for r in rr_values if r < 0]
        avg_win = sum(win_rrs) / len(win_rrs) if win_rrs else 0
        avg_loss = sum(loss_rrs) / len(loss_rrs) if loss_rrs else 0
        expectancy = (win_rate / 100 * avg_win) - ((1 - win_rate / 100) * avg_loss)
    else:
        expectancy = 0.0
    
    return {
        "total": total,
        "win": wins,
        "loss": losses,
        "breakeven": counts.get(SignalOutcome.BREAKEVEN, 0),
        "partial_win": counts.get(SignalOutcome.PARTIAL_WIN, 0),
        "pending": counts.get(SignalOutcome.PENDING, 0),
        "expired": counts.get(SignalOutcome.EXPIRED, 0),
        "win_rate": round(win_rate, 2),
        "avg_rr": round(avg_rr, 2),
        "expectancy": round(expectancy, 3),
        "total_pnl": round(sum(pnl_values), 2) if pnl_values else 0.0,
    }
