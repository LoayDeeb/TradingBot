import MetaTrader5 as mt5
import pandas as pd
import threading
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional, Tuple

from data_quality import normalize_ohlc
from config import DATA_QUALITY

logger = logging.getLogger(__name__)

# Maximum allowed age for OHLC data per timeframe (in minutes)
# Data older than this is considered stale (e.g., during weekends, holidays, network issues)
TIMEFRAME_MAX_AGE_MINUTES = {
    "M1": 3,      # 3 bars worth
    "M5": 15,      # 3 bars worth
    "M15": 45,     # 3 bars worth
    "H1": 180,     # 3 hours
    "H4": 720,     # 12 hours (3 bars)
    "D1": 2880,    # 48 hours (weekend buffer)
}

# Minimum consecutive bars with zero volume to flag illiquidity
MIN_ZERO_VOLUME_STREAK = 5

# Maximum allowed time gap between bars (multiples of timeframe)
MAX_GAP_MULTIPLIER = 3

SUPPORTED_SYMBOLS = [
    "EURUSD", "GBPUSD", "USDJPY",  # Forex
    "XAUUSD", "XAGUSD",             # Metals
    "US30", "US100", "US500",       # Indices
    "US30_SPOT", "US100_Spot", "US500_SPOT", "GER30_SPOT"  # CFI Indices (exact broker names)
]

TIMEFRAME_MAP = {
    "M1": mt5.TIMEFRAME_M1,
    "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "H1": mt5.TIMEFRAME_H1,
    "H4": mt5.TIMEFRAME_H4,
    "D1": mt5.TIMEFRAME_D1,
}

# MT5 connection pool - reuse connection across fetches
_mt5_lock = threading.Lock()
_mt5_initialized = False


def _ensure_mt5_connection_unlocked() -> bool:
    """
    Ensure MT5 is initialized, reusing existing connection if available.
    MUST be called with _mt5_lock held.
    
    Returns:
        True if MT5 is connected and ready, False otherwise
    """
    global _mt5_initialized

    # Fast path: check if we already know we're initialized
    if _mt5_initialized:
        # Verify connection is still alive with a lightweight call
        try:
            info = mt5.terminal_info()
            if info is not None:
                return True
            # Connection lost, need to reinitialize
            logger.debug("MT5 terminal_info returned None, reinitializing")
            _mt5_initialized = False
        except Exception as e:
            logger.debug(f"MT5 terminal_info check failed, reinitializing: {e}")
            _mt5_initialized = False

    # Try to detect already-initialized terminals (from other code paths)
    try:
        if mt5.terminal_info() is not None:
            _mt5_initialized = True
            return True
    except Exception as e:
        # terminal_info can fail before initialization; fall through to init
        logger.debug(f"MT5 terminal_info check failed (expected before init): {e}")

    # Initialize MT5
    if mt5.initialize():
        _mt5_initialized = True
        logger.debug("MT5 initialized successfully")
        return True
    
    last_error = mt5.last_error()
    logger.debug(f"MT5 initialization failed: {last_error}")
    return False


def _ensure_mt5_connection() -> bool:
    """
    Ensure MT5 is initialized, reusing existing connection if available.
    Thread-safe wrapper.
    """
    with _mt5_lock:
        return _ensure_mt5_connection_unlocked()


def ensure_mt5_initialized() -> bool:
    """
    Public wrapper to ensure MT5 is initialized for external callers.
    This keeps MT5 lifecycle centralized in this module.
    """
    return _ensure_mt5_connection()


def get_mt5_version() -> Optional[tuple]:
    """Get MT5 version info under the shared MT5 lock."""
    with _mt5_lock:
        if not _ensure_mt5_connection_unlocked():
            return None
        try:
            return mt5.version()
        except Exception as e:
            logger.debug(f"MT5 version lookup failed: {e}")
            return None


def get_mt5_account_info():
    """Get MT5 account info under the shared MT5 lock."""
    with _mt5_lock:
        if not _ensure_mt5_connection_unlocked():
            return None
        try:
            return mt5.account_info()
        except Exception as e:
            logger.debug(f"MT5 account_info lookup failed: {e}")
            return None


