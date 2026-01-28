import pandas as pd
import logging
from dataclasses import dataclass, field
from typing import Optional, Dict
from config import TradingMode, get_timeframes, get_swing_length, get_recency_window, DATA_QUALITY
from data_fetcher import fetch_ohlc
from data_quality import normalize_ohlc
from mtf_alignment import align_ltf_to_htf
from feature_cache import FEATURE_CACHE_STORE, CachedFeatures, extract_last_bar_time
from smc_detector import (
    get_swing_points,
    get_structure_breaks,
    get_order_blocks,
    get_fvg,
    get_liquidity
)
from liquidity_detector import enhance_liquidity

logger = logging.getLogger(__name__)


@dataclass
class TimeframeAnalysis:
    """
    SMC analysis results for a single timeframe.

    Direction Encoding (consistent across all SMC structures):
        - 1 = Bullish (buy zones, upward breaks, bullish imbalances)
        - -1 = Bearish (sell zones, downward breaks, bearish imbalances)
        - 0 or NaN = No signal present

    Order Blocks (OB column):
        - OB=1: Bullish order block - a demand zone where price may reverse UP
                Use for LONG entries when price retraces to this zone
        - OB=-1: Bearish order block - a supply zone where price may reverse DOWN
                 Use for SHORT entries when price retraces to this zone

    FVG (FVG column):
        - FVG=1: Bullish fair value gap - created by strong upward move
                 Price may retrace to fill this gap before continuing up
        - FVG=-1: Bearish fair value gap - created by strong downward move
                  Price may retrace to fill this gap before continuing down

    BOS/CHoCH:
        - BOS=1: Bullish break of structure - swing high broken (trend continuation)
        - BOS=-1: Bearish break of structure - swing low broken (trend continuation)
        - CHOCH=1: Bullish change of character - swing high broken after downtrend (reversal)
        - CHOCH=-1: Bearish change of character - swing low broken after uptrend (reversal)

    Liquidity:
        - Liquidity=1: Buy-side liquidity (clustered highs/stops above)
        - Liquidity=-1: Sell-side liquidity (clustered lows/stops below)
        - Swept=1: Liquidity has been taken (stops triggered)
    """
    ohlc: pd.DataFrame
    swing_hl: pd.DataFrame
    bos_choch: pd.DataFrame
    order_blocks: pd.DataFrame
    fvg: pd.DataFrame
    liquidity: pd.DataFrame
    timeframe: str = ""  # The timeframe this analysis is for
    swing_length: int = 10  # Swing length used for this analysis
    recency_window: int = 20  # Recency window for this timeframe


@dataclass
class MTFAnalysis:
    """
    Multi-timeframe SMC analysis combining HTF, MTF, and LTF.

    Trading Flow:
    1. HTF determines overall bias and dealing range (premium/discount zones)
    2. MTF confirms structure (BOS/CHoCH) in the direction of HTF bias
    3. LTF provides precise entry at order blocks or FVGs

    Attributes:
        htf: Higher timeframe analysis (trend/bias determination)
        mtf: Middle timeframe analysis (structure confirmation)
        ltf: Lower timeframe analysis (entry precision)
        timeframes: Dict mapping 'htf', 'mtf', 'ltf' to timeframe strings
    """
    htf: TimeframeAnalysis
    mtf: TimeframeAnalysis
    ltf: TimeframeAnalysis
    timeframes: Dict[str, str] = field(default_factory=dict)


def analyze_mtf(symbol: str, trading_mode: TradingMode) -> Optional[MTFAnalysis]:
    """
    Perform multi-timeframe SMC analysis for a symbol (live mode - fetches from MT5).

    Each timeframe uses an appropriate swing_length for its granularity:
    - HTF (D1/H4): Longer swing length to capture major structure
    - MTF (H4/H1): Medium swing length for intermediate structure
    - LTF (H1/M15/M5): Shorter swing length for entry precision

    Args:
        symbol: Trading symbol (e.g., 'XAUUSD')
        trading_mode: Trading mode determining timeframe selection

    Returns:
        MTFAnalysis with all three timeframe analyses, or None if data fetch fails
    """
    timeframes = get_timeframes(trading_mode)

    htf_ohlc = fetch_ohlc(symbol, timeframes["htf"])
    mtf_ohlc = fetch_ohlc(symbol, timeframes["mtf"])
    ltf_ohlc = fetch_ohlc(symbol, timeframes["ltf"])

    if htf_ohlc is None or mtf_ohlc is None or ltf_ohlc is None:
        logger.warning(f"Failed to fetch data for {symbol} on one or more timeframes")
        return None

    return analyze_mtf_from_ohlc(
        htf_ohlc=htf_ohlc,
        mtf_ohlc=mtf_ohlc,
        ltf_ohlc=ltf_ohlc,
        trading_mode=trading_mode,
        symbol=symbol,
        use_cache=True,
    )


