from enum import Enum
from typing import Dict, Optional
from datetime import datetime, timezone
from dataclasses import dataclass

from instrument_registry import get_instrument_meta, INSTRUMENTS as INSTRUMENT_REGISTRY, InstrumentMeta


class TradingMode(Enum):
    SWING = "swing"
    INTRADAY = "intraday"
    SCALPING = "scalping"


class TPMode(Enum):
    """
    Take Profit calculation methodology.
    
    SMC (General Smart Money Concepts):
        Priority: Opposing OBs/FVGs → Swing structure → Session levels → Liquidity
        Focus: Zone-to-zone trading, price reacts at institutional zones
    
    ICT (Inner Circle Trader):
        Priority: Liquidity pools → Session levels → Opposing OBs/FVGs → Swing levels
        Focus: "Price seeks liquidity first" - stop hunts and manipulation
    """
    SMC = "smc"  # General SMC - opposing zones first
    ICT = "ict"  # ICT methodology - liquidity first


class OBType(Enum):
    """Order Block classification."""
    EXTREME = "extreme"       # Last candle before displacement
    BREAKER = "breaker"       # Failed OB that flipped
    PROPULSION = "propulsion" # OB that caused BOS/CHoCH
    REGULAR = "regular"       # Standard OB in move
    MITIGATED = "mitigated"   # Already touched/broken


# Default TP calculation mode (SMC = General Smart Money Concepts)
DEFAULT_TP_MODE = TPMode.ICT


def get_timeframes(mode: TradingMode) -> Dict[str, str]:
    """
    Get timeframe configuration for a trading mode.

    Returns:
        Dict with 'htf', 'mtf', 'ltf' keys mapping to timeframe strings
    """
    timeframe_mappings = {
        TradingMode.SWING: {
            "htf": "D1",
            "mtf": "H4",
            "ltf": "H1"
        },
        TradingMode.INTRADAY: {
            "htf": "H4",
            "mtf": "H1",
            "ltf": "M15"
        },
        TradingMode.SCALPING: {
            "htf": "H1",
            "mtf": "M15",
            "ltf": "M5"
        }
    }
    return timeframe_mappings[mode]


# Data quality configuration
@dataclass
class DataQualityConfig:
    """Rules for OHLC normalization and safety checks."""
    enforce_utc: bool = True
    sort_ascending: bool = True
    drop_invalid_time: bool = True
    drop_duplicates: bool = True
    fill_na_method: str = "ffill_bfill"
    min_bars: int = 200
    max_gap_bars: int = 3


DATA_QUALITY = DataQualityConfig()


# Premium/Discount configuration
@dataclass
class PremiumDiscountConfig:
    """Premium/discount thresholds for dealing range gating."""
    enabled: bool = True
    premium_threshold: float = 0.70
    discount_threshold: float = 0.30
    equilibrium_upper: float = 0.60
    equilibrium_lower: float = 0.40
    block_equilibrium: bool = True


PREMIUM_DISCOUNT = PremiumDiscountConfig()


# Liquidity configuration
@dataclass
class LiquidityConfig:
    """Liquidity sweep detection and classification settings."""
    require_rejection: bool = True
    strong_rejection_threshold: float = 0.50
    detect_equal_levels: bool = True
    equal_level_tolerance: float = 0.001
    equal_level_lookback: int = 50
    classify_irl_erl: bool = True
    prefer_irl_sweep: bool = True

    # Equal highs/lows as TP targets (SMC Enhancement)
    # Equal levels = clustered stop losses = high-probability liquidity targets
    use_equal_levels_for_tp: bool = True
    equal_level_tp_priority: int = 1  # 1 = highest priority for TP targeting
    min_equal_level_count: int = 2    # Minimum touches to consider as equal level


LIQUIDITY = LiquidityConfig()


# Displacement configuration
@dataclass
class DisplacementConfig:
    """Displacement detection settings."""
    min_score: float = 0.60
    require_fvg_creation: bool = True
    body_ratio_weight: float = 0.25
    atr_multiple_weight: float = 0.25
    fvg_created_weight: float = 0.25
    momentum_weight: float = 0.15
    commitment_weight: float = 0.10
    min_body_ratio: float = 0.70
    min_atr_multiple: float = 1.5
    lookback_bars: int = 5


DISPLACEMENT = DisplacementConfig()


# Order block configuration
@dataclass
class OrderBlockConfig:
    """Order Block detection and scoring settings."""
    # Type scoring
    extreme_bonus: float = 0.25
    breaker_bonus: float = 0.20
    propulsion_bonus: float = 0.15
    regular_base_score: float = 0.50

    # Mitigation/freshness
    max_touches: int = 2
    touch_penalty: float = 0.15
    fresh_bonus: float = 0.20

    # Size validation
    max_atr_multiple: float = 2.0
    size_penalty: float = 0.15

    # Proximity scoring
    proximity_atr_multiple: float = 3.0
    proximity_bonus: float = 0.10
    proximity_penalty: float = 0.10

    # Detection
    lookback_bars: int = 50