def get_symbol_info(symbol: str) -> Optional[dict]:
    """
    Get symbol information from MT5 broker, including pip size and contract specs.
    
    This allows dynamic pip configuration based on the actual broker settings,
    avoiding hardcoded values that may differ between brokers.
    
    Args:
        symbol: Trading symbol (e.g., "XAUUSD", "US30")
    
    Returns:
        Dict with symbol info including:
        - point: Smallest price change (tick size)
        - digits: Number of decimal places
        - trade_contract_size: Contract size for 1 lot
        - trade_tick_value: Value of one tick per lot
        Or None if symbol not found or MT5 not connected
    """
    with _mt5_lock:
        if not _ensure_mt5_connection_unlocked():
            return None
        try:
            info = mt5.symbol_info(symbol)
            if info is None:
                return None
            return {
                'point': info.point,
                'digits': info.digits,
                'trade_contract_size': info.trade_contract_size,
                'trade_tick_value': info.trade_tick_value,
                'trade_tick_size': info.trade_tick_size,
                'volume_min': info.volume_min,
                'volume_max': info.volume_max,
                'volume_step': info.volume_step,
            }
        except Exception as e:
            logger.debug(f"MT5 symbol_info lookup failed for {symbol}: {e}")
            return None


def get_dynamic_pip_config(symbol: str) -> Tuple[Optional[float], Optional[float]]:
    """
    Get pip value and pip size dynamically from MT5 broker.
    
    This is preferred over hardcoded config values as it reflects
    the actual broker settings for position sizing accuracy.
    
    Args:
        symbol: Trading symbol
    
    Returns:
        Tuple of (pip_value, pip_size). Returns (None, None) if unavailable.
    """
    info = get_symbol_info(symbol)
    if info is None:
        return None, None
    
    # pip_size is the price movement per pip
    # For most instruments, 1 pip = point (smallest price change)
    # For 5-digit forex pairs, 1 pip = 10 points
    pip_size = info['point']
    digits = info['digits']
    
    # For 5-digit forex (e.g., EURUSD with 5 decimals), pip = 10 points
    # For 3-digit JPY pairs, pip = 10 points
    # For indices and metals, pip typically = point
    if digits == 5 or digits == 3:
        pip_size = info['point'] * 10
    
    # pip_value is the monetary value of one pip movement per standard lot
    # trade_tick_value is the value of one tick (point) per lot
    # So pip_value = tick_value * (pip_size / tick_size)
    tick_size = info.get('trade_tick_size', info['point'])
    tick_value = info['trade_tick_value']
    
    if tick_size > 0:
        pip_value = tick_value * (pip_size / tick_size)
    else:
        pip_value = tick_value
    
    return pip_value, pip_size


def shutdown_mt5_pool() -> None:
    """Shutdown the MT5 connection pool. Call on application exit."""
    global _mt5_initialized
    with _mt5_lock:
        should_shutdown = _mt5_initialized
        if not should_shutdown:
            try:
                should_shutdown = mt5.terminal_info() is not None
            except Exception as e:
                logger.debug(f"MT5 terminal_info check failed during shutdown: {e}")
                should_shutdown = False

        if should_shutdown:
            mt5.shutdown()
            _mt5_initialized = False


