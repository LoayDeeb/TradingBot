from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Dict, List, Tuple, Optional, Any


class SignalOutcome(Enum):
    """Classification of trade outcomes for analytics."""
    PENDING = "pending"          # Signal sent, no matching trade yet
    WIN = "win"                  # Closed at TP with positive PnL
    LOSS = "loss"                # Closed at SL with negative PnL
    BREAKEVEN = "breakeven"      # Closed at entry price (+/- tolerance)
    PARTIAL_WIN = "partial_win"  # TP1 hit but final close was at loss
    EXPIRED = "expired"          # Signal older than 48h with no trade


@dataclass
class Signal:
    signal_type: str  # "BUY" or "SELL"
    symbol: str
    entry_zone: Tuple[float, float]  # (top, bottom) price levels
    stop_loss: float
    tp1: float
    tp2: float
    risk_reward: float
    position_size: float
    confluence_score: float
    confluence_factors: List[str]
    timestamp: datetime
    # Flag indicating position size was calculated using default account balance
    # When True, the Telegram message should show a warning to users
    using_default_balance: bool = False
    # The account balance used for position sizing (for transparency)
    account_balance_used: Optional[float] = None

    # =========================================================================
    # 3-Tier Partial Take Profit fields (backward compatible with defaults)
    # =========================================================================
    # TP3: External liquidity / runner target (optional, 0.0 if not available)
    tp3: float = 0.0

    # Fraction of total position to close at each TP level (must sum to 1.0)
    # Default tp1_fraction=1.0 means full position closes at TP1 (legacy behavior)
    tp1_fraction: float = 1.0
    tp2_fraction: float = 0.0
    tp3_fraction: float = 0.0

    # Pre-computed lot sizes for each TP (convenience for execution)
    tp1_position_size: Optional[float] = None
    tp2_position_size: Optional[float] = None
    tp3_position_size: Optional[float] = None

    # Instruction for execution engine: move SL to entry price after TP1 hit
    move_sl_to_be_on_tp1: bool = False
    # Instruction for execution engine: trail SL using structure after TP2 hit
    trail_sl_after_tp2: bool = False

    # Source/type of each TP target for transparency in signals
    # e.g., "swing_low", "opposing_ob", "liquidity", "pdl", "external_liquidity"
    tp1_source: Optional[str] = None
    tp2_source: Optional[str] = None
    tp3_source: Optional[str] = None

    # Additional metadata for explainability and downstream UI
    entry_price: Optional[float] = None
    notes: List[str] = field(default_factory=list)
    metadata: Dict[str, object] = field(default_factory=dict)
    trade_style: str = "unknown"

    # =========================================================================
    # Outcome Tracking Fields (for signal learning system)
    # =========================================================================
    # Database ID (set after save)
    db_id: Optional[int] = None

    # Outcome classification
    outcome: Optional[SignalOutcome] = None
    outcome_pnl: Optional[float] = None           # Realized P&L in account currency
    outcome_rr_achieved: Optional[float] = None   # Actual R:R achieved
    outcome_details: Dict[str, Any] = field(default_factory=dict)  # Classification reasoning
    closed_at: Optional[datetime] = None          # When trade was closed

    # MT5 trade linking
    mt5_ticket: Optional[int] = None              # MT5 position ticket
    mt5_entry_price: Optional[float] = None       # Actual MT5 entry price
    mt5_exit_price: Optional[float] = None        # Actual MT5 exit price

    # Feature snapshot for ML/analytics (captured at signal generation time)
    feature_snapshot: Optional[Dict[str, Any]] = None

    # ML score (win probability 0.0-1.0, set by signal_scorer)
    ml_score: Optional[float] = None