ORDER_BLOCK = OrderBlockConfig()


# Confluence configuration
@dataclass
class ConfluenceConfig:
    """OB+FVG overlap and MTF stacking settings."""
    ob_fvg_overlap_threshold: float = 0.30
    ob_fvg_confluence_bonus: float = 0.25
    mtf_stack_enabled: bool = True
    mtf_stack_bonus: float = 0.30
    mtf_stack_tolerance: float = 0.005
    require_confluence_for_entry: bool = False

    # Premium/Discount Zone Weighting (SMC Enhancement)
    # LONG entries in discount = higher quality, SHORT entries in premium = higher quality
    # Trading against zone type = lower quality but not blocked (counter-trend setups)
    premium_discount_weighting_enabled: bool = True
    correct_zone_bonus: float = 1.0         # Bonus when trade aligns with zone (e.g., LONG in discount)
    wrong_zone_penalty: float = 0.5         # Penalty when trade opposes zone (e.g., LONG in premium)
    equilibrium_penalty: float = 0.25       # Penalty when entry is in equilibrium zone

    # HTF POI (Point of Interest) Alignment (SMC Enhancement)
    # LTF entry zone should align with HTF OB/FVG for highest probability
    htf_poi_alignment_enabled: bool = True
    htf_poi_alignment_bonus: float = 1.5    # Strong bonus when LTF zone aligns with HTF POI
    htf_poi_require_for_strict: bool = True  # Require HTF POI alignment for LIQUIDITY_SMC_STRICT


CONFLUENCE = ConfluenceConfig()


# IDM (Inducement) configuration - SMC Style
@dataclass
class IDMConfig:
    """
    Inducement detection and gating settings.

    SMC CONCEPT: The first pullback after BOS/CHoCH is the "trap zone" (IDM).
    Retail traders get caught here. You wait for it to be swept, then enter
    on FRESH OB/FVG formed after the sweep/displacement.

    Key principle: "Never enter before liquidity is taken"
    """
    enabled: bool = True

    # Detection settings
    min_swing_size_atr: float = 0.3     # Minimum swing size as ATR multiple
    max_swing_size_atr: float = 2.0     # Maximum (larger = external, not IDM)
    lookback_bars: int = 50

    # Classification thresholds
    major_atr_threshold: float = 0.8    # >= this = major IDM
    minor_atr_threshold: float = 0.5    # >= this = minor IDM
    # Below minor = weak IDM

    # Sweep detection
    sweep_tolerance_atr: float = 0.1    # How far past IDM counts as sweep
    require_reversal_candle: bool = True  # Require rejection after sweep

    # Displacement detection (SMC)
    min_displacement_atr: float = 1.0   # Minimum move after sweep to count as displacement

    # Gating (signal filtering) - SMC CRITICAL
    # NOTE: Set require_idm_sweep=True for strict SMC compliance.
    # Default is False for backward compatibility with existing setups.
    require_idm_sweep: bool = False     # SMC: block entries without IDM sweep
    prefer_idm_sweep: bool = True       # If True, score IDM sweep as confluence
    idm_sweep_score_bonus: float = 0.5  # Confluence score bonus for swept IDM (increased from 0.15)

    # SMC Entry Zone Validation
    require_entry_after_sweep: bool = True   # Entry zones must form AFTER IDM sweep
    require_entry_after_displacement: bool = False  # Stricter: require displacement too

    # Which IDM types to consider
    accept_major: bool = True
    accept_minor: bool = True
    accept_weak: bool = False           # Weak IDMs are usually noise


IDM = IDMConfig()


# Feature cache configuration
@dataclass
class FeatureCacheConfig:
    enabled: bool = True
    ttl_bars: int = 5
    max_entries: int = 500


FEATURE_CACHE = FeatureCacheConfig()

# =============================================================================
# Pure SMC Gate Configuration
# =============================================================================

# Master switch: when True, enforce all mandatory SMC gates.
SMC_PURE_MODE = True


@dataclass
class MandatoryGates:
    """Gates that must pass when SMC_PURE_MODE is enabled."""
    require_htf_bias: bool = True
    require_premium_discount: bool = True
    require_liquidity_sweep: bool = True
    require_displacement: bool = True
    require_structure_break: bool = True
    require_minimum_rr: bool = True


MANDATORY_GATES = MandatoryGates()


# Instrument registry (symbol metadata)
InstrumentConfig = InstrumentMeta
INSTRUMENTS = INSTRUMENT_REGISTRY


# Zone registry configuration
@dataclass
class ZoneRegistryConfig:
    """Zone lifecycle and dedup settings."""
    zone_ttl_bars: int = 300
    max_signals_per_zone: int = 1
    cooldown_bars: int = 20


ZONE_REGISTRY = ZoneRegistryConfig()

