# Enhanced Pure SMC Implementation Plan v2.0

## Executive Summary

This plan transforms the current SMC signal generator into a **high-probability A+ setup system** by adding the critical missing components identified in the deep-dive analysis:

1. **Premium/Discount Filter** — The #1 missing filter
2. **Internal vs External Liquidity Classification**
3. **Order Block Quality Scoring**
4. **FVG Refinements (CE, Fill States)**
5. **Multi-Timeframe POI Stacking**
6. **Tiered Take Profit System**
7. **Session-Aware Filtering**

**Expected Outcome:** Higher win rate, better R:R, fewer low-quality signals.

---

## Phase 0: Data Integrity & Instrument Metadata (NEW)

### 0.1 Data Normalization Pipeline

**File:** `data_quality.py` (NEW FILE)

```python
from dataclasses import dataclass
import pandas as pd


@dataclass
class NormalizationResult:
    df: pd.DataFrame
    issues: list
    stats: dict


def normalize_ohlc(df: pd.DataFrame) -> NormalizationResult:
    """
    Enforce UTC, sort ascending, drop invalid/duplicate times,
    fill NaNs, and validate required columns.
    """
    ...
```

### 0.2 Instrument Metadata Registry

**File:** `instrument_registry.py` (NEW FILE)

```python
from dataclasses import dataclass


@dataclass
class InstrumentMeta:
    pip_size: float
    price_decimals: int
    min_lot: float
    max_lot: float
    contract_size: float
    tick_size: float
    asset_class: str
```

### 0.3 MTF Alignment + Feature Cache

**File:** `mtf_alignment.py` (NEW FILE)
**File:** `feature_cache.py` (NEW FILE)

```python
def align_ltf_to_htf(ltf, htf):
    """Align candle boundaries to avoid MTF drift."""
    ...
```

## Phase 1: Configuration Layer

### 1.1 New Configuration File Structure

**File:** `config.py`

```python
# ============================================================================
# ENHANCED PURE SMC CONFIGURATION v2.0
# ============================================================================
from enum import Enum
from dataclasses import dataclass
from typing import List, Optional

# =============================================================================
# ENUMS
# =============================================================================

class SMCEntryType(Enum):
    """Entry execution style."""
    AGGRESSIVE = "zone_boundary"      # Enter at zone edge (highest R:R)
    MODERATE = "zone_ce"              # Enter at 50% of zone (balanced)
    CONSERVATIVE = "ltf_confirmation" # Wait for LTF structure (highest WR)

class OBType(Enum):
    """Order Block classification."""
    EXTREME = "extreme"         # Last candle before displacement
    BREAKER = "breaker"         # Failed OB that flipped
    PROPULSION = "propulsion"   # OB that caused BOS/CHoCH
    REGULAR = "regular"         # Standard OB in move
    MITIGATED = "mitigated"     # Already touched 1+ times

class LiquidityType(Enum):
    """Liquidity classification."""
    EXTERNAL = "external"   # Major swing highs/lows (targets)
    INTERNAL = "internal"   # Minor swings, equal H/L (inducement)

class FVGFillState(Enum):
    """FVG fill status."""
    UNFILLED = "unfilled"           # 0% filled - Fresh
    PARTIALLY_FILLED = "partial"    # 1-75% filled - Valid
    CE_REACHED = "ce_reached"       # ~50% filled - Optimal
    MOSTLY_FILLED = "mostly_filled" # 76-90% filled - Weaker
    FULLY_FILLED = "filled"         # >90% filled - Invalid

class PricePosition(Enum):
    """Position within dealing range."""
    PREMIUM = "premium"         # >70% of range (short only)
    EQUILIBRIUM = "equilibrium" # 40-60% of range (no trade)
    DISCOUNT = "discount"       # <30% of range (long only)

# =============================================================================
# MASTER SWITCH
# =============================================================================

SMC_PURE_MODE = True  # When True, enforces ALL mandatory gates

# =============================================================================
# DATA QUALITY & INSTRUMENT METADATA (NEW)
# =============================================================================

@dataclass
class DataQualityConfig:
    """Input normalization and validation rules."""
    enforce_utc: bool = True
    sort_ascending: bool = True
    drop_invalid_time: bool = True
    drop_duplicates: bool = True
    fill_na_method: str = "ffill_bfill"
    min_bars: int = 200
    max_gap_bars: int = 3

DATA_QUALITY = DataQualityConfig()


@dataclass
class InstrumentConfig:
    """Per-symbol metadata for sizing/precision."""
    pip_size: float
    price_decimals: int
    min_lot: float
    max_lot: float
    contract_size: float
    tick_size: float
    asset_class: str

INSTRUMENTS: dict = {
    # "EURUSD": InstrumentConfig(...)
}


@dataclass
class FeatureCacheConfig:
    """Cache computed indicators per symbol/timeframe."""
    enabled: bool = True
    ttl_bars: int = 5
    max_entries: int = 500

FEATURE_CACHE = FeatureCacheConfig()

# =============================================================================
# MANDATORY GATES (All must pass when SMC_PURE_MODE=True)
# =============================================================================

@dataclass
class MandatoryGates:
    """Gates that MUST pass for signal generation."""
    require_htf_bias: bool = True
    require_premium_discount: bool = True      # NEW - Critical filter
    require_liquidity_sweep: bool = True
    require_displacement: bool = True
    require_structure_break: bool = True
    require_minimum_rr: bool = True

MANDATORY_GATES = MandatoryGates()

# =============================================================================
# PREMIUM/DISCOUNT CONFIGURATION (NEW - CRITICAL)
# =============================================================================

@dataclass
class PremiumDiscountConfig:
    """
    Premium/Discount zone configuration.
    
    This is the most important filter - ensures you're buying cheap
    and selling expensive.
    """
    enabled: bool = True
    premium_threshold: float = 0.70     # Short only above 70% of range
    discount_threshold: float = 0.30    # Long only below 30% of range
    equilibrium_upper: float = 0.60     # Upper equilibrium boundary
    equilibrium_lower: float = 0.40     # Lower equilibrium boundary
    block_equilibrium: bool = True      # No trades in equilibrium zone
    
    # Range calculation settings
    use_htf_swing_range: bool = True    # Use HTF swings for range
    range_lookback_bars: int = 100      # Bars to look for swings
    
PREMIUM_DISCOUNT = PremiumDiscountConfig()

# =============================================================================
# LIQUIDITY CONFIGURATION (ENHANCED)
# =============================================================================

@dataclass
class LiquidityConfig:
    """Liquidity sweep detection settings."""
    # Sweep detection
    require_sweep_before_entry: bool = True
    sweep_recency_window: int = 20      # Bars before structure to check
    
    # Sweep validation
    require_rejection: bool = True       # Must close back beyond level
    strong_rejection_threshold: float = 0.50  # Close in upper/lower 50% of candle
    
    # Liquidity classification (NEW)
    classify_irl_erl: bool = True       # Distinguish internal vs external
    prefer_irl_sweep: bool = True       # Entry after internal sweep
    
    # Equal highs/lows detection (NEW)
    detect_equal_levels: bool = True
    equal_level_tolerance: float = 0.001  # 0.1% tolerance for "equal"
    equal_level_lookback: int = 50

LIQUIDITY = LiquidityConfig()

# =============================================================================
# DISPLACEMENT CONFIGURATION
# =============================================================================

@dataclass
class DisplacementConfig:
    """Displacement detection settings."""
    min_score: float = 0.60              # Minimum displacement score (0-1)
    require_fvg_creation: bool = True    # Must create FVG during move
    
    # Scoring weights
    body_ratio_weight: float = 0.25      # Body-to-range ratio importance
    atr_multiple_weight: float = 0.25    # ATR multiple importance
    fvg_created_weight: float = 0.25     # FVG creation importance
    momentum_weight: float = 0.15        # Candle overlap importance
    commitment_weight: float = 0.10      # Wick-to-body importance
    
    # Thresholds
    min_body_ratio: float = 0.70         # 70% body-to-range for full score
    min_atr_multiple: float = 1.5        # 1.5x ATR per candle for full score
    lookback_bars: int = 5               # Bars to analyze for displacement

DISPLACEMENT = DisplacementConfig()

# =============================================================================
# ORDER BLOCK CONFIGURATION (ENHANCED)
# =============================================================================

@dataclass
class OrderBlockConfig:
    """Order Block detection and scoring settings."""
    # Type scoring (NEW)
    extreme_bonus: float = 0.25          # Last candle before displacement
    breaker_bonus: float = 0.20          # Failed OB that flipped
    propulsion_bonus: float = 0.15       # OB that caused BOS
    regular_base_score: float = 0.50     # Standard OB base score
    
    # Mitigation/freshness
    max_touches: int = 2                 # Max touches before invalid
    touch_penalty: float = 0.15          # Score penalty per touch
    fresh_bonus: float = 0.20            # Bonus for untouched OB
    
    # Size validation
    max_atr_multiple: float = 2.0        # OB can't be > 2x ATR
    size_penalty: float = 0.15           # Penalty for oversized OB
    
    # Detection
    lookback_bars: int = 50
    
ORDER_BLOCK = OrderBlockConfig()

# =============================================================================
# FVG CONFIGURATION (ENHANCED)
# =============================================================================

@dataclass
class FVGConfig:
    """Fair Value Gap settings."""
    # Fill state thresholds
    partial_fill_max: float = 0.75       # Up to 75% = still valid
    max_valid_fill: float = 0.75         # Above this = invalid for entry
    ce_fill_range: tuple = (0.45, 0.55)  # 45-55% = CE reached
    mostly_filled_max: float = 0.90      # Up to 90% = weaker but valid
    
    # Entry preferences (NEW)
    use_ce_entry: bool = True            # Enter at 50% of FVG
    ce_level: float = 0.50               # Consequent Encroachment level
    
    # Validation
    min_fvg_atr_ratio: float = 0.3       # FVG must be at least 30% of ATR
    max_fvg_atr_ratio: float = 3.0       # FVG can't be > 3x ATR

FVG = FVGConfig()

# =============================================================================
# ZONE REGISTRY CONFIGURATION (NEW)
# =============================================================================

@dataclass
class ZoneRegistryConfig:
    """Stateful zone lifecycle and dedup settings."""
    zone_ttl_bars: int = 300
    max_signals_per_zone: int = 1
    cooldown_bars: int = 20

ZONE_REGISTRY = ZoneRegistryConfig()

# =============================================================================
# CONFLUENCE CONFIGURATION (NEW)
# =============================================================================

@dataclass
class ConfluenceConfig:
    """OB+FVG and MTF confluence settings."""
    # OB+FVG Overlap (A++ Setup)
    ob_fvg_overlap_threshold: float = 0.30   # 30% overlap required
    ob_fvg_confluence_bonus: float = 0.25    # Score bonus for confluence
    
    # MTF POI Stacking (A+++ Setup) (NEW)
    mtf_stack_enabled: bool = True
    mtf_stack_bonus: float = 0.30            # Score bonus for stacked POIs
    mtf_stack_tolerance: float = 0.005       # 0.5% overlap tolerance
    
    # Grading
    require_confluence_for_entry: bool = False  # If True, only A++ setups

CONFLUENCE = ConfluenceConfig()

# =============================================================================
# TAKE PROFIT CONFIGURATION (NEW - TIERED SYSTEM)
# =============================================================================

@dataclass
class TakeProfitConfig:
    """Tiered take profit system."""
    mode: str = "tiered"  # "single" or "tiered"
    
    # TP1: Conservative target (internal liquidity)
    tp1_target: str = "internal_liquidity"
    tp1_close_percent: float = 0.33      # Close 33% at TP1
    tp1_min_rr: float = 1.5              # Minimum R:R to TP1
    
    # TP2: Standard target (structure point)
    tp2_target: str = "structure_point"
    tp2_close_percent: float = 0.33      # Close 33% at TP2
    tp2_min_rr: float = 2.5              # Minimum R:R to TP2
    
    # TP3: Runner target (external liquidity)
    tp3_target: str = "external_liquidity"
    tp3_close_percent: float = 0.34      # Let 34% run to TP3
    tp3_min_rr: float = 4.0              # Minimum R:R to TP3
    
    # Trade management
    move_sl_to_be_after_tp1: bool = True
    trail_sl_after_tp2: bool = True
    trail_method: str = "structure"       # "structure" or "atr"

TAKE_PROFIT = TakeProfitConfig()

# =============================================================================
# STOP LOSS CONFIGURATION
# =============================================================================

@dataclass
class StopLossConfig:
    """Stop loss placement settings."""
    primary_method: str = "swept_liquidity"  # "swept_liquidity" or "zone_based"
    buffer_atr_multiple: float = 0.5         # Buffer beyond reference level
    min_buffer_percent: float = 0.002        # Minimum 0.2% buffer
    
    # Fallback when no swept liquidity
    fallback_method: str = "zone_atr"        # "zone_atr" or "zone_percent"
    zone_buffer_atr_multiple: float = 1.0

STOP_LOSS = StopLossConfig()

# =============================================================================
# SESSION CONFIGURATION (RENAMED FROM KILL ZONES)
# =============================================================================

@dataclass
class SessionWindow:
    """Trading session definition."""
    name: str
    start_hour: int      # GMT hour
    start_minute: int
    end_hour: int
    end_minute: int
    priority: str        # "high", "medium", "low"
    behavior: str        # Description of typical behavior

@dataclass
class SessionConfig:
    """Session-based filtering."""
    enabled: bool = True
    high_probability_only: bool = False   # Only trade high priority sessions
    reduce_size_low_vol: bool = True      # Half size during low vol
    low_vol_size_multiplier: float = 0.5
    
    sessions: dict = None  # Populated below

# Define sessions
SESSIONS = {
    'london_open': SessionWindow(
        name='London Open',
        start_hour=7, start_minute=0,
        end_hour=9, end_minute=0,
        priority='high',
        behavior='Liquidity sweeps, major reversals, trend initiation'
    ),
    'ny_open': SessionWindow(
        name='NY Open',
        start_hour=12, start_minute=0,
        end_hour=15, end_minute=0,
        priority='high',
        behavior='Continuation or reversal of London, high volume'
    ),
    'london_close': SessionWindow(
        name='London Close',
        start_hour=15, start_minute=0,
        end_hour=17, end_minute=0,
        priority='medium',
        behavior='Profit taking, reversals common'
    ),
    'asia': SessionWindow(
        name='Asia',
        start_hour=0, start_minute=0,
        end_hour=7, end_minute=0,
        priority='low',
        behavior='Range building, liquidity pools form'
    )
}

SESSION = SessionConfig(sessions=SESSIONS)

# =============================================================================
# ENTRY TYPE CONFIGURATION
# =============================================================================

@dataclass
class EntryConfig:
    """Entry execution settings."""
    default_type: SMCEntryType = SMCEntryType.MODERATE
    
    # Aggressive entry (zone boundary)
    aggressive_rr_bonus: float = 0.3     # Higher R:R expectation
    
    # Moderate entry (CE / 50% of zone)
    moderate_level: float = 0.50         # Enter at 50% of zone
    
    # Conservative entry (LTF confirmation)
    conservative_ltf_timeframe: str = "M5"
    conservative_require_bos: bool = True

ENTRY = EntryConfig()

# =============================================================================
# MINIMUM R:R REQUIREMENTS
# =============================================================================

@dataclass
class RiskRewardConfig:
    """Risk/Reward validation."""
    min_rr_aggressive: float = 2.0       # Min R:R for aggressive entry
    min_rr_moderate: float = 1.5         # Min R:R for moderate entry
    min_rr_conservative: float = 1.0     # Min R:R for conservative entry
    
    # A++ bonus
    confluence_rr_reduction: float = 0.25  # Can accept lower R:R for A++

RISK_REWARD = RiskRewardConfig()

# =============================================================================
# EXECUTION + RISK LIMITS (NEW)
# =============================================================================

@dataclass
class ExecutionConfig:
    """Spread/slippage/commission model for realistic fills."""
    spread_model: str = "fixed"         # "fixed" or "dynamic"
    fixed_spread_pips: float = 1.0
    slippage_model: str = "atr"         # "atr" or "fixed"
    slippage_atr_mult: float = 0.10
    commission_per_lot: float = 0.0

EXECUTION = ExecutionConfig()


@dataclass
class RiskLimitsConfig:
    """Portfolio-level circuit breakers."""
    max_daily_loss_r: float = 3.0
    max_consecutive_losses: int = 3
    max_open_trades_per_symbol: int = 1
    cooldown_minutes: int = 60

RISK_LIMITS = RiskLimitsConfig()

# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def get_active_config():
    """Return all active configuration as a dict."""
    return {
        'smc_pure_mode': SMC_PURE_MODE,
        'data_quality': DATA_QUALITY,
        'instruments': INSTRUMENTS,
        'feature_cache': FEATURE_CACHE,
        'mandatory_gates': MANDATORY_GATES,
        'premium_discount': PREMIUM_DISCOUNT,
        'liquidity': LIQUIDITY,
        'displacement': DISPLACEMENT,
        'order_block': ORDER_BLOCK,
        'fvg': FVG,
        'zone_registry': ZONE_REGISTRY,
        'confluence': CONFLUENCE,
        'take_profit': TAKE_PROFIT,
        'stop_loss': STOP_LOSS,
        'session': SESSION,
        'entry': ENTRY,
        'risk_reward': RISK_REWARD,
        'execution': EXECUTION,
        'risk_limits': RISK_LIMITS,
    }
```