def fetch_ohlc(symbol: str, timeframe: str, bars: int = 500) -> Optional[pd.DataFrame]:
    """
    Fetch OHLC data from MT5 for the specified symbol and timeframe.
    
    All MT5 API calls are serialized under _mt5_lock for thread safety.
    
    Args:
        symbol: Trading symbol (e.g., "XAUUSD", "US30")
        timeframe: Timeframe string (e.g., "M5", "H1", "D1")
        bars: Number of bars to fetch (default: 500)
    
    Returns:
        DataFrame with lowercase columns (time, open, high, low, close, volume, etc.)
        or None if fetch fails
    """
    if symbol not in SUPPORTED_SYMBOLS:
        logger.warning(f"Symbol {symbol} not in supported symbols: {SUPPORTED_SYMBOLS}")
        return None

    if timeframe not in TIMEFRAME_MAP:
        logger.warning(f"Timeframe {timeframe} not supported. Use: {list(TIMEFRAME_MAP.keys())}")
        return None

    mt5_timeframe = TIMEFRAME_MAP[timeframe]
    rates = None
    last_error = None

    # All MT5 calls must be under the lock for thread safety
    with _mt5_lock:
        if not _ensure_mt5_connection_unlocked():
            logger.error("Failed to establish MT5 connection")
            return None

        # symbol_select(symbol, True) enables the symbol in MarketWatch
        # It can return False if the symbol doesn't exist or there's an error
        # However, it may also return True even for symbols that are already enabled
        # We check if the symbol is visible after attempting selection
        selection_result = mt5.symbol_select(symbol, True)
        if not selection_result:
            # Check if symbol exists at all by getting its info
            symbol_info = mt5.symbol_info(symbol)
            if symbol_info is None:
                last_error = mt5.last_error()
                logger.error(f"Symbol {symbol} not found or cannot be selected: {last_error}")
                return None
            # Symbol exists but selection returned False - this can happen for already-selected symbols
            # Proceed anyway since symbol_info confirmed it exists
            logger.debug(f"symbol_select returned False for {symbol} but symbol_info succeeded, proceeding")

        rates = mt5.copy_rates_from_pos(symbol, mt5_timeframe, 0, bars)
        if rates is None or len(rates) == 0:
            last_error = mt5.last_error()

    # DataFrame conversion is outside the lock to minimize contention
    if rates is None or len(rates) == 0:
        logger.warning(f"Failed to fetch data for {symbol} on {timeframe}: {last_error}")
        return None
    
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s', errors='coerce')

    try:
        normalization = normalize_ohlc(
            df,
            context=f"{symbol} {timeframe}",
            enforce_utc=DATA_QUALITY.enforce_utc,
            sort_ascending=DATA_QUALITY.sort_ascending,
            drop_invalid_time=DATA_QUALITY.drop_invalid_time,
            drop_duplicates=DATA_QUALITY.drop_duplicates,
            fill_na_method=DATA_QUALITY.fill_na_method,
        )
    except ValueError as exc:
        logger.error(f"OHLC normalization failed for {symbol} {timeframe}: {exc}")
        return None

    df = normalization.df
    for issue in normalization.issues:
        logger.warning(f"[{symbol} {timeframe}] Data quality: {issue}")

    if df.empty:
        logger.error(f"All rows dropped during normalization for {symbol} {timeframe}")
        return None

    ohlc_cols = ['open', 'high', 'low', 'close']
    if any(col in df.columns and df[col].isna().any() for col in ohlc_cols):
        logger.warning(f"OHLC data for {symbol} {timeframe} contains NaNs after normalization")
        return None

    if 'volume' not in df.columns:
        if 'tick_volume' in df.columns:
            df['volume'] = df['tick_volume']
        elif 'real_volume' in df.columns:
            df['volume'] = df['real_volume']
    
    # Drop redundant volume columns to avoid confusion
    cols_to_drop = [c for c in ['tick_volume', 'real_volume'] if c in df.columns]
    if cols_to_drop:
        df = df.drop(columns=cols_to_drop)
    
    return df


def validate_data_freshness(df: pd.DataFrame, timeframe: str) -> Tuple[bool, Optional[str]]:
    """
    Validate that OHLC data is fresh enough for signal generation.
    
    Args:
        df: OHLC DataFrame with 'time' column (datetime)
        timeframe: Timeframe string (e.g., "M5", "H1")
    
    Returns:
        Tuple of (is_valid, error_message). error_message is None if valid.
    """
    if df.empty or 'time' not in df.columns:
        return False, "Empty DataFrame or missing time column"
    
    last_bar_time = df['time'].iloc[-1]
    if pd.isna(last_bar_time):
        return False, "Last bar time is NaN"
    
    # Convert to UTC-aware datetime for comparison
    if hasattr(last_bar_time, 'tzinfo') and last_bar_time.tzinfo is not None:
        last_bar_utc = last_bar_time
    else:
        # Assume MT5 returns UTC times
        last_bar_utc = last_bar_time.replace(tzinfo=timezone.utc)
    
    now_utc = datetime.now(timezone.utc)
    age_minutes = (now_utc - last_bar_utc).total_seconds() / 60
    
    max_age = TIMEFRAME_MAX_AGE_MINUTES.get(timeframe, 60)
    if age_minutes > max_age:
        return False, f"Data stale: last bar is {age_minutes:.0f} min old (max {max_age} for {timeframe})"
    
    return True, None