# =============================================================================
# Session Configuration (enhanced session filter)
# =============================================================================


@dataclass
class SessionWindow:
    """Trading session definition (UTC)."""
    name: str
    start_hour: int
    start_minute: int
    end_hour: int
    end_minute: int
    priority: str
    behavior: str


@dataclass
class SessionConfig:
    """Session-based filtering and sizing rules."""
    enabled: bool = True
    high_probability_only: bool = False
    reduce_size_low_vol: bool = True
    low_vol_size_multiplier: float = 0.5
    sessions: dict = None


SESSIONS = {
    "london_open": SessionWindow(
        name="London Open",
        start_hour=7,
        start_minute=0,
        end_hour=9,
        end_minute=0,
        priority="high",
        behavior="Liquidity sweeps, reversals, trend initiation",
    ),
    "ny_open": SessionWindow(
        name="NY Open",
        start_hour=12,
        start_minute=0,
        end_hour=15,
        end_minute=0,
        priority="high",
        behavior="Continuation or reversal of London, high volume",
    ),
    "london_close": SessionWindow(
        name="London Close",
        start_hour=15,
        start_minute=0,
        end_hour=17,
        end_minute=0,
        priority="medium",
        behavior="Profit taking, reversals common",
    ),
    "asia": SessionWindow(
        name="Asia",
        start_hour=0,
        start_minute=0,
        end_hour=7,
        end_minute=0,
        priority="low",
        behavior="Range building, liquidity pools form",
    ),
}

SESSION = SessionConfig(sessions=SESSIONS)


# Execution model configuration
@dataclass
class ExecutionConfig:
    """Execution cost model settings."""
    spread_model: str = "fixed"   # "fixed" or "dynamic"
    fixed_spread_pips: float = 1.0
    slippage_model: str = "atr"   # "atr" or "fixed"
    slippage_atr_mult: float = 0.10
    commission_per_lot: float = 0.0


EXECUTION = ExecutionConfig()


# Portfolio risk limits
@dataclass
class RiskLimitsConfig:
    """Portfolio-level circuit breakers."""
    max_daily_loss_r: float = 3.0
    max_consecutive_losses: int = 3
    max_open_trades_per_symbol: int = 1
    cooldown_minutes: int = 60


RISK_LIMITS = RiskLimitsConfig()


# Swing length configuration per timeframe
# Higher timeframes need longer swing lengths to identify significant structure
# Lower timeframes need shorter lengths to catch intraday swings
#
# REVISED: Further reduced for intraday trading to detect more frequent swings.
# The smartmoneyconcepts library requires swing_length bars on EACH SIDE of a
# pivot to confirm it as a swing point. With high values, very few swings are
# detected, resulting in few BOS/CHoCH events and almost no signals.
TIMEFRAME_SWING_LENGTHS = {
    "D1": 8,     # ~1.5 weeks of trading days (was 10)
    "H4": 6,     # ~1 day of H4 candles (was 8)
    "H1": 4,     # ~4 hours - more responsive (was 6)
    "M15": 3,    # ~45 minutes (was 5)
    "M5": 2,     # ~10 minutes - very responsive (was 4)
    "M1": 2,     # ~2 minutes - ultra responsive
}


def get_swing_length(timeframe: str) -> int:
    """
    Get the appropriate swing length for a timeframe.

    Swing length determines how many bars before/after a candle
    must be lower/higher for it to qualify as a swing point.

    Args:
        timeframe: Timeframe string (e.g., "D1", "H4", "M15")

    Returns:
        Swing length value appropriate for the timeframe
    """
    return TIMEFRAME_SWING_LENGTHS.get(timeframe, 10)


# Recency window configuration per timeframe (in bars)
# Determines how far back to look for valid SMC structures
# WIDENED FURTHER: With reduced swing lengths, we need to look further back
# to find valid BOS/CHoCH events since they occur less frequently than bars.
TIMEFRAME_RECENCY_WINDOWS = {
    "D1": 80,    # ~4 months of trading - major structures persist longer
    "H4": 72,    # ~12 days of H4 candles (was 48)
    "H1": 72,    # ~3 days of hourly candles (was 48)
    "M15": 64,   # ~16 hours (was 40)
    "M5": 48,    # ~4 hours (was 32)
    "M1": 32,    # ~32 minutes
}


def get_recency_window(timeframe: str) -> int:
    """
    Get the recency window for a timeframe.

    The recency window determines how many bars back to consider
    when checking for valid SMC structures (liquidity sweeps, BOS, etc.)

    Args:
        timeframe: Timeframe string

    Returns:
        Recency window in bars
    """
    return TIMEFRAME_RECENCY_WINDOWS.get(timeframe, 20)


# Market session definitions (UTC times)
# These define the active trading hours for major sessions
MARKET_SESSIONS = {
    "asian": {"start": 0, "end": 8},      # 00:00 - 08:00 UTC (Tokyo/Sydney)
    "london": {"start": 7, "end": 16},    # 07:00 - 16:00 UTC
    "new_york": {"start": 12, "end": 21}, # 12:00 - 21:00 UTC
    "overlap": {"start": 12, "end": 16},  # London/NY overlap - highest liquidity
}