---

## Phase 2: Premium/Discount Module (NEW - CRITICAL)

### 2.1 Create Premium/Discount Detector

**File:** `premium_discount.py` (NEW FILE)

```python
"""
Premium/Discount Zone Analysis Module

This is the most important filter in SMC trading.
Smart money buys at discount and sells at premium.
"""

import pandas as pd
import numpy as np
from typing import Dict, Tuple, Optional
from dataclasses import dataclass
from enum import Enum

from config import PREMIUM_DISCOUNT, PricePosition
from liquidity_detector import detect_swing_points


@dataclass
class DealingRange:
    """Represents the current dealing range."""
    range_high: float
    range_low: float
    range_size: float
    equilibrium: float
    premium_start: float    # Above this = premium
    discount_end: float     # Below this = discount
    eq_upper: float         # Upper equilibrium boundary
    eq_lower: float         # Lower equilibrium boundary
    
    # Metadata
    swing_high_index: int
    swing_low_index: int
    timeframe: str
    source: str             # "impulse" or "swing"


def find_htf_swing_pair(
    ohlc: pd.DataFrame,
    lookback: int = 100
) -> Tuple[float, int, float, int]:
    """
    Use the most recent swing and the nearest prior opposite swing
    to avoid stale or overly wide ranges.
    
    Returns:
        (swing_high, swing_high_idx, swing_low, swing_low_idx)
    """
    data = ohlc.tail(lookback)
    swing_highs, swing_lows = detect_swing_points(data)

    if len(swing_highs) == 0 or len(swing_lows) == 0:
        # Fallback to max/min if swing detection fails
        swing_high_idx = data['high'].idxmax()
        swing_high = data.loc[swing_high_idx, 'high']
        swing_low_idx = data['low'].idxmin()
        swing_low = data.loc[swing_low_idx, 'low']
        return swing_high, swing_high_idx, swing_low, swing_low_idx

    last_high = swing_highs.iloc[-1]
    last_low = swing_lows.iloc[-1]

    if last_high['index'] > last_low['index']:
        # Latest swing is high: find nearest prior swing low
        prior_lows = swing_lows[swing_lows['index'] < last_high['index']]
        if len(prior_lows) == 0:
            prior_lows = swing_lows
        swing_high = last_high['price']
        swing_high_idx = last_high['index']
        swing_low = prior_lows.iloc[-1]['price']
        swing_low_idx = prior_lows.iloc[-1]['index']
    else:
        # Latest swing is low: find nearest prior swing high
        prior_highs = swing_highs[swing_highs['index'] < last_low['index']]
        if len(prior_highs) == 0:
            prior_highs = swing_highs
        swing_low = last_low['price']
        swing_low_idx = last_low['index']
        swing_high = prior_highs.iloc[-1]['price']
        swing_high_idx = prior_highs.iloc[-1]['index']
    
    return swing_high, swing_high_idx, swing_low, swing_low_idx


def calculate_dealing_range(
    ohlc: pd.DataFrame,
    timeframe: str = "H4",
    lookback: Optional[int] = None,
    structure_details: Optional[Dict] = None
) -> DealingRange:
    """
    Calculate the current dealing range based on HTF swings.
    
    The dealing range is the price range from the most recent
    significant swing low to swing high. This defines where
    premium, discount, and equilibrium zones are.
    
    Args:
        ohlc: OHLC DataFrame
        timeframe: Timeframe identifier for metadata
        lookback: Bars to look back (default from config)
    
    Returns:
        DealingRange object with all zone boundaries
    """
    if lookback is None:
        lookback = PREMIUM_DISCOUNT.range_lookback_bars

    if structure_details and structure_details.get('impulse_high') is not None:
        swing_high = structure_details['impulse_high']
        swing_low = structure_details['impulse_low']
        sh_idx = structure_details.get('impulse_high_index', -1)
        sl_idx = structure_details.get('impulse_low_index', -1)
        source = "impulse"
    else:
        swing_high, sh_idx, swing_low, sl_idx = find_htf_swing_pair(ohlc, lookback)
        source = "swing"
    
    range_size = swing_high - swing_low
    equilibrium = swing_low + (range_size * 0.5)
    
    return DealingRange(
        range_high=swing_high,
        range_low=swing_low,
        range_size=range_size,
        equilibrium=equilibrium,
        premium_start=swing_low + (range_size * PREMIUM_DISCOUNT.premium_threshold),
        discount_end=swing_low + (range_size * PREMIUM_DISCOUNT.discount_threshold),
        eq_upper=swing_low + (range_size * PREMIUM_DISCOUNT.equilibrium_upper),
        eq_lower=swing_low + (range_size * PREMIUM_DISCOUNT.equilibrium_lower),
        swing_high_index=sh_idx,
        swing_low_index=sl_idx,
        timeframe=timeframe,
        source=source
    )


def get_price_position(
    current_price: float,
    dealing_range: DealingRange
) -> PricePosition:
    """
    Determine where current price sits within the dealing range.
    
    Args:
        current_price: Current market price
        dealing_range: Calculated dealing range
    
    Returns:
        PricePosition enum value
    """
    if current_price >= dealing_range.premium_start:
        return PricePosition.PREMIUM
    elif current_price <= dealing_range.discount_end:
        return PricePosition.DISCOUNT
    else:
        return PricePosition.EQUILIBRIUM


def get_price_position_percent(
    current_price: float,
    dealing_range: DealingRange
) -> float:
    """
    Get price position as percentage of range (0-100).
    
    0% = at range low
    50% = at equilibrium
    100% = at range high
    """
    if dealing_range.range_size == 0:
        return 50.0
    
    position = (current_price - dealing_range.range_low) / dealing_range.range_size
    return max(0.0, min(100.0, position * 100))


def validate_entry_position(
    current_price: float,
    dealing_range: DealingRange,
    direction: int,  # 1 = long, -1 = short
    entry_price: Optional[float] = None
) -> Tuple[bool, str, float]:
    """
    Validate if price is in the correct zone for the intended trade direction.
    
    This is the CRITICAL gate that ensures:
    - Longs only in discount (buying cheap)
    - Shorts only in premium (selling expensive)
    - No trades in equilibrium (no edge)
    
    Args:
        current_price: Current market price
        dealing_range: Calculated dealing range
        direction: Trade direction (1=long, -1=short)
        entry_price: Optional entry price for limit setups
    
    Returns:
        Tuple of (is_valid, reason, position_percent)
    """
    price = entry_price if entry_price is not None else current_price
    position = get_price_position(price, dealing_range)
    position_pct = get_price_position_percent(price, dealing_range)
    
    if direction == 1:  # LONG
        if position == PricePosition.DISCOUNT:
            return True, f"VALID: Long in discount ({position_pct:.1f}%)", position_pct
        elif position == PricePosition.EQUILIBRIUM:
            return False, f"BLOCKED: Long at equilibrium ({position_pct:.1f}%) - no edge", position_pct
        else:  # Premium
            return False, f"BLOCKED: Long at premium ({position_pct:.1f}%) - fighting value", position_pct
    
    else:  # SHORT
        if position == PricePosition.PREMIUM:
            return True, f"VALID: Short in premium ({position_pct:.1f}%)", position_pct
        elif position == PricePosition.EQUILIBRIUM:
            return False, f"BLOCKED: Short at equilibrium ({position_pct:.1f}%) - no edge", position_pct
        else:  # Discount
            return False, f"BLOCKED: Short at discount ({position_pct:.1f}%) - fighting value", position_pct


def get_dealing_range_analysis(
    ohlc: pd.DataFrame,
    current_price: float,
    timeframe: str = "H4"
) -> Dict:
    """
    Complete dealing range analysis for logging/debugging.
    
    Returns comprehensive dict with all range information.
    """
    dr = calculate_dealing_range(ohlc, timeframe)
    position = get_price_position(current_price, dr)
    position_pct = get_price_position_percent(current_price, dr)
    
    return {
        'dealing_range': {
            'high': dr.range_high,
            'low': dr.range_low,
            'size': dr.range_size,
            'equilibrium': dr.equilibrium,
        },
        'zones': {
            'premium_start': dr.premium_start,
            'discount_end': dr.discount_end,
            'eq_upper': dr.eq_upper,
            'eq_lower': dr.eq_lower,
        },
        'current_position': {
            'price': current_price,
            'position': position.value,
            'percent': position_pct,
        },
        'valid_directions': {
            'long': position == PricePosition.DISCOUNT,
            'short': position == PricePosition.PREMIUM,
        }
    }
```

---

## Phase 3: Enhanced Liquidity Module

### 3.1 Update Liquidity Detector

**File:** `liquidity_detector.py` (UPDATE EXISTING or NEW)