def analyze_mtf_from_ohlc(
    htf_ohlc: pd.DataFrame,
    mtf_ohlc: pd.DataFrame,
    ltf_ohlc: pd.DataFrame,
    trading_mode: TradingMode,
    symbol: Optional[str] = None,
    use_cache: bool = True,
) -> Optional[MTFAnalysis]:
    """
    Perform multi-timeframe SMC analysis from pre-loaded OHLC data.

    This is the pure analysis function used by both live trading and backtesting.
    It does not fetch data from MT5, making it suitable for historical analysis.

    Args:
        htf_ohlc: Higher timeframe OHLC DataFrame
        mtf_ohlc: Middle timeframe OHLC DataFrame
        ltf_ohlc: Lower timeframe OHLC DataFrame
        trading_mode: Trading mode determining timeframe selection

    Returns:
        MTFAnalysis with all three timeframe analyses, or None if data is invalid
    """
    if htf_ohlc is None or mtf_ohlc is None or ltf_ohlc is None:
        logger.warning("One or more OHLC inputs are None")
        return None

    htf_norm = normalize_ohlc(
        htf_ohlc,
        context="HTF",
        enforce_utc=DATA_QUALITY.enforce_utc,
        sort_ascending=DATA_QUALITY.sort_ascending,
        drop_invalid_time=DATA_QUALITY.drop_invalid_time,
        drop_duplicates=DATA_QUALITY.drop_duplicates,
        fill_na_method=DATA_QUALITY.fill_na_method,
    )
    mtf_norm = normalize_ohlc(
        mtf_ohlc,
        context="MTF",
        enforce_utc=DATA_QUALITY.enforce_utc,
        sort_ascending=DATA_QUALITY.sort_ascending,
        drop_invalid_time=DATA_QUALITY.drop_invalid_time,
        drop_duplicates=DATA_QUALITY.drop_duplicates,
        fill_na_method=DATA_QUALITY.fill_na_method,
    )
    ltf_norm = normalize_ohlc(
        ltf_ohlc,
        context="LTF",
        enforce_utc=DATA_QUALITY.enforce_utc,
        sort_ascending=DATA_QUALITY.sort_ascending,
        drop_invalid_time=DATA_QUALITY.drop_invalid_time,
        drop_duplicates=DATA_QUALITY.drop_duplicates,
        fill_na_method=DATA_QUALITY.fill_na_method,
    )

    for issue in htf_norm.issues:
        logger.warning(f"[HTF] Data quality: {issue}")
    for issue in mtf_norm.issues:
        logger.warning(f"[MTF] Data quality: {issue}")
    for issue in ltf_norm.issues:
        logger.warning(f"[LTF] Data quality: {issue}")

    htf_ohlc = htf_norm.df
    mtf_ohlc = mtf_norm.df
    ltf_ohlc = ltf_norm.df

    if htf_ohlc.empty:
        logger.warning("HTF OHLC data is empty after normalization")
        return None
    if mtf_ohlc.empty:
        logger.warning("MTF OHLC data is empty after normalization")
        return None
    if ltf_ohlc.empty:
        logger.warning("LTF OHLC data is empty after normalization")
        return None

    ltf_ohlc = align_ltf_to_htf(ltf_ohlc, htf_ohlc)

    timeframes = get_timeframes(trading_mode)

    # Use timeframe-specific swing lengths for accurate structure detection
    htf_swing_length = get_swing_length(timeframes["htf"])
    mtf_swing_length = get_swing_length(timeframes["mtf"])
    ltf_swing_length = get_swing_length(timeframes["ltf"])

    htf_analysis = _analyze_timeframe(
        htf_ohlc, htf_swing_length, timeframes["htf"], symbol=symbol, use_cache=use_cache
    )
    mtf_analysis = _analyze_timeframe(
        mtf_ohlc, mtf_swing_length, timeframes["mtf"], symbol=symbol, use_cache=use_cache
    )
    ltf_analysis = _analyze_timeframe(
        ltf_ohlc, ltf_swing_length, timeframes["ltf"], symbol=symbol, use_cache=use_cache
    )

    return MTFAnalysis(
        htf=htf_analysis,
        mtf=mtf_analysis,
        ltf=ltf_analysis,
        timeframes=timeframes
    )