# ICT Kill Zones - Specific windows within sessions where institutional
# activity is highest and major moves tend to originate.
# Times are in UTC (adjust for your timezone)
ICT_KILL_ZONES = {
    "london_open": {"start": 7, "end": 10},      # London Open Kill Zone (7-10 UTC)
    "new_york_open": {"start": 12, "end": 15},   # NY Open Kill Zone (12-15 UTC / 8-11 AM EST)
    "london_close": {"start": 14, "end": 17},    # London Close Kill Zone (14-17 UTC)
    "asian_open": {"start": 0, "end": 3},        # Asian Open Kill Zone (0-3 UTC)
}

# Sessions considered high-probability for SMC trading
# These sessions have highest institutional activity
HIGH_PROBABILITY_SESSIONS = ["london", "new_york", "overlap", "asian"]

# ═══════════════════════════════════════════════════════════════════════════════
# OTE (OPTIMAL TRADE ENTRY) SETTINGS
# ═══════════════════════════════════════════════════════════════════════════════
# ICT OTE is the 62-79% Fibonacci retracement of the impulse leg.
# Entry within this zone provides optimal risk:reward ratio.
OTE_FIB_START = 0.62  # Start of OTE zone (62% retracement)
OTE_FIB_END = 0.79    # End of OTE zone (79% retracement)
OTE_FIB_SWEET_SPOT = 0.705  # Sweet spot (70.5% - middle of OTE)

# Kill zones are the optimal windows within sessions
# Higher probability setups form during these specific times
HIGH_PROBABILITY_KILL_ZONES = ["london_open", "new_york_open", "london_close", "asian_open"]


def get_current_session() -> Optional[str]:
    """
    Determine the current market session based on UTC time.

    Returns:
        Session name ('asian', 'london', 'new_york', 'overlap') or None if outside sessions
    """
    now_utc = datetime.now(timezone.utc)
    current_hour = now_utc.hour

    # Check for overlap first (most specific)
    overlap = MARKET_SESSIONS["overlap"]
    if overlap["start"] <= current_hour < overlap["end"]:
        return "overlap"

    # Check other sessions
    for session_name in ["london", "new_york", "asian"]:
        session = MARKET_SESSIONS[session_name]
        if session["start"] <= current_hour < session["end"]:
            return session_name

    return None


def get_current_kill_zone() -> Optional[str]:
    """
    Determine if current time is within an ICT Kill Zone.

    Kill Zones are specific time windows where institutional activity
    is highest and major moves tend to originate.

    Returns:
        Kill zone name or None if outside kill zones
    """
    now_utc = datetime.now(timezone.utc)
    current_hour = now_utc.hour

    for zone_name, zone in ICT_KILL_ZONES.items():
        if zone["start"] <= current_hour < zone["end"]:
            return zone_name

    return None


def is_high_probability_session() -> bool:
    """
    Check if current time is during a high-probability trading session.

    Returns:
        True if current session is considered high-probability for SMC
    """
    current = get_current_session()
    return current in HIGH_PROBABILITY_SESSIONS if current else False


def is_kill_zone_active() -> bool:
    """
    Check if current time is within an ICT Kill Zone.

    Kill Zones have higher probability setups due to concentrated
    institutional activity.

    Returns:
        True if currently in a kill zone
    """
    current_kz = get_current_kill_zone()
    return current_kz in HIGH_PROBABILITY_KILL_ZONES if current_kz else False


# Pip values per pip for one standard lot.
# Values are approximate and may vary by broker.
SYMBOL_PIP_VALUES = {
    "XAUUSD": 1.0,     # Gold: $1 per 0.01 per lot (100 oz)
    "XAGUSD": 5.0,     # Silver: $5 per 0.01 per lot (5000 oz)
    "US30": 1.0,       # Dow Jones: $1 per point per lot
    "US100": 1.0,      # Nasdaq: $1 per point per lot
    "US500": 1.0,      # S&P 500: $1 per point per lot
    "US30_SPOT": 1.0,  # CFI Dow Jones
    "US100_Spot": 1.0, # CFI Nasdaq
    "US500_SPOT": 1.0, # CFI S&P 500
    "GER30_SPOT": 1.0, # CFI DAX
    "USOIL_SPOT": 10.0, # WTI crude: $10 per 0.01 per lot (1000 barrels)
}

# Case-insensitive lookup map for pip values
_SYMBOL_PIP_VALUES_NORMALIZED = {key.upper(): value for key, value in SYMBOL_PIP_VALUES.items()}