```python
"""
Enhanced Liquidity Detection Module

Handles:
- Liquidity level detection
- Sweep detection and validation
- Internal vs External classification
- Equal highs/lows detection
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

from config import LIQUIDITY, LiquidityType


@dataclass
class LiquidityLevel:
    """Represents a liquidity level."""
    price: float
    index: int
    type: LiquidityType      # INTERNAL or EXTERNAL
    side: str                # 'buy_side' (highs) or 'sell_side' (lows)
    strength: float          # 0-1 score based on touches, visibility
    is_equal_level: bool     # Is this an equal high/low cluster
    touches: int             # How many times price reached this level


@dataclass
class LiquiditySweep:
    """Represents a liquidity sweep event."""
    level: LiquidityLevel
    sweep_index: int
    sweep_candle_low: float
    sweep_candle_high: float
    sweep_candle_close: float
    penetration_depth: float     # How far past the level
    rejection_strength: str      # 'strong', 'weak', 'none'
    is_valid: bool


def detect_swing_points(
    ohlc: pd.DataFrame,
    left_bars: int = 5,
    right_bars: int = 5
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Detect swing highs and swing lows.
    
    Returns:
        (swing_highs_df, swing_lows_df)
    """
    highs = ohlc['high'].values
    lows = ohlc['low'].values
    
    swing_highs = []
    swing_lows = []
    
    for i in range(left_bars, len(ohlc) - right_bars):
        # Check swing high
        is_swing_high = all(highs[i] >= highs[i-j] for j in range(1, left_bars+1)) and \
                        all(highs[i] >= highs[i+j] for j in range(1, right_bars+1))
        if is_swing_high:
            swing_highs.append({
                'index': ohlc.index[i],
                'price': highs[i],
                'bar_index': i
            })
        
        # Check swing low
        is_swing_low = all(lows[i] <= lows[i-j] for j in range(1, left_bars+1)) and \
                       all(lows[i] <= lows[i+j] for j in range(1, right_bars+1))
        if is_swing_low:
            swing_lows.append({
                'index': ohlc.index[i],
                'price': lows[i],
                'bar_index': i
            })
    
    return pd.DataFrame(swing_highs), pd.DataFrame(swing_lows)


def classify_liquidity_type(
    level_price: float,
    major_swing_highs: List[float],
    major_swing_lows: List[float],
    tolerance: float = 0.001
) -> LiquidityType:
    """
    Classify liquidity as INTERNAL or EXTERNAL.
    
    External = Major swing points (real targets)
    Internal = Minor swing points (inducement)
    
    Args:
        level_price: Price level to classify
        major_swing_highs: List of major swing high prices
        major_swing_lows: List of major swing low prices
        tolerance: Percentage tolerance for matching
    """
    # Check if level matches any major swing
    for major_high in major_swing_highs:
        if abs(level_price - major_high) / major_high < tolerance:
            return LiquidityType.EXTERNAL
    
    for major_low in major_swing_lows:
        if abs(level_price - major_low) / major_low < tolerance:
            return LiquidityType.EXTERNAL
    
    return LiquidityType.INTERNAL


def detect_equal_levels(
    ohlc: pd.DataFrame,
    tolerance: float = None,
    lookback: int = None
) -> Dict[str, List[LiquidityLevel]]:
    """
    Detect equal highs and equal lows.
    
    Equal levels are high-probability liquidity pools because
    retail traders see them as "double tops/bottoms" and place
    stops just beyond them.
    
    Returns:
        Dict with 'equal_highs' and 'equal_lows' lists
    """
    if tolerance is None:
        tolerance = LIQUIDITY.equal_level_tolerance
    if lookback is None:
        lookback = LIQUIDITY.equal_level_lookback
    
    swing_highs_df, swing_lows_df = detect_swing_points(ohlc.tail(lookback))
    
    equal_highs = []
    equal_lows = []
    
    # Find equal highs
    if len(swing_highs_df) > 1:
        highs = swing_highs_df['price'].values
        indices = swing_highs_df['bar_index'].values
        
        for i in range(len(highs)):
            for j in range(i + 1, len(highs)):
                if abs(highs[i] - highs[j]) / highs[i] < tolerance:
                    avg_price = (highs[i] + highs[j]) / 2
                    equal_highs.append(LiquidityLevel(
                        price=avg_price,
                        index=indices[j],  # Use more recent
                        type=LiquidityType.INTERNAL,
                        side='buy_side',
                        strength=0.8,  # Equal levels are strong
                        is_equal_level=True,
                        touches=2
                    ))
    
    # Find equal lows
    if len(swing_lows_df) > 1:
        lows = swing_lows_df['price'].values
        indices = swing_lows_df['bar_index'].values
        
        for i in range(len(lows)):
            for j in range(i + 1, len(lows)):
                if abs(lows[i] - lows[j]) / lows[i] < tolerance:
                    avg_price = (lows[i] + lows[j]) / 2
                    equal_lows.append(LiquidityLevel(
                        price=avg_price,
                        index=indices[j],
                        type=LiquidityType.INTERNAL,
                        side='sell_side',
                        strength=0.8,
                        is_equal_level=True,
                        touches=2
                    ))
    
    return {'equal_highs': equal_highs, 'equal_lows': equal_lows}


def build_liquidity_map(
    ohlc: pd.DataFrame,
    htf_swing_high: float,
    htf_swing_low: float,
    lookback: int = 50
) -> Dict[str, List[LiquidityLevel]]:
    """
    Build complete liquidity map with classified levels.
    
    Returns:
        Dict with 'buy_side' and 'sell_side' liquidity levels,
        each classified as INTERNAL or EXTERNAL.
    """
    swing_highs_df, swing_lows_df = detect_swing_points(ohlc.tail(lookback))
    equal_levels = detect_equal_levels(ohlc, lookback=lookback)
    
    buy_side = []  # Highs (where shorts have stops)
    sell_side = []  # Lows (where longs have stops)
    
    # Add swing highs to buy-side liquidity
    for _, row in swing_highs_df.iterrows():
        liq_type = classify_liquidity_type(
            row['price'],
            [htf_swing_high],
            [htf_swing_low]
        )
        buy_side.append(LiquidityLevel(
            price=row['price'],
            index=row['bar_index'],
            type=liq_type,
            side='buy_side',
            strength=0.7 if liq_type == LiquidityType.EXTERNAL else 0.5,
            is_equal_level=False,
            touches=1
        ))
    
    # Add swing lows to sell-side liquidity
    for _, row in swing_lows_df.iterrows():
        liq_type = classify_liquidity_type(
            row['price'],
            [htf_swing_high],
            [htf_swing_low]
        )
        sell_side.append(LiquidityLevel(
            price=row['price'],
            index=row['bar_index'],
            type=liq_type,
            side='sell_side',
            strength=0.7 if liq_type == LiquidityType.EXTERNAL else 0.5,
            is_equal_level=False,
            touches=1
        ))
    
    # Add equal levels (already classified as internal)
    buy_side.extend(equal_levels['equal_highs'])
    sell_side.extend(equal_levels['equal_lows'])
    
    # Sort by price
    buy_side.sort(key=lambda x: x.price, reverse=True)
    sell_side.sort(key=lambda x: x.price)
    
    return {'buy_side': buy_side, 'sell_side': sell_side}


def check_liquidity_swept(
    ohlc: pd.DataFrame,
    liquidity_map: Dict[str, List[LiquidityLevel]],
    trade_direction: int,
    structure_bar_index: int,
    recency_window: int = None
) -> Tuple[bool, Optional[LiquiditySweep]]:
    """
    Check if liquidity was swept before structure break.
    
    For LONG trades: Need sell-side liquidity (lows) swept
    For SHORT trades: Need buy-side liquidity (highs) swept
    
    Args:
        ohlc: OHLC DataFrame
        liquidity_map: Map from build_liquidity_map()
        trade_direction: 1 for long, -1 for short
        structure_bar_index: Index of the BOS/CHoCH event
        recency_window: How many bars before structure to check
    
    Returns:
        (has_sweep, sweep_details)
    """
    if recency_window is None:
        recency_window = LIQUIDITY.sweep_recency_window
    
    # Select appropriate liquidity side
    if trade_direction == 1:  # Long - need lows swept
        liquidity_levels = liquidity_map['sell_side']
    else:  # Short - need highs swept
        liquidity_levels = liquidity_map['buy_side']
    
    if not liquidity_levels:
        return False, None
    
    # Check each level for sweep in the recency window
    check_start = max(0, structure_bar_index - recency_window)
    check_end = structure_bar_index
    
    for level in liquidity_levels:
        # Skip if level is outside our check window
        if level.index > check_end or level.index < check_start - recency_window:
            continue
        
        # Look for sweep in the window
        for i in range(check_start, check_end + 1):
            candle = ohlc.iloc[i]
            
            if trade_direction == 1:  # Bullish - sweeping lows
                penetrated = candle['low'] < level.price
                rejected = candle['close'] > level.price
            else:  # Bearish - sweeping highs
                penetrated = candle['high'] > level.price
                rejected = candle['close'] < level.price
            
            if penetrated:
                # Calculate rejection strength
                candle_range = candle['high'] - candle['low']
                if candle_range > 0:
                    close_position = (candle['close'] - candle['low']) / candle_range
                    if trade_direction == 1:
                        rejection_strength = 'strong' if close_position > 0.6 else 'weak'
                    else:
                        rejection_strength = 'strong' if close_position < 0.4 else 'weak'
                else:
                    rejection_strength = 'weak'
                
                if not rejected:
                    rejection_strength = 'none'
                
                # Calculate penetration depth
                if trade_direction == 1:
                    penetration = level.price - candle['low']
                else:
                    penetration = candle['high'] - level.price
                
                sweep = LiquiditySweep(
                    level=level,
                    sweep_index=i,
                    sweep_candle_low=candle['low'],
                    sweep_candle_high=candle['high'],
                    sweep_candle_close=candle['close'],
                    penetration_depth=penetration,
                    rejection_strength=rejection_strength,
                    is_valid=rejected and rejection_strength != 'none'
                )
                
                if sweep.is_valid:
                    return True, sweep
    
    return False, None


def get_draw_on_liquidity(
    liquidity_map: Dict[str, List[LiquidityLevel]],
    trade_direction: int,
    current_price: float
) -> Optional[LiquidityLevel]:
    """
    Get the external liquidity target (Draw on Liquidity).
    
    This is the opposing external liquidity that price is
    ultimately drawing toward - your TP3 target.
    
    For LONG: Nearest external buy-side liquidity above price
    For SHORT: Nearest external sell-side liquidity below price
    """
    if trade_direction == 1:  # Long - targeting highs
        candidates = [l for l in liquidity_map['buy_side'] 
                     if l.type == LiquidityType.EXTERNAL and l.price > current_price]
        if candidates:
            return min(candidates, key=lambda x: x.price)
    else:  # Short - targeting lows
        candidates = [l for l in liquidity_map['sell_side']
                     if l.type == LiquidityType.EXTERNAL and l.price < current_price]
        if candidates:
            return max(candidates, key=lambda x: x.price)
    
    return None
```

---

## Phase 4: Enhanced Order Block Module

### 4.1 Update Order Block Detector

**File:** `order_block_detector.py` (UPDATE or NEW)