def analyze_timeframe(
    ohlc: pd.DataFrame,
    timeframe: str,
    symbol: Optional[str] = None,
    use_cache: bool = True,
) -> Optional[TimeframeAnalysis]:
    """
    Analyze a single timeframe for entry refinement or standalone checks.
    """
    if ohlc is None or ohlc.empty:
        return None
    swing_length = get_swing_length(timeframe)
    return _analyze_timeframe(
        ohlc=ohlc,
        swing_length=swing_length,
        timeframe=timeframe,
        symbol=symbol,
        use_cache=use_cache,
    )


def _safe_df(result: Optional[pd.DataFrame]) -> pd.DataFrame:
    return result if isinstance(result, pd.DataFrame) else pd.DataFrame()


def _check_index_compatibility(ohlc: pd.DataFrame, smc_df: pd.DataFrame, name: str, timeframe: str) -> None:
    """
    Check if SMC DataFrame index is compatible with OHLC index.
    
    Logs a warning if indices don't match, which can cause issues
    with zone touch counting, mitigation checks, and sequence validation.
    """
    if smc_df.empty or ohlc.empty:
        return
    
    # Check if any SMC indices are in the OHLC
    smc_indices = set(smc_df.index.tolist())
    ohlc_indices = set(ohlc.index.tolist())
    
    overlap = smc_indices & ohlc_indices
    overlap_ratio = len(overlap) / len(smc_indices) if smc_indices else 1.0
    
    if overlap_ratio < 0.5:
        logger.warning(
            f"[{timeframe}] Index mismatch detected for {name}: "
            f"only {overlap_ratio:.0%} of SMC indices found in OHLC. "
            f"This may cause issues with zone freshness and sequence validation."
        )


def _analyze_timeframe(
    ohlc: pd.DataFrame,
    swing_length: int,
    timeframe: str = "",
    symbol: Optional[str] = None,
    use_cache: bool = True,
) -> TimeframeAnalysis:
    """
    Analyze a single timeframe for all SMC structures.

    Args:
        ohlc: OHLC DataFrame for the timeframe
        swing_length: Number of bars for swing point detection
        timeframe: Timeframe string (e.g., "H4") for metadata

    Returns:
        TimeframeAnalysis with all SMC structures detected
    """
    last_bar_time = extract_last_bar_time(ohlc)
    if (
        use_cache
        and symbol
        and timeframe
        and last_bar_time is not None
    ):
        cached = FEATURE_CACHE_STORE.get(symbol, timeframe, last_bar_time)
        if cached is not None:
            return TimeframeAnalysis(
                ohlc=ohlc,
                swing_hl=cached.swing_hl,
                bos_choch=cached.bos_choch,
                order_blocks=cached.order_blocks,
                fvg=cached.fvg,
                liquidity=cached.liquidity,
                timeframe=timeframe,
                swing_length=swing_length,
                recency_window=get_recency_window(timeframe) if timeframe else 20,
            )

    swing_hl = _safe_df(get_swing_points(ohlc, swing_length))

    if swing_hl.empty:
        bos_choch = pd.DataFrame()
        order_blocks = pd.DataFrame()
        liquidity = pd.DataFrame()
    else:
        bos_choch = _safe_df(get_structure_breaks(ohlc, swing_hl))
        order_blocks = _safe_df(get_order_blocks(ohlc, swing_hl))
        liquidity = _safe_df(get_liquidity(ohlc, swing_hl))
        liquidity = enhance_liquidity(ohlc, swing_hl, liquidity)
        
        # Check index compatibility for each SMC structure
        _check_index_compatibility(ohlc, order_blocks, "order_blocks", timeframe)
        _check_index_compatibility(ohlc, bos_choch, "bos_choch", timeframe)
        _check_index_compatibility(ohlc, liquidity, "liquidity", timeframe)

    fvg = _safe_df(get_fvg(ohlc))
    _check_index_compatibility(ohlc, fvg, "fvg", timeframe)

    recency_window = get_recency_window(timeframe) if timeframe else 20

    analysis = TimeframeAnalysis(
        ohlc=ohlc,
        swing_hl=swing_hl,
        bos_choch=bos_choch,
        order_blocks=order_blocks,
        fvg=fvg,
        liquidity=liquidity,
        timeframe=timeframe,
        swing_length=swing_length,
        recency_window=recency_window
    )

    if (
        use_cache
        and symbol
        and timeframe
        and last_bar_time is not None
    ):
        FEATURE_CACHE_STORE.set(
            symbol,
            timeframe,
            last_bar_time,
            CachedFeatures(
                swing_hl=swing_hl,
                bos_choch=bos_choch,
                order_blocks=order_blocks,
                fvg=fvg,
                liquidity=liquidity,
            ),
        )

    return analysis