# Pip size (price movement that equals one pip) for each symbol.
SYMBOL_PIP_SIZES = {
    "XAUUSD": 0.01,
    "XAGUSD": 0.01,
    "US30": 1.0,
    "US100": 1.0,
    "US500": 1.0,
    "US30_SPOT": 1.0,
    "US100_Spot": 1.0,
    "US500_SPOT": 1.0,
    "GER30_SPOT": 1.0,
    "USOIL_SPOT": 0.01,
}

# Case-insensitive lookup map for pip sizes
_SYMBOL_PIP_SIZES_NORMALIZED = {key.upper(): value for key, value in SYMBOL_PIP_SIZES.items()}

def get_pip_value(symbol: str) -> Optional[float]:
    """
    Get the pip value for a given symbol.

    Args:
        symbol: Trading symbol (e.g., 'XAUUSD', 'US30')

    Returns:
        Pip value per standard lot, or None if symbol not configured.
        Returns None rather than a default to prevent incorrect position sizing
        for unknown instruments.
    """
    if not symbol:
        return None
    value = SYMBOL_PIP_VALUES.get(symbol)
    if value is None:
        value = _SYMBOL_PIP_VALUES_NORMALIZED.get(symbol.upper())
    return value


def get_pip_size(symbol: str) -> Optional[float]:
    """
    Get the pip size for a given symbol.

    Args:
        symbol: Trading symbol (e.g., 'XAUUSD', 'US30')

    Returns:
        Pip size (price movement per pip), or None if symbol not configured.
        Returns None rather than a default to prevent incorrect calculations
        for unknown instruments.
    """
    if not symbol:
        return None
    meta = get_instrument_meta(symbol)
    if meta is not None:
        return meta.pip_size
    value = SYMBOL_PIP_SIZES.get(symbol)
    if value is None:
        value = _SYMBOL_PIP_SIZES_NORMALIZED.get(symbol.upper())
    return value


# Duplicate signal cache tolerance (in price units, not percentage)
# For indices with large prices, percentage-based tolerance is too wide
# These values represent the minimum price difference to consider signals distinct
SYMBOL_CACHE_TOLERANCE = {
    # Forex pairs (pip-based tolerance)
    "EURUSD": 0.0010,   # 10 pips
    "GBPUSD": 0.0010,   # 10 pips
    "USDJPY": 0.10,     # 10 pips (2-decimal pair)
    # Metals
    "XAUUSD": 5.0,      # $5 difference in Gold is significant
    "XAGUSD": 0.5,      # $0.50 for Silver
    # Indices
    "US30": 50.0,       # 50 points for Dow (not 35 points from 0.1%)
    "US100": 25.0,      # 25 points for Nasdaq
    "US500": 10.0,      # 10 points for S&P
    "US30_SPOT": 50.0,  # CFI Dow Jones
    "US100_Spot": 25.0, # CFI Nasdaq
    "US500_SPOT": 10.0, # CFI S&P 500
    "GER30_SPOT": 50.0, # CFI DAX
    "USOIL_SPOT": 0.1,  # $0.10 for WTI crude
}