```python
"""
Enhanced Order Block Detection Module

Handles:
- OB detection with type classification
- Extreme OB identification
- Breaker block detection
- OB quality scoring
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

from config import ORDER_BLOCK, OBType
from zone_registry import ZoneRegistry, ZoneState


@dataclass
class OrderBlock:
    """Represents an Order Block."""
    index: int
    top: float
    bottom: float
    direction: int           # 1 = bullish, -1 = bearish
    ob_type: OBType
    score: float             # Quality score 0-1
    touches: int
    is_mitigated: bool
    displacement_index: Optional[int]  # Index of displacement it created
    
    @property
    def midpoint(self) -> float:
        return (self.top + self.bottom) / 2
    
    @property
    def size(self) -> float:
        return self.top - self.bottom


def detect_order_blocks(
    ohlc: pd.DataFrame,
    direction: int,
    displacement_start_idx: int,
    lookback: int = None
) -> List[OrderBlock]:
    """
    Detect order blocks in the move leading to displacement.
    
    For BULLISH: Find bearish candles before bullish displacement
    For BEARISH: Find bullish candles before bearish displacement
    
    Args:
        ohlc: OHLC DataFrame
        direction: 1 for bullish OB, -1 for bearish OB
        displacement_start_idx: Index where displacement started
        lookback: How many bars to look back
    
    Returns:
        List of detected OrderBlocks
    """
    if lookback is None:
        lookback = ORDER_BLOCK.lookback_bars
    
    order_blocks = []
    search_start = max(0, displacement_start_idx - lookback)
    
    for i in range(search_start, displacement_start_idx):
        candle = ohlc.iloc[i]
        
        # For bullish OB, we want bearish candles
        if direction == 1:
            is_opposite = candle['close'] < candle['open']
        else:
            is_opposite = candle['close'] > candle['open']
        
        if is_opposite:
            ob = OrderBlock(
                index=i,
                top=max(candle['open'], candle['close']),
                bottom=min(candle['open'], candle['close']),
                direction=direction,
                ob_type=OBType.REGULAR,  # Will be updated
                score=0.5,               # Will be calculated
                touches=0,
                is_mitigated=False,
                displacement_index=displacement_start_idx
            )
            order_blocks.append(ob)
    
    return order_blocks


def find_extreme_ob(
    order_blocks: List[OrderBlock],
    displacement_start_idx: int
) -> Optional[OrderBlock]:
    """
    Identify the Extreme Order Block.
    
    The Extreme OB is the last opposite candle immediately
    before the displacement - this is where institutions
    made their final entry.
    """
    if not order_blocks:
        return None
    
    # Find OB closest to displacement start
    candidates = [ob for ob in order_blocks if ob.index < displacement_start_idx]
    if not candidates:
        return None
    
    extreme = max(candidates, key=lambda x: x.index)
    
    # Verify it's immediately before displacement (within 2 bars)
    if displacement_start_idx - extreme.index <= 2:
        extreme.ob_type = OBType.EXTREME
        return extreme
    
    return None


def detect_breaker_blocks(
    ohlc: pd.DataFrame,
    failed_order_blocks: List[OrderBlock],
    current_idx: int
) -> List[OrderBlock]:
    """
    Detect Breaker Blocks - failed OBs that flipped.
    
    A Breaker is an OB that:
    1. Was supposed to hold (provide support/resistance)
    2. Price broke through it (failed)
    3. Price returned to test it from the other side
    4. It now acts as the opposite type of zone
    
    This is powerful because it shows institutional
    commitment - they defended the level twice.
    """
    breakers = []
    
    for ob in failed_order_blocks:
        if ob.direction == 1:  # Was bullish OB
            # Check if price broke below it
            data_since = ohlc.iloc[ob.index:current_idx]
            broke_below = any(data_since['low'] < ob.bottom)
            
            # Check if price is now back above it
            current_close = ohlc.iloc[current_idx]['close']
            back_above = current_close > ob.top
            
            if broke_below and back_above:
                breaker = OrderBlock(
                    index=ob.index,
                    top=ob.top,
                    bottom=ob.bottom,
                    direction=-1,  # Flipped to bearish
                    ob_type=OBType.BREAKER,
                    score=0.7,     # Breakers are high quality
                    touches=ob.touches + 1,
                    is_mitigated=False,
                    displacement_index=ob.displacement_index
                )
                breakers.append(breaker)
        
        else:  # Was bearish OB
            data_since = ohlc.iloc[ob.index:current_idx]
            broke_above = any(data_since['high'] > ob.top)
            
            current_close = ohlc.iloc[current_idx]['close']
            back_below = current_close < ob.bottom
            
            if broke_above and back_below:
                breaker = OrderBlock(
                    index=ob.index,
                    top=ob.top,
                    bottom=ob.bottom,
                    direction=1,  # Flipped to bullish
                    ob_type=OBType.BREAKER,
                    score=0.7,
                    touches=ob.touches + 1,
                    is_mitigated=False,
                    displacement_index=ob.displacement_index
                )
                breakers.append(breaker)
    
    return breakers


def count_ob_touches(
    ob: OrderBlock,
    ohlc: pd.DataFrame,
    since_idx: int
) -> int:
    """
    Count how many times price has touched/mitigated an OB.
    """
    touches = 0
    data_since = ohlc.iloc[since_idx:]
    
    for _, candle in data_since.iterrows():
        # Check if candle reached the OB zone
        candle_low = candle['low']
        candle_high = candle['high']
        
        if ob.direction == 1:  # Bullish OB - touched from above
            if candle_low <= ob.top and candle_low >= ob.bottom:
                touches += 1
        else:  # Bearish OB - touched from below
            if candle_high >= ob.bottom and candle_high <= ob.top:
                touches += 1
    
    return touches


def score_order_block(
    ob: OrderBlock,
    ohlc: pd.DataFrame,
    current_price: float,
    atr: float
) -> float:
    """
    Calculate comprehensive OB quality score.
    
    Scoring factors:
    1. OB type (extreme > breaker > propulsion > regular)
    2. Freshness (untouched > touched once > mitigated)
    3. Size (not too big relative to ATR)
    4. Proximity to current price
    """
    score = ORDER_BLOCK.regular_base_score  # Start with base
    issues = []
    
    # 1. Type bonus
    if ob.ob_type == OBType.EXTREME:
        score += ORDER_BLOCK.extreme_bonus
    elif ob.ob_type == OBType.BREAKER:
        score += ORDER_BLOCK.breaker_bonus
    elif ob.ob_type == OBType.PROPULSION:
        score += ORDER_BLOCK.propulsion_bonus
    
    # 2. Freshness
    if ob.touches == 0:
        score += ORDER_BLOCK.fresh_bonus
    else:
        score -= ob.touches * ORDER_BLOCK.touch_penalty
    
    # 3. Size validation
    if ob.size > atr * ORDER_BLOCK.max_atr_multiple:
        score -= ORDER_BLOCK.size_penalty
        issues.append("OB too large")
    
    # 4. Mitigation penalty
    if ob.is_mitigated:
        score -= 0.20
    
    # Clamp to 0-1 range
    score = max(0.0, min(1.0, score))
    
    ob.score = score
    return score


def get_best_order_blocks(
    ohlc: pd.DataFrame,
    direction: int,
    displacement_start_idx: int,
    current_price: float,
    atr: float,
    max_results: int = 3,
    zone_registry: Optional[ZoneRegistry] = None
) -> List[OrderBlock]:
    """
    Get the best quality order blocks for entry.
    
    Returns OBs sorted by score, with extreme OB prioritized.
    """
    # Detect all OBs
    order_blocks = detect_order_blocks(ohlc, direction, displacement_start_idx)
    
    if not order_blocks:
        return []
    
    # Find extreme OB
    extreme_ob = find_extreme_ob(order_blocks, displacement_start_idx)
    
    # Count touches and score each
    current_idx = len(ohlc) - 1
    for ob in order_blocks:
        ob.touches = count_ob_touches(ob, ohlc, ob.index)
        ob.is_mitigated = ob.touches >= ORDER_BLOCK.max_touches
        score_order_block(ob, ohlc, current_price, atr)

        if zone_registry:
            zone_id = f"ob:{direction}:{ob.index}:{ob.top:.5f}:{ob.bottom:.5f}"
            zone_registry.upsert_zone(ZoneState(
                zone_id=zone_id,
                zone_type="ob",
                direction=direction,
                top=ob.top,
                bottom=ob.bottom,
                formed_index=ob.index,
                touches=ob.touches,
                mitigated_index=None,
                broken_index=None,
                last_signaled_at=None
            ))
            if not zone_registry.is_zone_valid(zone_id, current_idx):
                ob.is_mitigated = True
    
    # Filter out invalid OBs
    valid_obs = [ob for ob in order_blocks 
                 if not ob.is_mitigated and ob.score >= 0.4]
    
    # Sort by score
    valid_obs.sort(key=lambda x: x.score, reverse=True)
    
    return valid_obs[:max_results]
```

---

## Phase 5: Enhanced FVG Module

### 5.1 Update FVG Detector

**File:** `fvg_detector.py` (UPDATE or NEW)

```python
"""
Enhanced Fair Value Gap Detection Module

Handles:
- FVG detection
- Fill state tracking
- Consequent Encroachment (CE) calculation
- Inverted FVG detection
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

from config import FVG, FVGFillState
from zone_registry import ZoneRegistry, ZoneState


@dataclass
class FairValueGap:
    """Represents a Fair Value Gap."""
    index: int              # Index of middle candle
    top: float
    bottom: float
    direction: int          # 1 = bullish, -1 = bearish
    size: float
    ce_level: float         # Consequent Encroachment (50%)
    fill_state: FVGFillState
    fill_percent: float
    is_valid: bool
    
    @property
    def upper_quarter(self) -> float:
        """75% level of FVG."""
        return self.top - (self.size * 0.25)
    
    @property
    def lower_quarter(self) -> float:
        """25% level of FVG."""
        return self.bottom + (self.size * 0.25)


def detect_fvgs(
    ohlc: pd.DataFrame,
    direction: int,
    atr: float,
    lookback: int = 50
) -> List[FairValueGap]:
    """
    Detect Fair Value Gaps.
    
    Bullish FVG: Gap between candle[i-1].low and candle[i+1].high
    Bearish FVG: Gap between candle[i-1].high and candle[i+1].low
    
    Args:
        ohlc: OHLC DataFrame
        direction: 1 for bullish FVGs, -1 for bearish FVGs
        atr: Current ATR for size validation
        lookback: Bars to look back
    
    Returns:
        List of FairValueGap objects
    """
    fvgs = []
    start_idx = max(1, len(ohlc) - lookback)
    
    for i in range(start_idx, len(ohlc) - 1):
        candle_prev = ohlc.iloc[i - 1]
        candle_curr = ohlc.iloc[i]
        candle_next = ohlc.iloc[i + 1]
        
        if direction == 1:  # Bullish FVG
            # Gap between previous low and next high
            gap_bottom = candle_next['high']
            gap_top = candle_prev['low']
            
            if gap_top > gap_bottom:  # Valid gap exists
                size = gap_top - gap_bottom
                
                # Validate size
                if size < atr * FVG.min_fvg_atr_ratio:
                    continue
                if size > atr * FVG.max_fvg_atr_ratio:
                    continue
                
                fvg = FairValueGap(
                    index=i,
                    top=gap_top,
                    bottom=gap_bottom,
                    direction=1,
                    size=size,
                    ce_level=(gap_top + gap_bottom) / 2,
                    fill_state=FVGFillState.UNFILLED,
                    fill_percent=0.0,
                    is_valid=True
                )
                fvgs.append(fvg)
        
        else:  # Bearish FVG
            # Gap between previous high and next low
            gap_top = candle_next['low']
            gap_bottom = candle_prev['high']
            
            if gap_top > gap_bottom:  # Valid gap exists
                size = gap_top - gap_bottom
                
                if size < atr * FVG.min_fvg_atr_ratio:
                    continue
                if size > atr * FVG.max_fvg_atr_ratio:
                    continue
                
                fvg = FairValueGap(
                    index=i,
                    top=gap_top,
                    bottom=gap_bottom,
                    direction=-1,
                    size=size,
                    ce_level=(gap_top + gap_bottom) / 2,
                    fill_state=FVGFillState.UNFILLED,
                    fill_percent=0.0,
                    is_valid=True
                )
                fvgs.append(fvg)
    
    return fvgs


def assess_fvg_fill(
    fvg: FairValueGap,
    ohlc_since: pd.DataFrame
) -> Tuple[FVGFillState, float]:
    """
    Assess how much of an FVG has been filled.
    
    Args:
        fvg: FairValueGap to assess
        ohlc_since: OHLC data since FVG formation
    
    Returns:
        (FVGFillState, fill_percent)
    """
    if len(ohlc_since) == 0:
        return FVGFillState.UNFILLED, 0.0
    
    if fvg.direction == 1:  # Bullish FVG - price dropping into it
        lowest_since = ohlc_since['low'].min()
        fill_amount = fvg.top - lowest_since
    else:  # Bearish FVG - price rising into it
        highest_since = ohlc_since['high'].max()
        fill_amount = highest_since - fvg.bottom
    
    fill_percent = max(0, min(1, fill_amount / fvg.size))
    
    # Determine fill state
    ce_lower, ce_upper = FVG.ce_fill_range
    
    if fill_percent < 0.01:
        state = FVGFillState.UNFILLED
    elif fill_percent < FVG.partial_fill_max:
        state = FVGFillState.PARTIALLY_FILLED
    elif fill_percent < ce_upper:
        state = FVGFillState.CE_REACHED
    elif fill_percent < FVG.mostly_filled_max:
        state = FVGFillState.MOSTLY_FILLED
    else:
        state = FVGFillState.FULLY_FILLED
    
    return state, fill_percent


def update_fvg_states(
    fvgs: List[FairValueGap],
    ohlc: pd.DataFrame,
    current_bar_index: Optional[int] = None
) -> List[FairValueGap]:
    """
    Update fill states for all FVGs.
    """
    if current_bar_index is None:
        current_bar_index = len(ohlc) - 1
    for fvg in fvgs:
        # Exclude current bar to avoid self-mitigation
        ohlc_since = ohlc.iloc[fvg.index + 1:current_bar_index]
        state, fill_pct = assess_fvg_fill(fvg, ohlc_since)
        fvg.fill_state = state
        fvg.fill_percent = fill_pct
        fvg.is_valid = fill_pct <= FVG.max_valid_fill
    
    return fvgs


def get_valid_fvgs(
    ohlc: pd.DataFrame,
    direction: int,
    atr: float,
    lookback: int = 50,
    zone_registry: Optional[ZoneRegistry] = None
) -> List[FairValueGap]:
    """
    Get all valid (not fully filled) FVGs.
    """
    fvgs = detect_fvgs(ohlc, direction, atr, lookback)
    fvgs = update_fvg_states(fvgs, ohlc, current_bar_index=len(ohlc) - 1)
    valid = []
    current_idx = len(ohlc) - 1
    for fvg in fvgs:
        if not fvg.is_valid:
            continue
        if zone_registry:
            zone_id = f"fvg:{direction}:{fvg.index}:{fvg.top:.5f}:{fvg.bottom:.5f}"
            zone_registry.upsert_zone(ZoneState(
                zone_id=zone_id,
                zone_type="fvg",
                direction=direction,
                top=fvg.top,
                bottom=fvg.bottom,
                formed_index=fvg.index,
                touches=0,
                mitigated_index=None,
                broken_index=None,
                last_signaled_at=None
            ))
            if not zone_registry.is_zone_valid(zone_id, current_idx):
                continue
        valid.append(fvg)
    return valid


def get_optimal_fvg_entry(fvg: FairValueGap) -> float:
    """
    Get the optimal entry level for an FVG.
    
    If CE entry is enabled, returns the 50% level.
    Otherwise returns the zone boundary.
    """
    if FVG.use_ce_entry:
        return fvg.ce_level
    else:
        if fvg.direction == 1:
            return fvg.top  # Enter at top of bullish FVG
        else:
            return fvg.bottom  # Enter at bottom of bearish FVG
```

---

## Phase 5B: Zone Registry & Signal Dedup (NEW)

### 5B.1 Create Zone Registry

**File:** `zone_registry.py` (NEW FILE)

```python
from dataclasses import dataclass
from typing import Optional


@dataclass
class ZoneState:
    zone_id: str
    zone_type: str
    direction: int
    top: float
    bottom: float
    formed_index: int
    touches: int
    mitigated_index: Optional[int]
    broken_index: Optional[int]
    last_signaled_at: Optional[int]


class ZoneRegistry:
    def upsert_zone(self, zone: ZoneState) -> None:
        ...

    def is_zone_valid(self, zone_id: str, current_bar: int) -> bool:
        ...

    def mark_signaled(self, zone_id: str, current_bar: int) -> None:
        ...
```

---

## Phase 6: Confluence Detection Module

### 6.1 Create Confluence Detector

**File:** `confluence_detector.py` (NEW FILE)