def detect_data_gaps(df: pd.DataFrame, timeframe: str) -> Tuple[bool, Optional[str]]:
    """
    Detect abnormal time gaps in OHLC data that indicate missing bars.
    
    Args:
        df: OHLC DataFrame with 'time' column (datetime), sorted by time
        timeframe: Timeframe string (e.g., "M5", "H1")
    
    Returns:
        Tuple of (has_gaps, warning_message). warning_message is None if no gaps.
    """
    if len(df) < 2 or 'time' not in df.columns:
        return False, None
    
    # Expected bar duration in minutes
    timeframe_minutes = {
        "M1": 1,
        "M5": 5,
        "M15": 15,
        "H1": 60,
        "H4": 240,
        "D1": 1440,
    }
    
    expected_gap = timeframe_minutes.get(timeframe, 60)
    max_allowed_gap = expected_gap * MAX_GAP_MULTIPLIER
    
    # Check gaps in recent bars (last 50 bars)
    recent_df = df.tail(50)
    time_diffs = recent_df['time'].diff().dropna()
    
    for i, diff in enumerate(time_diffs):
        gap_minutes = diff.total_seconds() / 60
        # Skip weekend gaps for daily timeframe (allow up to 3 days)
        if timeframe == "D1" and gap_minutes <= 4320:  # 3 days
            continue
        if gap_minutes > max_allowed_gap:
            return True, f"Data gap detected: {gap_minutes:.0f} min gap (max {max_allowed_gap} for {timeframe})"
    
    return False, None


def detect_zero_volume_streak(df: pd.DataFrame) -> Tuple[bool, Optional[str]]:
    """
    Detect consecutive zero-volume bars indicating illiquid/invalid data.
    
    Args:
        df: OHLC DataFrame with 'volume' column
    
    Returns:
        Tuple of (has_streak, warning_message). warning_message is None if no streak.
    """
    if 'volume' not in df.columns:
        return False, None
    
    # Check recent bars
    recent_volumes = df.tail(MIN_ZERO_VOLUME_STREAK * 2)['volume']
    
    # Count consecutive zeros from the end
    consecutive_zeros = 0
    for vol in reversed(recent_volumes.tolist()):
        if pd.isna(vol) or vol == 0:
            consecutive_zeros += 1
        else:
            break
    
    if consecutive_zeros >= MIN_ZERO_VOLUME_STREAK:
        return True, f"Illiquidity detected: {consecutive_zeros} consecutive zero-volume bars"
    
    return False, None


def validate_ohlc_quality(df: pd.DataFrame, timeframe: str) -> Tuple[bool, list]:
    """
    Comprehensive OHLC data quality validation.
    
    Args:
        df: OHLC DataFrame
        timeframe: Timeframe string
    
    Returns:
        Tuple of (is_valid, list_of_warnings). is_valid is False only for critical issues.
    """
    warnings = []
    
    # Critical: data freshness
    is_fresh, freshness_error = validate_data_freshness(df, timeframe)
    if not is_fresh:
        return False, [freshness_error]
    
    # Warning: data gaps (non-fatal but logged)
    has_gaps, gap_warning = detect_data_gaps(df, timeframe)
    if has_gaps:
        warnings.append(gap_warning)
    
    # Warning: zero volume streak (non-fatal but logged)
    has_streak, streak_warning = detect_zero_volume_streak(df)
    if has_streak:
        warnings.append(streak_warning)
    
    return True, warnings