def validate_config() -> list:
    """Validate config ranges and return a list of issues."""
    issues = []

    if DATA_QUALITY.min_bars <= 0:
        issues.append("DATA_QUALITY.min_bars must be > 0")
    if DATA_QUALITY.max_gap_bars < 1:
        issues.append("DATA_QUALITY.max_gap_bars must be >= 1")
    if DATA_QUALITY.fill_na_method not in {"ffill_bfill"}:
        issues.append("DATA_QUALITY.fill_na_method must be 'ffill_bfill'")

    if PREMIUM_DISCOUNT.premium_threshold < 0 or PREMIUM_DISCOUNT.premium_threshold > 1:
        issues.append("PREMIUM_DISCOUNT.premium_threshold must be in [0, 1]")
    if PREMIUM_DISCOUNT.discount_threshold < 0 or PREMIUM_DISCOUNT.discount_threshold > 1:
        issues.append("PREMIUM_DISCOUNT.discount_threshold must be in [0, 1]")
    if PREMIUM_DISCOUNT.equilibrium_lower < 0 or PREMIUM_DISCOUNT.equilibrium_lower > 1:
        issues.append("PREMIUM_DISCOUNT.equilibrium_lower must be in [0, 1]")
    if PREMIUM_DISCOUNT.equilibrium_upper < 0 or PREMIUM_DISCOUNT.equilibrium_upper > 1:
        issues.append("PREMIUM_DISCOUNT.equilibrium_upper must be in [0, 1]")
    if PREMIUM_DISCOUNT.discount_threshold > PREMIUM_DISCOUNT.premium_threshold:
        issues.append("PREMIUM_DISCOUNT.discount_threshold must be <= premium_threshold")
    if PREMIUM_DISCOUNT.equilibrium_lower > PREMIUM_DISCOUNT.equilibrium_upper:
        issues.append("PREMIUM_DISCOUNT.equilibrium_lower must be <= equilibrium_upper")

    if LIQUIDITY.strong_rejection_threshold < 0 or LIQUIDITY.strong_rejection_threshold > 1:
        issues.append("LIQUIDITY.strong_rejection_threshold must be in [0, 1]")
    if LIQUIDITY.equal_level_tolerance < 0:
        issues.append("LIQUIDITY.equal_level_tolerance must be >= 0")
    if LIQUIDITY.equal_level_lookback < 1:
        issues.append("LIQUIDITY.equal_level_lookback must be >= 1")

    if DISPLACEMENT.min_score < 0 or DISPLACEMENT.min_score > 1:
        issues.append("DISPLACEMENT.min_score must be in [0, 1]")
    if DISPLACEMENT.min_body_ratio < 0 or DISPLACEMENT.min_body_ratio > 1:
        issues.append("DISPLACEMENT.min_body_ratio must be in [0, 1]")
    if DISPLACEMENT.min_atr_multiple <= 0:
        issues.append("DISPLACEMENT.min_atr_multiple must be > 0")
    if DISPLACEMENT.lookback_bars < 1:
        issues.append("DISPLACEMENT.lookback_bars must be >= 1")

    if INVERSE_FVG_PARTIAL_FILL_THRESHOLD < 0 or INVERSE_FVG_PARTIAL_FILL_THRESHOLD > 1:
        issues.append("INVERSE_FVG_PARTIAL_FILL_THRESHOLD must be in [0, 1]")
    if INVERSE_FVG_MAX_FILL_THRESHOLD < 0 or INVERSE_FVG_MAX_FILL_THRESHOLD > 1:
        issues.append("INVERSE_FVG_MAX_FILL_THRESHOLD must be in [0, 1]")
    if INVERSE_FVG_PARTIAL_FILL_THRESHOLD > INVERSE_FVG_MAX_FILL_THRESHOLD:
        issues.append("INVERSE_FVG_PARTIAL_FILL_THRESHOLD must be <= INVERSE_FVG_MAX_FILL_THRESHOLD")

    weights = [
        DISPLACEMENT.body_ratio_weight,
        DISPLACEMENT.atr_multiple_weight,
        DISPLACEMENT.fvg_created_weight,
        DISPLACEMENT.momentum_weight,
        DISPLACEMENT.commitment_weight,
    ]
    if any(weight < 0 for weight in weights):
        issues.append("DISPLACEMENT weights must be >= 0")
    if sum(weights) <= 0:
        issues.append("DISPLACEMENT weights must sum to > 0")

    if ORDER_BLOCK.regular_base_score < 0 or ORDER_BLOCK.regular_base_score > 1:
        issues.append("ORDER_BLOCK.regular_base_score must be in [0, 1]")
    if ORDER_BLOCK.max_touches < 0:
        issues.append("ORDER_BLOCK.max_touches must be >= 0")
    if ORDER_BLOCK.touch_penalty < 0:
        issues.append("ORDER_BLOCK.touch_penalty must be >= 0")
    if ORDER_BLOCK.fresh_bonus < 0:
        issues.append("ORDER_BLOCK.fresh_bonus must be >= 0")
    if ORDER_BLOCK.extreme_bonus < 0:
        issues.append("ORDER_BLOCK.extreme_bonus must be >= 0")
    if ORDER_BLOCK.breaker_bonus < 0:
        issues.append("ORDER_BLOCK.breaker_bonus must be >= 0")
    if ORDER_BLOCK.propulsion_bonus < 0:
        issues.append("ORDER_BLOCK.propulsion_bonus must be >= 0")
    if ORDER_BLOCK.max_atr_multiple <= 0:
        issues.append("ORDER_BLOCK.max_atr_multiple must be > 0")
    if ORDER_BLOCK.size_penalty < 0:
        issues.append("ORDER_BLOCK.size_penalty must be >= 0")
    if ORDER_BLOCK.proximity_atr_multiple <= 0:
        issues.append("ORDER_BLOCK.proximity_atr_multiple must be > 0")
    if ORDER_BLOCK.proximity_bonus < 0:
        issues.append("ORDER_BLOCK.proximity_bonus must be >= 0")
    if ORDER_BLOCK.proximity_penalty < 0:
        issues.append("ORDER_BLOCK.proximity_penalty must be >= 0")
    if ORDER_BLOCK.lookback_bars < 1:
        issues.append("ORDER_BLOCK.lookback_bars must be >= 1")

    if CONFLUENCE.ob_fvg_overlap_threshold < 0 or CONFLUENCE.ob_fvg_overlap_threshold > 1:
        issues.append("CONFLUENCE.ob_fvg_overlap_threshold must be in [0, 1]")
    if CONFLUENCE.ob_fvg_confluence_bonus < 0:
        issues.append("CONFLUENCE.ob_fvg_confluence_bonus must be >= 0")
    if CONFLUENCE.mtf_stack_bonus < 0:
        issues.append("CONFLUENCE.mtf_stack_bonus must be >= 0")
    if CONFLUENCE.mtf_stack_tolerance < 0 or CONFLUENCE.mtf_stack_tolerance > 1:
        issues.append("CONFLUENCE.mtf_stack_tolerance must be in [0, 1]")

    if FEATURE_CACHE.ttl_bars < 0:
        issues.append("FEATURE_CACHE.ttl_bars must be >= 0")
    if FEATURE_CACHE.max_entries < 0:
        issues.append("FEATURE_CACHE.max_entries must be >= 0")

    if ZONE_REGISTRY.zone_ttl_bars <= 0:
        issues.append("ZONE_REGISTRY.zone_ttl_bars must be > 0")
    if ZONE_REGISTRY.max_signals_per_zone < 1:
        issues.append("ZONE_REGISTRY.max_signals_per_zone must be >= 1")
    if ZONE_REGISTRY.cooldown_bars < 0:
        issues.append("ZONE_REGISTRY.cooldown_bars must be >= 0")

    if EXECUTION.spread_model not in {"fixed", "dynamic"}:
        issues.append("EXECUTION.spread_model must be 'fixed' or 'dynamic'")
    if EXECUTION.slippage_model not in {"atr", "fixed"}:
        issues.append("EXECUTION.slippage_model must be 'atr' or 'fixed'")
    if EXECUTION.fixed_spread_pips < 0:
        issues.append("EXECUTION.fixed_spread_pips must be >= 0")
    if EXECUTION.slippage_atr_mult < 0:
        issues.append("EXECUTION.slippage_atr_mult must be >= 0")
    if EXECUTION.commission_per_lot < 0:
        issues.append("EXECUTION.commission_per_lot must be >= 0")

    if RISK_LIMITS.max_daily_loss_r < 0:
        issues.append("RISK_LIMITS.max_daily_loss_r must be >= 0")
    if RISK_LIMITS.max_consecutive_losses < 0:
        issues.append("RISK_LIMITS.max_consecutive_losses must be >= 0")
    if RISK_LIMITS.max_open_trades_per_symbol < 0:
        issues.append("RISK_LIMITS.max_open_trades_per_symbol must be >= 0")
    if RISK_LIMITS.cooldown_minutes < 0:
        issues.append("RISK_LIMITS.cooldown_minutes must be >= 0")

    if SESSION.low_vol_size_multiplier < 0:
        issues.append("SESSION.low_vol_size_multiplier must be >= 0")

    return issues