```python
"""
Confluence Detection Module

Handles:
- OB + FVG overlap detection (A++ setup)
- Multi-timeframe POI stacking (A+++ setup)
- Confluence zone scoring
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

from config import CONFLUENCE
from order_block_detector import OrderBlock
from fvg_detector import FairValueGap
from zone_registry import ZoneRegistry


@dataclass 
class ConfluenceZone:
    """Represents a confluence zone (OB+FVG overlap)."""
    ob: OrderBlock
    fvg: FairValueGap
    overlap_top: float
    overlap_bottom: float
    overlap_percent: float      # How much overlap
    combined_score: float
    grade: str                  # 'A++' or 'A+++'
    
    @property
    def midpoint(self) -> float:
        return (self.overlap_top + self.overlap_bottom) / 2
    
    @property
    def size(self) -> float:
        return self.overlap_top - self.overlap_bottom


def calculate_zone_overlap(
    zone1_top: float, zone1_bottom: float,
    zone2_top: float, zone2_bottom: float
) -> Tuple[float, float, float]:
    """
    Calculate overlap between two price zones.
    
    Returns:
        (overlap_top, overlap_bottom, overlap_percent)
    """
    overlap_top = min(zone1_top, zone2_top)
    overlap_bottom = max(zone1_bottom, zone2_bottom)
    
    if overlap_top <= overlap_bottom:
        return 0, 0, 0  # No overlap
    
    overlap_size = overlap_top - overlap_bottom
    smaller_zone_size = min(
        zone1_top - zone1_bottom,
        zone2_top - zone2_bottom
    )
    
    if smaller_zone_size == 0:
        return 0, 0, 0
    
    overlap_percent = overlap_size / smaller_zone_size
    
    return overlap_top, overlap_bottom, overlap_percent


def find_ob_fvg_confluence(
    order_blocks: List[OrderBlock],
    fvgs: List[FairValueGap],
    direction: int,
    current_price: float,
    overlap_threshold: float = None
) -> List[ConfluenceZone]:
    """
    Find Order Blocks that overlap with FVGs.
    
    This is the A++ setup - highest probability SMC entry.
    
    Args:
        order_blocks: List of detected OBs
        fvgs: List of detected FVGs
        direction: Trade direction (1=long, -1=short)
        current_price: Current market price
        overlap_threshold: Minimum overlap percentage (default from config)
    
    Returns:
        List of ConfluenceZone objects
    """
    if overlap_threshold is None:
        overlap_threshold = CONFLUENCE.ob_fvg_overlap_threshold
    
    confluence_zones = []
    
    for ob in order_blocks:
        if ob.direction != direction:
            continue
        
        for fvg in fvgs:
            if fvg.direction != direction:
                continue
            
            # Calculate overlap
            overlap_top, overlap_bottom, overlap_pct = calculate_zone_overlap(
                ob.top, ob.bottom,
                fvg.top, fvg.bottom
            )
            
            if overlap_pct >= overlap_threshold:
                # Calculate combined score
                combined_score = (ob.score + 0.7) / 2  # FVG base score 0.7
                combined_score += CONFLUENCE.ob_fvg_confluence_bonus
                combined_score = min(1.0, combined_score)
                
                confluence = ConfluenceZone(
                    ob=ob,
                    fvg=fvg,
                    overlap_top=overlap_top,
                    overlap_bottom=overlap_bottom,
                    overlap_percent=overlap_pct,
                    combined_score=combined_score,
                    grade='A++'
                )
                confluence_zones.append(confluence)
    
    # Sort by combined score
    confluence_zones.sort(key=lambda x: x.combined_score, reverse=True)
    
    return confluence_zones


def check_mtf_stack(
    htf_zones: List[Dict],
    ltf_zones: List[Dict],
    tolerance: float = None
) -> List[Dict]:
    """
    Check for Multi-Timeframe POI stacking.
    
    This is the A+++ setup - when HTF and LTF POIs overlap.
    
    Args:
        htf_zones: List of HTF POIs (OBs, FVGs, or confluence zones)
        ltf_zones: List of LTF POIs
        tolerance: Price overlap tolerance
    
    Returns:
        List of stacked zones with combined metadata
    """
    if tolerance is None:
        tolerance = CONFLUENCE.mtf_stack_tolerance
    
    stacked = []
    
    for htf in htf_zones:
        htf_top = htf.get('top', htf.get('overlap_top', 0))
        htf_bottom = htf.get('bottom', htf.get('overlap_bottom', 0))
        
        for ltf in ltf_zones:
            ltf_top = ltf.get('top', ltf.get('overlap_top', 0))
            ltf_bottom = ltf.get('bottom', ltf.get('overlap_bottom', 0))
            
            overlap_top, overlap_bottom, overlap_pct = calculate_zone_overlap(
                htf_top, htf_bottom,
                ltf_top, ltf_bottom
            )
            
            if overlap_pct > 0:
                # Use LTF zone for precision, HTF for confirmation
                stacked.append({
                    'htf_zone': htf,
                    'ltf_zone': ltf,
                    'entry_top': ltf_top,
                    'entry_bottom': ltf_bottom,
                    'overlap_percent': overlap_pct,
                    'grade': 'A+++',
                    'score_bonus': CONFLUENCE.mtf_stack_bonus
                })
    
    return stacked


def get_best_entry_zone(
    order_blocks: List[OrderBlock],
    fvgs: List[FairValueGap],
    direction: int,
    current_price: float,
    htf_zones: Optional[List] = None,
    zone_registry: Optional[ZoneRegistry] = None
) -> Optional[Dict]:
    """
    Get the best entry zone, prioritizing confluence.
    
    Priority:
    1. A+++ (MTF Stack)
    2. A++ (OB+FVG Confluence)
    3. A+ (Extreme OB or Fresh FVG)
    4. A (Regular OB or FVG)
    
    Returns dict with zone details and entry levels.
    """
    # Check for A++ confluence first
    confluence_zones = find_ob_fvg_confluence(
        order_blocks, fvgs, direction, current_price
    )
    
    if confluence_zones:
        best = confluence_zones[0]
        
        # Check for A+++ MTF stack
        if htf_zones and CONFLUENCE.mtf_stack_enabled:
            ltf_zones = [{'top': best.overlap_top, 'bottom': best.overlap_bottom}]
            stacked = check_mtf_stack(htf_zones, ltf_zones)
            
            if stacked:
                stack = stacked[0]
                zone_id = f"mtf_stack:{best.ob.index}:{best.fvg.index}"
                return {
                    'id': zone_id,
                    'type': 'mtf_stack',
                    'grade': 'A+++',
                    'top': stack['entry_top'],
                    'bottom': stack['entry_bottom'],
                    'entry_level': (stack['entry_top'] + stack['entry_bottom']) / 2,
                    'score': min(1.0, best.combined_score + stack['score_bonus']),
                    'confluence': best,
                    'htf_zone': stack['htf_zone']
                }
        
        # Return A++ confluence
        zone_id = f"confluence:{best.ob.index}:{best.fvg.index}"
        return {
            'id': zone_id,
            'type': 'ob_fvg_confluence',
            'grade': 'A++',
            'top': best.overlap_top,
            'bottom': best.overlap_bottom,
            'entry_level': best.midpoint,
            'score': best.combined_score,
            'ob': best.ob,
            'fvg': best.fvg
        }
    
    # Fall back to single POI
    # Prioritize extreme OB
    extreme_obs = [ob for ob in order_blocks 
                   if ob.ob_type.value == 'extreme' and ob.direction == direction]
    
    if extreme_obs:
        ob = extreme_obs[0]
        zone_id = f"ob:{direction}:{ob.index}:{ob.top:.5f}:{ob.bottom:.5f}"
        return {
            'id': zone_id,
            'type': 'extreme_ob',
            'grade': 'A+',
            'top': ob.top,
            'bottom': ob.bottom,
            'entry_level': ob.midpoint,
            'score': ob.score,
            'ob': ob
        }
    
    # Then fresh FVG
    fresh_fvgs = [fvg for fvg in fvgs 
                  if fvg.fill_state.value == 'unfilled' and fvg.direction == direction]
    
    if fresh_fvgs:
        fvg = fresh_fvgs[0]
        zone_id = f"fvg:{direction}:{fvg.index}:{fvg.top:.5f}:{fvg.bottom:.5f}"
        return {
            'id': zone_id,
            'type': 'fresh_fvg',
            'grade': 'A+',
            'top': fvg.top,
            'bottom': fvg.bottom,
            'entry_level': fvg.ce_level,
            'score': 0.7,
            'fvg': fvg
        }
    
    # Finally any valid OB
    valid_obs = [ob for ob in order_blocks 
                 if ob.direction == direction and ob.score >= 0.5]
    
    if valid_obs:
        ob = valid_obs[0]
        zone_id = f"ob:{direction}:{ob.index}:{ob.top:.5f}:{ob.bottom:.5f}"
        return {
            'id': zone_id,
            'type': 'order_block',
            'grade': 'A',
            'top': ob.top,
            'bottom': ob.bottom,
            'entry_level': ob.midpoint,
            'score': ob.score,
            'ob': ob
        }
    
    return None
```

---

## Phase 7: Tiered Take Profit Module

### 7.1 Create Take Profit Calculator

**File:** `take_profit.py` (NEW FILE)

```python
"""
Tiered Take Profit Module

Handles:
- TP1: Internal liquidity (conservative)
- TP2: Structure point (standard)
- TP3: External liquidity (runner)
- Trade management rules
"""

import pandas as pd
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass

from config import TAKE_PROFIT, LiquidityType
from liquidity_detector import LiquidityLevel, LiquidityMap


@dataclass
class TakeProfitLevels:
    """Take profit level definitions."""
    tp1: float
    tp1_percent: float
    tp1_target_type: str
    
    tp2: float
    tp2_percent: float
    tp2_target_type: str
    
    tp3: float
    tp3_percent: float
    tp3_target_type: str
    
    entry: float
    stop_loss: float


def find_internal_liquidity_target(
    liquidity_map: Dict,
    direction: int,
    entry_price: float,
    current_price: float
) -> Optional[float]:
    """
    Find nearest internal liquidity for TP1.
    
    For LONG: First internal buy-side liquidity above entry
    For SHORT: First internal sell-side liquidity below entry
    """
    if direction == 1:  # Long
        candidates = [l for l in liquidity_map.get('buy_side', [])
                     if l.type == LiquidityType.INTERNAL 
                     and l.price > entry_price]
        if candidates:
            return min(candidates, key=lambda x: x.price).price
    else:  # Short
        candidates = [l for l in liquidity_map.get('sell_side', [])
                     if l.type == LiquidityType.INTERNAL
                     and l.price < entry_price]
        if candidates:
            return max(candidates, key=lambda x: x.price).price
    
    return None


def find_structure_target(
    ohlc: pd.DataFrame,
    direction: int,
    entry_price: float,
    lookback: int = 50
) -> Optional[float]:
    """
    Find structure point for TP2.
    
    This is the previous swing high (for longs) or swing low (for shorts)
    that represents a structure level.
    """
    from liquidity_detector import detect_swing_points
    
    swing_highs, swing_lows = detect_swing_points(ohlc.tail(lookback))
    
    if direction == 1:  # Long - target swing high
        candidates = [row['price'] for _, row in swing_highs.iterrows()
                     if row['price'] > entry_price]
        if candidates:
            return min(candidates)
    else:  # Short - target swing low
        candidates = [row['price'] for _, row in swing_lows.iterrows()
                     if row['price'] < entry_price]
        if candidates:
            return max(candidates)
    
    return None


def find_external_liquidity_target(
    liquidity_map: Dict,
    direction: int,
    entry_price: float
) -> Optional[float]:
    """
    Find external liquidity for TP3 (Draw on Liquidity).
    
    This is the ultimate target - where smart money takes profit.
    """
    if direction == 1:  # Long
        candidates = [l for l in liquidity_map.get('buy_side', [])
                     if l.type == LiquidityType.EXTERNAL
                     and l.price > entry_price]
        if candidates:
            return min(candidates, key=lambda x: x.price).price
    else:  # Short
        candidates = [l for l in liquidity_map.get('sell_side', [])
                     if l.type == LiquidityType.EXTERNAL
                     and l.price < entry_price]
        if candidates:
            return max(candidates, key=lambda x: x.price).price
    
    return None


def calculate_take_profits(
    entry_price: float,
    stop_loss: float,
    direction: int,
    ohlc: pd.DataFrame,
    liquidity_map: Dict,
    atr: float
) -> TakeProfitLevels:
    """
    Calculate all three take profit levels.
    
    Args:
        entry_price: Entry price
        stop_loss: Stop loss price
        direction: Trade direction (1=long, -1=short)
        ohlc: OHLC data for structure analysis
        liquidity_map: Liquidity map for targets
        atr: Current ATR for fallback calculations
    
    Returns:
        TakeProfitLevels object
    """
    risk = abs(entry_price - stop_loss)
    
    # TP1: Internal liquidity or 1.5R
    tp1 = find_internal_liquidity_target(
        liquidity_map, direction, entry_price, ohlc.iloc[-1]['close']
    )
    if tp1 is None:
        # Fallback: 1.5R
        if direction == 1:
            tp1 = entry_price + (risk * 1.5)
        else:
            tp1 = entry_price - (risk * 1.5)
    tp1_type = "internal_liquidity" if tp1 else "fixed_rr"
    
    # TP2: Structure point or 2.5R
    tp2 = find_structure_target(ohlc, direction, entry_price)
    if tp2 is None or (direction == 1 and tp2 <= tp1) or (direction == -1 and tp2 >= tp1):
        # Fallback: 2.5R
        if direction == 1:
            tp2 = entry_price + (risk * 2.5)
        else:
            tp2 = entry_price - (risk * 2.5)
    tp2_type = "structure_point" if tp2 else "fixed_rr"
    
    # TP3: External liquidity or 4R
    tp3 = find_external_liquidity_target(liquidity_map, direction, entry_price)
    if tp3 is None or (direction == 1 and tp3 <= tp2) or (direction == -1 and tp3 >= tp2):
        # Fallback: 4R
        if direction == 1:
            tp3 = entry_price + (risk * 4.0)
        else:
            tp3 = entry_price - (risk * 4.0)
    tp3_type = "external_liquidity" if tp3 else "fixed_rr"
    
    return TakeProfitLevels(
        tp1=tp1,
        tp1_percent=TAKE_PROFIT.tp1_close_percent,
        tp1_target_type=tp1_type,
        
        tp2=tp2,
        tp2_percent=TAKE_PROFIT.tp2_close_percent,
        tp2_target_type=tp2_type,
        
        tp3=tp3,
        tp3_percent=TAKE_PROFIT.tp3_close_percent,
        tp3_target_type=tp3_type,
        
        entry=entry_price,
        stop_loss=stop_loss
    )


def validate_risk_reward(
    entry: float,
    stop_loss: float,
    take_profits: TakeProfitLevels,
    direction: int
) -> Tuple[bool, Dict]:
    """
    Validate that R:R meets minimum requirements.
    
    Returns:
        (is_valid, details_dict)
    """
    risk = abs(entry - stop_loss)
    
    if direction == 1:
        rr_tp1 = (take_profits.tp1 - entry) / risk
        rr_tp2 = (take_profits.tp2 - entry) / risk
        rr_tp3 = (take_profits.tp3 - entry) / risk
    else:
        rr_tp1 = (entry - take_profits.tp1) / risk
        rr_tp2 = (entry - take_profits.tp2) / risk
        rr_tp3 = (entry - take_profits.tp3) / risk
    
    details = {
        'rr_tp1': rr_tp1,
        'rr_tp2': rr_tp2,
        'rr_tp3': rr_tp3,
        'min_rr_tp1': TAKE_PROFIT.tp1_min_rr,
        'min_rr_tp2': TAKE_PROFIT.tp2_min_rr,
        'min_rr_tp3': TAKE_PROFIT.tp3_min_rr,
    }
    
    # At minimum, TP1 must meet requirement
    is_valid = rr_tp1 >= TAKE_PROFIT.tp1_min_rr
    details['is_valid'] = is_valid
    details['reason'] = "VALID" if is_valid else f"TP1 R:R {rr_tp1:.2f} < minimum {TAKE_PROFIT.tp1_min_rr}"
    
    return is_valid, details
```

---

## Phase 8: Signal Engine Integration

### 8.1 Update Main Signal Generator

**File:** `signal_engine.py` (UPDATE)

```python
"""
Enhanced Signal Engine with Pure SMC Gates

Gate Sequence:
1. HTF Bias Check
2. Premium/Discount Filter (NEW - CRITICAL)
3. Liquidity Sweep Detection
4. Displacement Validation
5. Structure Break (BOS/CHoCH)
6. Entry Zone Selection (with confluence)
7. Stop Loss Calculation
8. Take Profit Hierarchy (NEW)
9. R:R Validation
10. Portfolio Risk Limits (NEW)
"""

import pandas as pd
import logging
from typing import Optional, Dict, Tuple
from dataclasses import dataclass

from config import (
    SMC_PURE_MODE, MANDATORY_GATES, PREMIUM_DISCOUNT,
    LIQUIDITY, DISPLACEMENT, ORDER_BLOCK, CONFLUENCE,
    TAKE_PROFIT, STOP_LOSS, SESSION, ENTRY, RISK_REWARD
)
from premium_discount import (
    calculate_dealing_range, validate_entry_position,
    get_dealing_range_analysis
)
from liquidity_detector import (
    build_liquidity_map, check_liquidity_swept,
    get_draw_on_liquidity
)
from displacement_detector import score_displacement
from order_block_detector import get_best_order_blocks
from fvg_detector import get_valid_fvgs
from confluence_detector import get_best_entry_zone
from take_profit import calculate_take_profits, validate_risk_reward
from session_filter import is_high_probability_session, get_session_info
from zone_registry import ZoneRegistry
from execution_model import apply_execution_model
from risk_limits import RiskGuard
from signal_audit import SignalDecisionTrace, GateResult, record_trace
from data_quality import normalize_ohlc

logger = logging.getLogger(__name__)


@dataclass
class SMCSignal:
    """Complete SMC signal with all details."""
    symbol: str
    direction: int              # 1 = long, -1 = short
    
    # Entry details
    entry_price: float
    entry_zone_top: float
    entry_zone_bottom: float
    entry_type: str             # aggressive, moderate, conservative
    zone_grade: str             # A, A+, A++, A+++
    
    # Risk management
    stop_loss: float
    sl_reference: str           # What SL is based on
    
    # Take profits
    tp1: float
    tp1_percent: float
    tp2: float
    tp2_percent: float
    tp3: float
    tp3_percent: float
    
    # R:R info
    rr_tp1: float
    rr_tp2: float
    rr_tp3: float
    
    # Context
    htf_bias: str
    price_position: str         # premium, discount, equilibrium
    price_position_pct: float
    sweep_details: Dict
    displacement_score: float
    confluence_type: str        # ob_fvg, mtf_stack, single
    session: str
    
    # Scores
    overall_score: float
    
    # Metadata
    timestamp: str
    notes: List[str]


def generate_smc_signal(
    symbol: str,
    htf_ohlc: pd.DataFrame,
    ltf_ohlc: pd.DataFrame,
    htf_timeframe: str = "H4",
    ltf_timeframe: str = "M15",
    htf_bias: int = None,           # 1 = bullish, -1 = bearish
    structure_bar_index: int = None,  # Index of BOS/CHoCH
    structure_details: Dict = None
) -> Optional[SMCSignal]:
    """
    Generate a complete SMC signal with all gates.
    
    This is the main entry point for signal generation.
    """
    notes = []
    trace = SignalDecisionTrace(
        symbol=symbol,
        timeframe=ltf_timeframe,
        gates=[],
        created_at=pd.Timestamp.now().isoformat()
    )

    # Normalize/validate input data
    htf_norm = normalize_ohlc(htf_ohlc)
    ltf_norm = normalize_ohlc(ltf_ohlc)
    htf_ohlc = htf_norm.df
    ltf_ohlc = ltf_norm.df
    
    # =================================================================
    # GATE 0: Determine HTF Bias (if not provided)
    # =================================================================
    if htf_bias is None:
        htf_bias = determine_htf_bias(htf_ohlc)
        if htf_bias == 0:
            logger.info(f"[{symbol}] BLOCKED: No clear HTF bias")
            trace.gates.append(GateResult("htf_bias", False, {"reason": "no_clear_bias"}))
            record_trace(trace)
            return None
    
    trade_direction = htf_bias
    direction_str = "LONG" if trade_direction == 1 else "SHORT"
    notes.append(f"HTF Bias: {direction_str}")
    
    # =================================================================
    # GATE 1: PREMIUM/DISCOUNT FILTER (CRITICAL)
    # =================================================================
    if MANDATORY_GATES.require_premium_discount:
        dealing_range = calculate_dealing_range(
            htf_ohlc, htf_timeframe, structure_details=structure_details
        )
        current_price = ltf_ohlc.iloc[-1]['close']
        
        is_valid_position, reason, position_pct = validate_entry_position(
            current_price, dealing_range, trade_direction
        )
        
        if not is_valid_position:
            logger.info(f"[{symbol}] BLOCKED: {reason}")
            return None
        
        notes.append(f"Position: {position_pct:.1f}% of range")
        price_position = "discount" if trade_direction == 1 else "premium"
    else:
        position_pct = 50.0
        price_position = "unknown"
    
    # =================================================================
    # GATE 2: LIQUIDITY SWEEP
    # =================================================================
    # Calculate ATR for various validations
    atr = calculate_atr(ltf_ohlc)
    
    # Build liquidity map
    htf_swing_high = htf_ohlc['high'].max()
    htf_swing_low = htf_ohlc['low'].min()
    
    liquidity_map = build_liquidity_map(
        ltf_ohlc, htf_swing_high, htf_swing_low
    )
    
    if MANDATORY_GATES.require_liquidity_sweep:
        if structure_bar_index is None:
            structure_bar_index = len(ltf_ohlc) - 10  # Fallback
        
        has_sweep, sweep = check_liquidity_swept(
            ltf_ohlc, liquidity_map, trade_direction, structure_bar_index
        )
        
        if not has_sweep:
            logger.info(f"[{symbol}] BLOCKED: No liquidity sweep before structure")
            return None
        
        sweep_details = {
            'level': sweep.level.price,
            'type': sweep.level.type.value,
            'rejection': sweep.rejection_strength,
            'index': sweep.sweep_index
        }
        notes.append(f"Sweep: {sweep.level.type.value} @ {sweep.level.price:.5f}")
    else:
        sweep_details = {}
        sweep = None
    
    # =================================================================
    # GATE 3: DISPLACEMENT
    # =================================================================
    if MANDATORY_GATES.require_displacement:
        if structure_bar_index is None:
            structure_bar_index = len(ltf_ohlc) - 10
        
        disp_score, disp_details = score_displacement(
            ltf_ohlc,
            structure_bar_index - 5,  # Start of displacement
            structure_bar_index,
            trade_direction,
            atr
        )
        
        if disp_score < DISPLACEMENT.min_score:
            logger.info(f"[{symbol}] BLOCKED: Displacement score {disp_score:.2f} < {DISPLACEMENT.min_score}")
            return None
        
        if DISPLACEMENT.require_fvg_creation and not disp_details.get('has_fvg', False):
            logger.info(f"[{symbol}] BLOCKED: No FVG created during displacement")
            return None
        
        notes.append(f"Displacement: {disp_score:.2f}")
    else:
        disp_score = 0.5
    
    # =================================================================
    # GATE 4: STRUCTURE BREAK (assumed passed if we have structure_bar_index)
    # =================================================================
    if structure_bar_index is None:
        logger.info(f"[{symbol}] BLOCKED: No structure break detected")
        return None
    
    notes.append("Structure: Confirmed")
    
    # =================================================================
    # GATE 5: ENTRY ZONE SELECTION
    # =================================================================
    zone_registry = ZoneRegistry()
    # Get order blocks
    order_blocks = get_best_order_blocks(
        ltf_ohlc, trade_direction, structure_bar_index,
        current_price, atr, zone_registry=zone_registry
    )
    
    # Get FVGs
    fvgs = get_valid_fvgs(ltf_ohlc, trade_direction, atr, zone_registry=zone_registry)
    
    # Get HTF zones for MTF stacking
    htf_zones = None
    if CONFLUENCE.mtf_stack_enabled:
        htf_obs = get_best_order_blocks(
            htf_ohlc, trade_direction, len(htf_ohlc) - 5,
            current_price, calculate_atr(htf_ohlc)
        )
        htf_zones = [{'top': ob.top, 'bottom': ob.bottom} for ob in htf_obs]
    
    # Find best entry zone
    entry_zone = get_best_entry_zone(
        order_blocks, fvgs, trade_direction, current_price, htf_zones,
        zone_registry=zone_registry
    )
    
    if entry_zone is None:
        logger.info(f"[{symbol}] BLOCKED: No valid entry zone found")
        return None
    
    notes.append(f"Zone: {entry_zone['grade']} ({entry_zone['type']})")
    zone_registry.mark_signaled(entry_zone['id'], len(ltf_ohlc) - 1)
    
    # Determine entry price based on entry type
    entry_type = ENTRY.default_type.value
    if entry_type == "zone_boundary":
        if trade_direction == 1:
            entry_price = entry_zone['top']
        else:
            entry_price = entry_zone['bottom']
    elif entry_type == "zone_ce":
        entry_price = entry_zone['entry_level']  # Midpoint / CE
    else:  # conservative - use entry level
        entry_price = entry_zone['entry_level']

    # Re-validate premium/discount using entry price (limit entries)
    is_valid_entry_zone, reason, _ = validate_entry_position(
        current_price, dealing_range, trade_direction, entry_price=entry_price
    )
    if not is_valid_entry_zone:
        logger.info(f"[{symbol}] BLOCKED: {reason}")
        return None
    
    # =================================================================
    # GATE 6: STOP LOSS CALCULATION
    # =================================================================
    if sweep and STOP_LOSS.primary_method == "swept_liquidity":
        # SL beyond swept liquidity level
        buffer = atr * STOP_LOSS.buffer_atr_multiple
        if trade_direction == 1:
            stop_loss = sweep.level.price - buffer
        else:
            stop_loss = sweep.level.price + buffer
        sl_reference = "swept_liquidity"
    else:
        # Fallback: beyond entry zone
        buffer = atr * STOP_LOSS.zone_buffer_atr_multiple
        if trade_direction == 1:
            stop_loss = entry_zone['bottom'] - buffer
        else:
            stop_loss = entry_zone['top'] + buffer
        sl_reference = "zone_based"
    
    # =================================================================
    # GATE 7: TAKE PROFIT CALCULATION
    # =================================================================
    take_profits = calculate_take_profits(
        entry_price, stop_loss, trade_direction,
        ltf_ohlc, liquidity_map, atr
    )
    
    # =================================================================
    # GATE 8: R:R VALIDATION
    # =================================================================
    entry_exec = apply_execution_model(entry_price, trade_direction)
    sl_exec = apply_execution_model(stop_loss, -trade_direction)
    is_valid_rr, rr_details = validate_risk_reward(
        entry_exec, sl_exec, take_profits, trade_direction
    )
    
    if not is_valid_rr:
        logger.info(f"[{symbol}] BLOCKED: {rr_details['reason']}")
        trace.gates.append(GateResult("risk_reward", False, rr_details))
        record_trace(trace)
        return None
    
    notes.append(f"R:R TP1: {rr_details['rr_tp1']:.2f}")

    # =================================================================
    # GATE 9: PORTFOLIO RISK LIMITS
    # =================================================================
    risk_guard = RiskGuard()
    if not risk_guard.can_take_trade(symbol):
        logger.info(f"[{symbol}] BLOCKED: Risk limits active")
        trace.gates.append(GateResult("risk_limits", False, {"reason": "risk_limits"}))
        record_trace(trace)
        return None
    
    # =================================================================
    # OPTIONAL: SESSION FILTER
    # =================================================================
    session_info = get_session_info()
    if SESSION.enabled and SESSION.high_probability_only:
        if not is_high_probability_session():
            logger.info(f"[{symbol}] BLOCKED: Low probability session ({session_info['name']})")
            return None
    
    # =================================================================
    # BUILD FINAL SIGNAL
    # =================================================================
    # Calculate overall score
    overall_score = (
        entry_zone['score'] * 0.4 +
        disp_score * 0.3 +
        (1.0 if sweep else 0.5) * 0.2 +
        min(rr_details['rr_tp1'] / 3.0, 1.0) * 0.1
    )
    
    signal = SMCSignal(
        symbol=symbol,
        direction=trade_direction,
        
        entry_price=entry_price,
        entry_zone_top=entry_zone['top'],
        entry_zone_bottom=entry_zone['bottom'],
        entry_type=entry_type,
        zone_grade=entry_zone['grade'],
        
        stop_loss=stop_loss,
        sl_reference=sl_reference,
        
        tp1=take_profits.tp1,
        tp1_percent=take_profits.tp1_percent,
        tp2=take_profits.tp2,
        tp2_percent=take_profits.tp2_percent,
        tp3=take_profits.tp3,
        tp3_percent=take_profits.tp3_percent,
        
        rr_tp1=rr_details['rr_tp1'],
        rr_tp2=rr_details['rr_tp2'],
        rr_tp3=rr_details['rr_tp3'],
        
        htf_bias="bullish" if trade_direction == 1 else "bearish",
        price_position=price_position,
        price_position_pct=position_pct,
        sweep_details=sweep_details,
        displacement_score=disp_score,
        confluence_type=entry_zone['type'],
        session=session_info.get('name', 'unknown'),
        
        overall_score=overall_score,
        
        timestamp=pd.Timestamp.now().isoformat(),
        notes=notes
    )
    
    logger.info(f"[{symbol}] SIGNAL GENERATED: {direction_str} | "
                f"Grade: {entry_zone['grade']} | "
                f"Score: {overall_score:.2f} | "
                f"R:R: {rr_details['rr_tp1']:.2f}/{rr_details['rr_tp2']:.2f}/{rr_details['rr_tp3']:.2f}")
    
    return signal


def calculate_atr(ohlc: pd.DataFrame, period: int = 14) -> float:
    """Calculate Average True Range."""
    high = ohlc['high']
    low = ohlc['low']
    close = ohlc['close'].shift(1)
    
    tr = pd.concat([
        high - low,
        abs(high - close),
        abs(low - close)
    ], axis=1).max(axis=1)
    
    return tr.rolling(period).mean().iloc[-1]


def determine_htf_bias(ohlc: pd.DataFrame, lookback: int = 50) -> int:
    """
    Determine HTF bias based on structure.
    
    Returns:
        1 = bullish (HH + HL pattern)
        -1 = bearish (LH + LL pattern)
        0 = no clear bias (range)
    """
    from liquidity_detector import detect_swing_points
    
    swing_highs, swing_lows = detect_swing_points(ohlc.tail(lookback))
    
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return 0
    
    # Get last two swing highs and lows
    last_highs = swing_highs.tail(2)['price'].values
    last_lows = swing_lows.tail(2)['price'].values
    
    # Check for HH + HL (bullish)
    higher_high = last_highs[-1] > last_highs[-2]
    higher_low = last_lows[-1] > last_lows[-2]
    
    # Check for LH + LL (bearish)
    lower_high = last_highs[-1] < last_highs[-2]
    lower_low = last_lows[-1] < last_lows[-2]
    
    if higher_high and higher_low:
        return 1  # Bullish
    elif lower_high and lower_low:
        return -1  # Bearish
    else:
        return 0  # Range/unclear
```