# ============================================================================
# SMC Configuration Constants
# ============================================================================
# These thresholds control the strictness of SMC signal generation.
# Adjust these to tune between fewer/higher-quality signals vs more/looser signals.

# Zone proximity buffer: How close price must be to OB/FVG to count as "at entry"
# Expressed as a fraction of zone range (e.g., 0.5 = allow 50% buffer around zone)
SMC_ZONE_BUFFER_FACTOR = 0.5

# Minimum proximity buffer as percentage of price (for very small zones)
SMC_MIN_BUFFER_PERCENT = 0.005  # 0.5% of price

# FVG fill thresholds for mitigation logic
# Below this = partial fill, FVG still valid for second-chance entry
# Raised to 75% to allow more second-chance entries in trending markets
SMC_FVG_PARTIAL_FILL_THRESHOLD = 0.75  # 75% (was 50%)

# Above this = mostly filled, low probability of strong reaction
SMC_FVG_MAX_FILL_THRESHOLD = 0.90  # 90% (was 75%)

# Liquidity detection range (how far from swing level to consider as liquidity pool)
# Wider range = more liquidity pools detected = more sweep opportunities
SMC_LIQUIDITY_RANGE_PERCENT = 0.02  # 2% of price (was 1%)

# Inverse FVG strategy (strategy comparison only)
INVERSE_FVG_ENABLED = True
INVERSE_FVG_MAX_PER_LEG = 1
INVERSE_FVG_REQUIRE_CLOSE_BREAK = True
INVERSE_FVG_ALLOW_MULTI_IF_HTF_OVERLAP = True
# Inverse FVG fill handling (more permissive than standard FVG filters)
INVERSE_FVG_PARTIAL_FILL_THRESHOLD = 0.85
INVERSE_FVG_MAX_FILL_THRESHOLD = 0.95

# Minimum Risk:Reward ratio for signal generation
# Lower values = more signals but lower quality; higher = fewer but higher quality
# 1.5 is reasonable for intraday; 2.0 for swing trading
SMC_MIN_RR_RATIO = 1.5  # (was 2.0)

# Force a fixed RR target for TP1 when enabled
FORCE_FIXED_RR = True
FIXED_RR_RATIO = 3.0

# ============================================================================
# Partial Take Profit Configuration (3-Tier System)
# ============================================================================
# 3-tier partial TP system scales out of positions at multiple targets:
# - TP1 (conservative): Internal liquidity / nearest structural target (33%)
# - TP2 (moderate): Structure point / swing level (33%)
# - TP3 (runner): External liquidity / deep target (34%)
# - After TP1 hit: Move SL to breakeven on remaining position
# - After TP2 hit: Trail SL using structure