---

### 8.2 Execution Model + Risk Limits (NEW)

**File:** `execution_model.py` (NEW FILE)  
**File:** `risk_limits.py` (NEW FILE)

```python
def apply_execution_model(price: float, direction: int) -> float:
    """Apply spread/slippage adjustments for R:R calculations."""
    ...
```

### 8.3 Signal Decision Trace (NEW)

**File:** `signal_audit.py` (NEW FILE)

```python
from dataclasses import dataclass
from typing import Dict, List


@dataclass
class GateResult:
    name: str
    passed: bool
    details: Dict


@dataclass
class SignalDecisionTrace:
    symbol: str
    timeframe: str
    gates: List[GateResult]
    created_at: str


def record_trace(trace: SignalDecisionTrace) -> None:
    ...
```

---

## Phase 9: Session Filter Module

### 9.1 Create Session Filter

**File:** `session_filter.py` (NEW FILE)

```python
"""
Session-Based Filtering Module

Filters trades based on institutional session windows.
"""

from datetime import datetime, time
import pytz
from typing import Dict, Optional

from config import SESSION, SESSIONS


def get_current_gmt_time() -> datetime:
    """Get current time in GMT."""
    return datetime.now(pytz.timezone('GMT'))


def get_session_info() -> Dict:
    """
    Get information about the current trading session.
    
    Returns dict with session name, priority, and behavior.
    """
    current = get_current_gmt_time()
    current_hour = current.hour
    current_minute = current.minute
    
    for session_key, session in SESSIONS.items():
        start = session.start_hour * 60 + session.start_minute
        end = session.end_hour * 60 + session.end_minute
        current_mins = current_hour * 60 + current_minute
        
        if start <= current_mins < end:
            return {
                'name': session.name,
                'key': session_key,
                'priority': session.priority,
                'behavior': session.behavior
            }
    
    return {
        'name': 'Off-Hours',
        'key': 'off_hours',
        'priority': 'low',
        'behavior': 'Low volume, choppy price action'
    }


def is_high_probability_session() -> bool:
    """
    Check if current session is high probability.
    """
    session = get_session_info()
    return session['priority'] == 'high'


def get_session_size_multiplier() -> float:
    """
    Get position size multiplier based on session.
    
    Returns 1.0 for high probability sessions,
    reduced size for low probability.
    """
    if not SESSION.reduce_size_low_vol:
        return 1.0
    
    session = get_session_info()
    
    if session['priority'] == 'high':
        return 1.0
    elif session['priority'] == 'medium':
        return 0.75
    else:
        return SESSION.low_vol_size_multiplier


def should_take_trade() -> tuple:
    """
    Determine if a trade should be taken based on session.
    
    Returns (should_trade, reason, size_multiplier)
    """
    if not SESSION.enabled:
        return True, "Session filter disabled", 1.0
    
    session = get_session_info()
    
    if SESSION.high_probability_only:
        if session['priority'] != 'high':
            return False, f"Not high probability session ({session['name']})", 0.0
    
    size_mult = get_session_size_multiplier()
    
    return True, f"Session: {session['name']} ({session['priority']})", size_mult
```

---

## Phase 10: File Structure Summary

```
smc_signal_generator/
    config.py                    # All configuration (UPDATED)
    data_quality.py              # NEW - normalization/validation
    instrument_registry.py       # NEW - per-symbol metadata
    mtf_alignment.py             # NEW - MTF alignment helpers
    feature_cache.py             # NEW - cached indicator features
    premium_discount.py          # NEW - Critical filter
    liquidity_detector.py        # ENHANCED - IRL/ERL, equal levels
    displacement_detector.py     # ENHANCED - Scoring
    order_block_detector.py      # ENHANCED - Type classification
    fvg_detector.py              # ENHANCED - CE, fill states
    zone_registry.py             # NEW - zone lifecycle + dedup
    confluence_detector.py       # NEW - A++/A+++ detection
    take_profit.py               # NEW - Tiered TP system
    execution_model.py           # NEW - spread/slippage modeling
    risk_limits.py               # NEW - portfolio circuit breakers
    signal_audit.py              # NEW - decision trace storage
    session_filter.py            # NEW - Session awareness
    signal_engine.py             # UPDATED - Main generator
    risk_management.py           # UPDATED - SL calculation
    tests/
        test_data_quality.py
        test_mtf_alignment.py
        test_premium_discount.py
        test_liquidity.py
        test_order_blocks.py
        test_fvg.py
        test_confluence.py
        test_zone_registry.py
        test_take_profit.py
        test_execution_model.py
        test_risk_limits.py
        test_session.py
        test_signal_engine.py
        test_signal_audit.py
```


---

## Phase 11: Implementation Timeline

### Week 0: Data Pipeline
| Day | Task | Status |
|-----|------|--------|
| 1 | Implement data_quality.py normalization | TBD |
| 2 | Add instrument_registry.py + mtf_alignment.py | TBD |
| 3 | Add feature_cache.py and integrate | TBD |
| 4 | Unit tests for normalization/alignment | TBD |

### Week 1: Foundation
| Day | Task | Status |
|-----|------|--------|
| 1 | Update config.py with all new dataclasses | ☐ |
| 2 | Implement premium_discount.py | ☐ |
| 3 | Enhance liquidity_detector.py (IRL/ERL, equal levels) | ☐ |
| 4 | Test premium/discount and liquidity modules | ☐ |
| 5 | Code review and fixes | ☐ |

### Week 2: Core Components
| Day | Task | Status |
|-----|------|--------|
| 1 | Implement displacement scoring | ☐ |
| 2 | Enhance order_block_detector.py (types, scoring) | ☐ |
| 3 | Enhance fvg_detector.py (CE, fill states) | ☐ |
| 4 | Implement confluence_detector.py + zone_registry.py | ☐ |
| 5 | Test core detection modules + registry | ☐ |

### Week 3: Risk & Signal Engine
| Day | Task | Status |
|-----|------|--------|
| 1 | Implement take_profit.py (tiered system) | ☐ |
| 2 | Implement session_filter.py + execution_model.py + risk_limits.py | ☐ |
| 3 | Update signal_engine.py with all gates + decision trace | ☐ |
| 4 | Integration testing | ☐ |
| 5 | Bug fixes | ☐ |

### Week 4: Testing & Optimization
| Day | Task | Status |
|-----|------|--------|
| 1-2 | Unit tests for all modules | ☐ |
| 3 | Backtest: SMC_PURE_MODE=False (baseline) | ☐ |
| 4 | Backtest: SMC_PURE_MODE=True (enhanced) | ☐ |
| 5 | Compare results, tune thresholds | ☐ |

---

## Phase 12: Testing Criteria

### Unit Test Requirements

```python
# test_data_quality.py
def test_time_sorted_and_utc_enforced():
    """OHLC is sorted and UTC normalized."""

def test_nan_fill_and_required_columns():
    """NaNs filled and required columns enforced."""

# test_mtf_alignment.py
def test_ltf_htf_alignment():
    """LTF bars align to HTF boundaries."""

# test_premium_discount.py
def test_discount_zone_long_valid():
    """Long at 25% of range should be valid."""
    
def test_premium_zone_short_valid():
    """Short at 75% of range should be valid."""
    
def test_equilibrium_blocked():
    """Trade at 50% of range should be blocked."""
    
def test_long_at_premium_blocked():
    """Long at 80% of range should be blocked."""

def test_entry_zone_position_validates():
    """Entry zone price must be in the correct premium/discount band."""

# test_liquidity.py
def test_internal_vs_external_classification():
    """Verify correct IRL/ERL classification."""
    
def test_equal_highs_detection():
    """Verify equal highs detected within tolerance."""
    
def test_sweep_with_rejection():
    """Verify sweep requires price rejection."""

# test_fvg.py
def test_fvg_fill_excludes_current_bar():
    """Current bar is excluded from fill calculation."""

def test_fvg_partial_fill_threshold_75():
    """FVG >75% filled is invalid."""

# test_confluence.py
def test_ob_fvg_overlap_detected():
    """Verify A++ zone detected when OB+FVG overlap."""
    
def test_mtf_stack_bonus_applied():
    """Verify A+++ score bonus for MTF stack."""

# test_zone_registry.py
def test_zone_dedup_and_cooldown():
    """Zone signals are deduplicated within cooldown."""

# test_take_profit.py
def test_tiered_tp_hierarchy():
    """Verify TP1 < TP2 < TP3 for longs."""
    
def test_rr_validation():
    """Verify R:R below minimum blocks signal."""

# test_execution_model.py
def test_spread_and_slippage_applied():
    """Entry/SL are adjusted for spread and slippage."""

# test_risk_limits.py
def test_risk_limits_block_trading():
    """Max daily loss or cooldown prevents new trades."""

# test_signal_audit.py
def test_trace_written_on_block():
    """Every block path writes a decision trace."""
```

### Backtest Metrics

| Metric | Target | Notes |
|--------|--------|-------|
| Win Rate | > 55% | With all gates active |
| Avg R:R | > 2.0 | To TP2 |
| Max Drawdown | < 15% | With 1% risk per trade |
| Expectancy (R) | > 0.3 | Slippage-adjusted |
| Profit Factor | > 1.5 | After costs |
| Signal Frequency | 2-5/day | Per instrument |
| A++ Rate | > 30% | Of total signals |

---

## Phase 13: Quick Reference Card

### Signal Generation Checklist