ENABLE_PARTIAL_TP = True  # Feature flag for partial TP system

# Position fractions for each TP level (must sum to 1.0)
PARTIAL_TP1_FRACTION = 0.33   # 33% closed at TP1 (conservative, high probability)
PARTIAL_TP2_FRACTION = 0.33   # 33% closed at TP2 (moderate target)
PARTIAL_TP3_FRACTION = 0.34   # 34% runner to TP3 (external liquidity)

# Minimum R:R requirements for each TP level
TP1_MIN_RR = 1.5   # Minimum R:R to TP1 (internal liquidity target)
TP2_MIN_RR = 2.5   # Minimum R:R to TP2 (structure point target)
TP3_MIN_RR = 4.0   # Minimum R:R to TP3 (external liquidity target)

# TP candidate source classification
# Structure-based: Nearest zones/swings where price is likely to react (TP1 priority)
STRUCTURE_TP_SOURCES = {"swing_high", "swing_low", "opposing_ob", "opposing_fvg"}
# Liquidity-based: Deeper targets where stops cluster (TP2 priority)
# Includes equal highs/lows which represent clustered stop losses (SMC Enhancement)
LIQUIDITY_TP_SOURCES = {
    "liquidity",
    "liquidity_internal",
    "liquidity_external",
    "equal_high",           # SMC: Equal highs = buy-side liquidity cluster
    "equal_low",            # SMC: Equal lows = sell-side liquidity cluster
    "equal_high_external",  # SMC: External equal highs (range extreme)
    "equal_low_external",   # SMC: External equal lows (range extreme)
    "pdh",
    "pdl",
    "pwh",
    "pwl",
}

# Minimum swing distance for TP candidates (ATR multiplier)
# Lower = allows nearer swing clusters as TP1 targets (important for partial TP)
# Was 2.0, reduced to allow nearby structural levels
TP_MIN_SWING_ATR_MULTIPLIER = 0.5

# BOS/CHoCH detection mode: True = close must break level, False = wick can break
# Close-break is stricter (fewer signals), wick-break is looser (more signals)
# RECOMMENDATION: False for more signal opportunities in trending markets
SMC_CLOSE_BREAK_ONLY = False  # Allow wick breaks (was True)

# CHoCH validation: Require CHOCH to oppose prior BOS direction (stricter reversal logic)
# When True, CHOCH must be against the established trend, not just any structure break
# RECOMMENDATION: False - too strict in trend transitions, blocks valid reversals
SMC_CHOCH_REQUIRE_OPPOSING_BOS = False  # Accept any matching CHoCH (was True)


# =============================================================================
# ML Signal Scoring Configuration
# =============================================================================

class MLFilterMode(Enum):
    """ML scoring filter mode."""
    DISABLED = "disabled"  # No ML filtering
    WARN = "warn"          # Add warning to low-score signals
    BLOCK = "block"        # Block signals below threshold


@dataclass
class MLScoringConfig:
    """Configuration for ML-based signal scoring."""
    enabled: bool = True
    min_score: float = 0.50             # Minimum ML score to pass (0.0-1.0)
    filter_mode: MLFilterMode = MLFilterMode.WARN
    min_training_samples: int = 100     # Minimum closed signals for training
    retrain_interval_days: int = 7      # Auto-retrain every N days
    use_gradient_boosting: bool = False # Use GB instead of logistic regression


ML_SCORING = MLScoringConfig()


class ReportFrequency(Enum):
    """Performance report frequency."""
    DISABLED = "disabled"
    DAILY = "daily"
    WEEKLY = "weekly"


@dataclass
class PerformanceReportConfig:
    """Configuration for automated performance reports."""
    enabled: bool = True
    frequency: ReportFrequency = ReportFrequency.WEEKLY
    day_of_week: int = 6  # 0=Monday, 6=Sunday
    hour: int = 18        # 18:00 UTC
    include_recommendations: bool = True
    top_n_features: int = 5


PERFORMANCE_REPORT = PerformanceReportConfig()


def get_cache_tolerance(symbol: str, entry_price: float) -> float:
    """
    Get the cache tolerance for duplicate detection.
    
    Uses instrument-specific fixed tolerance values to avoid the problem
    where percentage-based tolerance is too wide for high-priced instruments
    like indices (e.g., 0.1% of US30 at 35000 = 35 points).
    
    Args:
        symbol: Trading symbol
        entry_price: Entry price (used for fallback calculation)
    
    Returns:
        Tolerance value in price units
    """
    # Use symbol-specific tolerance if configured
    if symbol in SYMBOL_CACHE_TOLERANCE:
        return SYMBOL_CACHE_TOLERANCE[symbol]
    
    # Fallback: 0.05% of entry price (more conservative than previous 0.1%)
    return abs(entry_price * 0.0005) if entry_price != 0 else 0.001