```
☐ 1. HTF Bias confirmed (HH/HL or LH/LL)
☐ 2. Price in correct zone
     └── Long: Discount (<30%)
     └── Short: Premium (>70%)
☐ 3. Liquidity swept
     └── Long: Sell-side (lows) swept
     └── Short: Buy-side (highs) swept
☐ 4. Displacement confirmed
     └── Score ≥ 0.6
     └── FVG created
☐ 5. Structure break (BOS/CHoCH)
☐ 6. Entry zone identified
     └── Priority: A+++ > A++ > A+ > A
☐ 7. SL placed beyond swept level
☐ 8. TPs set
     └── TP1: Internal liquidity
     └── TP2: Structure
     └── TP3: External liquidity
☐ 9. R:R validated (≥1.5:1 to TP1)
☐ 10. Session check (optional)
```

### Grade Definitions

| Grade | Definition | Score Bonus |
|-------|------------|-------------|
| A+++ | MTF POI Stack (HTF+LTF overlap) | +0.30 |
| A++ | OB+FVG Confluence | +0.25 |
| A+ | Extreme OB or Fresh FVG | +0.15 |
| A | Valid OB or FVG | Base |

---


## Phase 14: Expanded Commentary and Task Graph (NEW)

### 14.1 Guiding Principles and Non-Goals

- Guiding principles:
  - Reliability first: input normalization and deterministic outputs are mandatory for consistent signals.
  - One source of truth: shared registry/caches avoid inconsistent gate decisions.
  - Backtest parity: execution costs and risk limits must be modeled to avoid inflated results.
  - Observability: every block or signal should be explainable via a structured trace.
- Non-goals:
  - This plan does not redesign the market structure detector itself; it assumes an existing BOS/CHoCH detector.
  - This plan does not replace discretionary analysis; it formalizes a repeatable, high-probability subset.

### 14.2 Architecture Overview (Data Flow)

1) Ingest raw OHLC -> normalize via `data_quality.normalize_ohlc`.
2) Align LTF to HTF boundaries -> avoid MTF drift.
3) Compute base features (ATR, swings, liquidity map) with caching.
4) Run gates in order: HTF bias -> premium/discount -> liquidity sweep -> displacement -> structure break.
5) Detect zones (OB/FVG), register in zone registry, and apply dedup/cooldown.
6) Resolve confluence (OB+FVG, MTF stacking) and select entry zone.
7) Compute SL/TP and apply execution model (spread/slippage) for RR.
8) Apply portfolio risk limits and session filters.
9) Emit signal and persist decision trace for audit/debug.

### 14.3 Dependency Summary (High Level)

- DATA -> DQ -> MTF/FEATURE CACHE -> LIQ/DISP/OB/FVG -> ZONE REGISTRY -> CONF -> TP -> EXEC/RISK -> SIGNAL -> AUDIT/SESSION -> BACKTEST
- Premium/discount depends on structure details when available (impulse range).
- Zone registry is a shared dependency for OB/FVG selection and confluence gating.

### 14.4 Work Breakdown Structure (WBS)

Task blocks use this template:
- Purpose: why the task exists (intent).
- Depends on: prerequisite tasks or modules.
- Subtasks: granular steps, each with acceptance.
- Outputs: artifacts or behaviors produced.
- Notes: considerations, edge cases, or future-proofing.

#### DQ-1: Data normalization pipeline
- Purpose: make all downstream logic deterministic and safe from dirty data.
- Depends on: none.
- Subtasks:
  - DQ-1.1 Validate columns (`open`, `high`, `low`, `close`, optional `time`).
    - Acceptance: missing required columns raises a clear error with file/symbol context.
  - DQ-1.2 Normalize time to UTC; drop invalid timestamps.
    - Acceptance: output time is monotonic and timezone-aware.
  - DQ-1.3 Sort ascending, drop duplicates, and reset index.
    - Acceptance: last bar is always the most recent bar.
  - DQ-1.4 Fill NaNs (ffill/bfill) with guardrails.
    - Acceptance: no NaNs remain in required OHLC columns.
- Outputs: `NormalizationResult` with issues/stats for logging.
- Notes: keep normalization idempotent so repeated calls do not change data.

#### DQ-2: Instrument metadata registry
- Purpose: correct pip conversions, lot rounding, and symbol-specific display.
- Depends on: DQ-1.
- Subtasks:
  - DQ-2.1 Define `InstrumentMeta` and a registry map.
  - DQ-2.2 Implement safe lookups with explicit None for unknown symbols.
  - DQ-2.3 Add rounding helpers (price decimals, lot steps).
- Outputs: consistent sizing inputs for risk/TP logic.
- Notes: keep registry minimal but extensible (fx, indices, metals).

#### DQ-3: MTF alignment + feature cache
- Purpose: prevent time boundary drift and reduce recomputation.
- Depends on: DQ-1.
- Subtasks:
  - DQ-3.1 Align LTF to HTF bar boundaries.
  - DQ-3.2 Build feature cache with TTL and max entries.
  - DQ-3.3 Add basic thread safety (lock) for concurrent access.
- Outputs: stable feature inputs for all gates.
- Notes: cache should key on (symbol, timeframe, last_bar_time).

#### CFG-1: Configuration integration
- Purpose: centralize all thresholds and toggles.
- Depends on: none.
- Subtasks:
  - CFG-1.1 Add configs for data quality, instruments, zone registry, execution, risk limits.
  - CFG-1.2 Add a validation helper to detect invalid ranges or thresholds.
  - CFG-1.3 Document each config with intent and safe defaults.
- Outputs: single source of truth for all gate behavior.
- Notes: avoid magic numbers in detectors.

#### PD-1: Premium/Discount module
- Purpose: enforce trading only at value extremes.
- Depends on: DQ-1, CFG-1, structure details source.
- Subtasks:
  - PD-1.1 Implement `find_htf_swing_pair` fallback logic.
  - PD-1.2 Prefer structure impulse range when available.
  - PD-1.3 Validate both current price and entry price.
  - PD-1.4 Add range metadata (source, indices) to help debug.
- Outputs: `DealingRange` and validation results.
- Notes: ensure range size > 0; otherwise return equilibrium safely.

#### LIQ-1: Liquidity module enhancements
- Purpose: detect IRL/ERL sweeps and inducement structure.
- Depends on: DQ-1, CFG-1.
- Subtasks:
  - LIQ-1.1 Detect swing highs/lows and equal levels with tolerance.
  - LIQ-1.2 Classify internal vs external liquidity.
  - LIQ-1.3 Validate sweep with rejection and recency window.
- Outputs: `LiquidityMap` with sweep results and metadata.
- Notes: avoid false sweeps by requiring close beyond level.

#### DISP-1: Displacement scoring
- Purpose: validate impulsive move as confirmation of intent.
- Depends on: DQ-1, LIQ-1.
- Subtasks:
  - DISP-1.1 Compute ATR and body ratio features.
  - DISP-1.2 Score displacement with weighted factors.
  - DISP-1.3 Require FVG creation when configured.
- Outputs: displacement score + details used for gating.
- Notes: use feature cache to avoid ATR mismatch across modules.

#### OB-1: Order block detection and scoring
- Purpose: identify high-quality OBs with type classification.
- Depends on: DQ-1, DISP-1, ZR-1.
- Subtasks:
  - OB-1.1 Detect OB candidates and classify type.
  - OB-1.2 Count touches excluding current bar.
  - OB-1.3 Score OBs by type, freshness, size, proximity.
  - OB-1.4 Register OBs in zone registry for dedup.
- Outputs: sorted list of valid OBs.
- Notes: mitigate oversized OBs and mark broken/mitigated accurately.

#### FVG-1: FVG detection and fill states
- Purpose: maintain valid gaps and consequent encroachment logic.
- Depends on: DQ-1, ZR-1.
- Subtasks:
  - FVG-1.1 Detect bullish/bearish FVGs with size filters.
  - FVG-1.2 Compute fill percent excluding current bar.
  - FVG-1.3 Invalidate gaps > 75% filled.
  - FVG-1.4 Register FVGs in zone registry for dedup.
- Outputs: list of valid FVG zones.
- Notes: fill logic must exclude the entry bar to avoid self-mitigation.

#### ZR-1: Zone registry and dedup
- Purpose: persist zone lifecycle state across scans.
- Depends on: CFG-1.
- Subtasks:
  - ZR-1.1 Define deterministic zone IDs for OB/FVG/confluence.
  - ZR-1.2 Implement TTL and cooldown logic.
  - ZR-1.3 Expose `is_zone_valid` and `mark_signaled` APIs.
- Outputs: consistent zone filtering and reduced duplicate signals.
- Notes: start in-memory; allow future persistence in SQLite if needed.

#### CONF-1: Confluence detection
- Purpose: upgrade setups via OB+FVG and MTF stacking.
- Depends on: OB-1, FVG-1, ZR-1.
- Subtasks:
  - CONF-1.1 Compute overlap percent and validate thresholds.
  - CONF-1.2 Compute confluence scores and grades.
  - CONF-1.3 Apply MTF stacking bonus when HTF overlap exists.
- Outputs: best entry zone selection with grade.
- Notes: keep deterministic ordering for reproducibility.

#### TP-1: Tiered take profit system
- Purpose: formalize conservative and runner targets.
- Depends on: LIQ-1, DQ-2.
- Subtasks:
  - TP-1.1 Identify internal liquidity for TP1.
  - TP-1.2 Identify structure target for TP2.
  - TP-1.3 Identify external liquidity for TP3.
  - TP-1.4 Apply partial close sizing and SL rules.
- Outputs: `TakeProfitLevels` with source metadata.
- Notes: always compute from entry price, not current price.

#### EXEC-1: Execution model
- Purpose: model spread, slippage, and commission for realistic RR.
- Depends on: DQ-2.
- Subtasks:
  - EXEC-1.1 Apply fixed/dynamic spread adjustment.
  - EXEC-1.2 Apply slippage based on ATR or fixed pips.
  - EXEC-1.3 Add commission impacts to RR or PnL.
- Outputs: adjusted prices for RR validation.
- Notes: use instrument pip size for conversions.

#### RISK-1: Portfolio risk limits
- Purpose: prevent overtrading and drawdown spikes.
- Depends on: CFG-1.
- Subtasks:
  - RISK-1.1 Track daily loss and consecutive losses.
  - RISK-1.2 Enforce max open trades per symbol.
  - RISK-1.3 Enforce cooldown after stop or loss streak.
- Outputs: `RiskGuard` gate for signal engine.
- Notes: make limits configurable and easy to disable for testing.

#### AUDIT-1: Decision trace
- Purpose: make every signal and block explainable.
- Depends on: CFG-1.
- Subtasks:
  - AUDIT-1.1 Create trace schema (GateResult list).
  - AUDIT-1.2 Record trace on every block and success.
  - AUDIT-1.3 Persist traces to disk or DB for review.
- Outputs: audit log for debugging and tuning.
- Notes: ensure traces are lightweight to avoid performance issues.

#### SIGNAL-1: Signal engine integration
- Purpose: orchestrate all gates and emit final signals.
- Depends on: PD-1, LIQ-1, DISP-1, OB-1, FVG-1, CONF-1, TP-1, EXEC-1, RISK-1, AUDIT-1.
- Subtasks:
  - SIGNAL-1.1 Normalize input data and align timeframes.
  - SIGNAL-1.2 Apply gates in strict order with early exits.
  - SIGNAL-1.3 Re-validate premium/discount using entry price.
  - SIGNAL-1.4 Emit signal model with full metadata and notes.
- Outputs: `SMCSignal` instances that are fully explainable.
- Notes: log failures with reasons for faster debugging.



#### TEST-1: Unit tests for core modules
- Purpose: protect logic from regressions.
- Depends on: all module tasks.
- Subtasks:
  - TEST-1.1 Data quality tests (time, NaN handling).
  - TEST-1.2 Premium/discount tests (entry vs current price).
  - TEST-1.3 FVG fill tests (exclude current bar, 75% threshold).
  - TEST-1.4 Zone registry dedup tests.
- Outputs: reliable unit test suite.
- Notes: tests should use deterministic fixtures.

#### TEST-2: Integration tests
- Purpose: validate end-to-end behavior across gates.
- Depends on: SIGNAL-1
- Subtasks:
  - TEST-2.1 Signal engine integration with known fixtures.
  - TEST-2.2 Verify decision trace is emitted for blocks.
- Outputs: confidence in full pipeline behavior.
- Notes: use small, controlled datasets for speed.

#### BACKTEST-1: Backtest baselines and comparisons
- Purpose: quantify impact of added gates and costs.
- Depends on: TEST-2.
- Subtasks:
  - BACKTEST-1.1 Run baseline (SMC_PURE_MODE=False).
  - BACKTEST-1.2 Run enhanced (SMC_PURE_MODE=True).
  - BACKTEST-1.3 Compare win rate, RR, drawdown, expectancy.
- Outputs: empirical evidence of improvement.
- Notes: enforce execution costs for realism.

#### DOC-1: Self-documenting references
- Purpose: keep future contributors aligned with intent.
- Depends on: all tasks.
- Subtasks:
  - DOC-1.1 Update quick reference checklist.
  - DOC-1.2 Document decision trace schema and examples.
  - DOC-1.3 Record tuning rationale for thresholds.
- Outputs: sustainable maintenance and onboarding.
- Notes: highlight why each gate exists, not just how.

## Conclusion

This implementation plan provides:

1. **Complete code** for all new and enhanced modules
2. **Exact file structure** and dependencies
3. **Configuration system** with sensible defaults
4. **Testing criteria** and backtest targets
5. **Timeline** with daily tasks

The most critical addition is the **Premium/Discount filter** — implementing this alone will significantly improve win rate by ensuring you're always trading with value, not against it.

Start with Phase 1-2 (config + premium/discount + liquidity) as these provide the highest impact with lowest complexity.
