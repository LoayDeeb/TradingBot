from typing import Optional, Tuple, Dict, List
from datetime import datetime, timezone
import logging
import pandas as pd
from config import (
    TradingMode, TPMode, DEFAULT_TP_MODE, get_pip_value, get_pip_size, get_timeframes,
    is_high_probability_session, get_current_session, SMC_MIN_RR_RATIO,
    FORCE_FIXED_RR, FIXED_RR_RATIO,
    DISPLACEMENT, ENABLE_PARTIAL_TP, PARTIAL_TP1_FRACTION, PARTIAL_TP2_FRACTION,
    PARTIAL_TP3_FRACTION, ML_SCORING, MLFilterMode
)
from mtf_analyzer import analyze_mtf, analyze_mtf_from_ohlc, analyze_timeframe, MTFAnalysis
from confluence import calculate_confluence, has_structure_confirmation
from bias import get_htf_bias
from entry import find_entry_zone, find_opposing_zones
from instrument_registry import get_instrument_meta, round_lot
from risk_management import (
    calculate_sl,
    calculate_tp,
    calculate_position_size,
    meets_min_rr,
    _calculate_atr,
)
from execution_model import apply_execution_model, adjust_rr_for_commission
from displacement_detector import score_displacement
from order_block_detector import get_best_order_blocks_df
from fvg_detector import get_valid_fvgs_df
from zone_registry import ZoneRegistry
from risk_limits import RiskGuard
from models import Signal, SignalOutcome
from signal_audit import SignalDecisionTrace, GateResult, record_trace
from feature_snapshot import capture_signal_features
from signal_scorer import score_signal, is_scorer_ready
from zones import is_price_in_ote, calculate_ote_zone
from premium_discount import resolve_dealing_range, classify_price_position, validate_price_in_zone
from data_fetcher import fetch_ohlc, validate_ohlc_quality, get_dynamic_pip_config
from entry_strategies import (
    EntryStrategy, ScoredEntryZone, find_entry_zone_multi_strategy,
    get_best_entry_by_strategy, format_strategy_comparison_message,
    get_strategy_recommendation
)
import idm_detector

logger = logging.getLogger(__name__)

_ZONE_REGISTRY = ZoneRegistry()
_RISK_GUARD = RiskGuard()


def _init_trace(symbol: str, trading_mode: TradingMode) -> SignalDecisionTrace:
    timeframes = get_timeframes(trading_mode)
    timeframe = timeframes.get("ltf", trading_mode.value if hasattr(trading_mode, "value") else "unknown")
    return SignalDecisionTrace(
        symbol=symbol,
        timeframe=timeframe,
        gates=[],
        created_at=datetime.now(timezone.utc).isoformat(),
    )


def _record_gate(trace: Optional[SignalDecisionTrace], name: str, passed: bool, details: Dict[str, object]) -> None:
    if trace is None:
        return
    trace.gates.append(GateResult(name=name, passed=passed, details=details))


def _record_block(trace: Optional[SignalDecisionTrace], name: str, details: Dict[str, object]) -> None:
    if trace is None:
        return
    _record_gate(trace, name, False, details)
    record_trace(trace)


def _record_success(trace: Optional[SignalDecisionTrace], details: Dict[str, object]) -> None:
    if trace is None:
        return
    _record_gate(trace, "signal", True, details)
    record_trace(trace)


def _serialize_index_value(value: Optional[object]) -> Optional[object]:
    if value is None:
        return None
    if isinstance(value, (int, float, str)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    try:
        return int(value)
    except (TypeError, ValueError):
        return str(value)


def _build_signal_context(
    *,
    zone_type: str,
    price_position_pct: Optional[float],
    dealing_range_source: Optional[str],
    entry_range_source: Optional[str],
    entry_zone: Dict[str, object],
    entry_price: float,
    structure_type: str,
    structure_bar_index: Optional[object],
    displacement_score: float,
    in_ote_zone: bool,
    is_trend_following: bool,
    has_liquidity_sweep: bool,
    htf_bias: Optional[int],
    strategy_name: Optional[str] = None,
    strategy_quality: Optional[float] = None,
) -> Tuple[Dict[str, object], List[str]]:
    zone_source = entry_zone.get("zone_source") if entry_zone else None

    metadata = {
        "entry_price": entry_price,
        "zone_type": zone_type,
        "zone_source": zone_source,
        "zone_id": entry_zone.get("zone_id") if entry_zone else None,
        "zone_touches": entry_zone.get("touches") if entry_zone else None,
        "zone_fresh": entry_zone.get("is_fresh") if entry_zone else None,
        "price_position_pct": round(price_position_pct, 2) if price_position_pct is not None else None,
        "dealing_range_source": dealing_range_source,
        "entry_range_source": entry_range_source,
        "structure_type": structure_type,
        "structure_bar_index": _serialize_index_value(structure_bar_index),
        "displacement_score": round(displacement_score, 3),
        "ote_in_zone": in_ote_zone,
        "trend_following": is_trend_following,
        "liquidity_sweep": has_liquidity_sweep,
        "htf_bias": htf_bias,
    }

    if strategy_name:
        metadata["entry_strategy"] = strategy_name
    if strategy_quality is not None:
        metadata["entry_quality"] = round(strategy_quality, 3)

    notes: List[str] = []
    if price_position_pct is not None:
        notes.append(f"Zone: {zone_type} ({price_position_pct:.1f}%)")
    else:
        notes.append(f"Zone: {zone_type}")
    if zone_source:
        notes.append(f"Entry source: {zone_source}")
    if structure_type:
        notes.append(f"Structure: {structure_type}")
    if is_trend_following:
        notes.append("Trend-following setup")
    if in_ote_zone:
        notes.append("OTE aligned")
    if has_liquidity_sweep:
        notes.append("Liquidity sweep confirmed")
    if displacement_score:
        notes.append(f"Displacement score: {displacement_score:.2f}")
    if strategy_name:
        notes.append(f"Entry strategy: {strategy_name}")
    if strategy_quality is not None:
        notes.append(f"Entry quality: {strategy_quality:.2f}")

    return metadata, notes


def _resolve_trade_style(trading_mode: TradingMode, is_trend_following: bool) -> str:
    if is_trend_following:
        return "trend"
    if trading_mode == TradingMode.SCALPING:
        return "scalping"
    return "swing"


def _calculate_fixed_tp(
    entry_price: float,
    stop_loss: float,
    trade_direction: int,
    rr_ratio: float,
) -> Optional[float]:
    risk = abs(entry_price - stop_loss)
    if risk <= 0:
        return None
    if trade_direction == 1:
        return entry_price + (risk * rr_ratio)
    if trade_direction == -1:
        return entry_price - (risk * rr_ratio)
    return None


def _ensure_tp_order(
    entry_price: float,
    stop_loss: float,
    trade_direction: int,
    tp1: float,
    tp2: float,
    tp3: float,
) -> Tuple[float, float, float, bool, bool]:
    risk = abs(entry_price - stop_loss)
    if risk <= 0:
        return tp1, tp2, tp3, False, False

    adjusted_tp2 = False
    adjusted_tp3 = False
    if trade_direction == 1:
        if tp2 <= tp1:
            tp2 = tp1 + risk
            adjusted_tp2 = True
        if tp3 <= tp2:
            tp3 = tp2 + risk
            adjusted_tp3 = True
    elif trade_direction == -1:
        if tp2 >= tp1:
            tp2 = tp1 - risk
            adjusted_tp2 = True
        if tp3 >= tp2:
            tp3 = tp2 - risk
            adjusted_tp3 = True
    return tp1, tp2, tp3, adjusted_tp2, adjusted_tp3


def _zone_within(inner: Dict[str, object], outer: Dict[str, object]) -> bool:
    try:
        inner_top = float(inner["top"])
        inner_bottom = float(inner["bottom"])
        outer_top = float(outer["top"])
        outer_bottom = float(outer["bottom"])
    except (KeyError, TypeError, ValueError):
        return False

    outer_range = abs(outer_top - outer_bottom)
    epsilon = max(outer_range * 0.001, 1e-9)
    return inner_top <= (outer_top + epsilon) and inner_bottom >= (outer_bottom - epsilon)


def _refine_entry_zone(
    symbol: str,
    trade_direction: int,
    zone_type: str,
    swing_high: float,
    swing_low: float,
    entry_zone: Dict[str, object],
    allow_near_zone: bool,
    skip_mitigation_check: bool,
) -> Tuple[Dict[str, object], Optional[pd.DataFrame], Dict[str, object]]:
    refinement = {"refined": False, "timeframe": None}
    if entry_zone.get("zone_source") == "inverse_fvg":
        return entry_zone, None, refinement
    if skip_mitigation_check:
        return entry_zone, None, refinement

    try:
        swing_high = float(swing_high)
        swing_low = float(swing_low)
    except (TypeError, ValueError):
        return entry_zone, None, refinement
    if pd.isna(swing_high) or pd.isna(swing_low) or swing_high <= swing_low:
        return entry_zone, None, refinement

    m15_ohlc = fetch_ohlc(symbol, "M15", bars=500)
    if m15_ohlc is None or m15_ohlc.empty:
        return entry_zone, None, refinement

    m15_analysis = analyze_timeframe(m15_ohlc, "M15", symbol=symbol, use_cache=True)
    if m15_analysis is None:
        return entry_zone, None, refinement

    try:
        m15_price = float(m15_ohlc["close"].iloc[-1])
    except (TypeError, ValueError, KeyError):
        return entry_zone, None, refinement

    m15_atr = _calculate_atr(m15_ohlc, period=14)
    m15_obs = _get_scored_order_blocks(
        m15_ohlc,
        m15_analysis.swing_hl,
        trade_direction,
        None,
        m15_price,
        m15_atr,
        m15_analysis.order_blocks,
        None,
    )
    m15_fvgs = _get_scored_fvgs(
        m15_ohlc,
        trade_direction,
        m15_price,
        m15_atr,
        m15_analysis.fvg,
    )
    m15_zone = find_entry_zone(
        m15_price,
        m15_obs,
        m15_fvgs,
        zone_type,
        swing_high,
        swing_low,
        trade_direction,
        ohlc=m15_ohlc,
        max_touches=6,
        check_mitigation=not skip_mitigation_check,
        structure_bar_index=None,
        allow_near_zone=allow_near_zone,
    )
    if m15_zone is None:
        return entry_zone, None, refinement

    selected_zone = m15_zone
    selected_ohlc = m15_ohlc
    refinement = {"refined": True, "timeframe": "M15"}

    m1_ohlc = fetch_ohlc(symbol, "M1", bars=500)
    if m1_ohlc is None or m1_ohlc.empty:
        return selected_zone, selected_ohlc, refinement

    m1_analysis = analyze_timeframe(m1_ohlc, "M1", symbol=symbol, use_cache=True)
    if m1_analysis is None:
        return selected_zone, selected_ohlc, refinement

    try:
        m1_price = float(m1_ohlc["close"].iloc[-1])
    except (TypeError, ValueError, KeyError):
        return selected_zone, selected_ohlc, refinement

    m1_atr = _calculate_atr(m1_ohlc, period=14)
    m1_obs = _get_scored_order_blocks(
        m1_ohlc,
        m1_analysis.swing_hl,
        trade_direction,
        None,
        m1_price,
        m1_atr,
        m1_analysis.order_blocks,
        None,
    )
    m1_fvgs = _get_scored_fvgs(
        m1_ohlc,
        trade_direction,
        m1_price,
        m1_atr,
        m1_analysis.fvg,
    )
    m1_zone = find_entry_zone(
        m1_price,
        m1_obs,
        m1_fvgs,
        zone_type,
        swing_high,
        swing_low,
        trade_direction,
        ohlc=m1_ohlc,
        max_touches=6,
        check_mitigation=not skip_mitigation_check,
        structure_bar_index=None,
        allow_near_zone=allow_near_zone,
    )

    if m1_zone and _zone_within(m1_zone, selected_zone):
        refinement = {"refined": True, "timeframe": "M1"}
        return m1_zone, m1_ohlc, refinement

    return selected_zone, selected_ohlc, refinement

def _extract_htf_swing_range(mtf_analysis: MTFAnalysis) -> Tuple[Optional[float], Optional[float]]:
    """
    Extract the ACTIVE dealing range from Higher Timeframe swing points.

    SMC Principle: The HTF defines the "dealing range" - the range between the
    most recent significant swing high and swing low that bound current price action.
    This is NOT the max/min of multiple swings, but the ACTIVE trading range.

    ICT-CORRECT STRATEGY:
    1. Build a unified sequence of all swings sorted by time
    2. Start from the MOST RECENT swing
    3. Find the NEAREST PRIOR swing of OPPOSITE type
    4. These two form the active dealing range

    This ensures we capture the actual current trading range, not arbitrary
    combinations of the latest high and latest low which may be from different
    price legs entirely.

    Args:
        mtf_analysis: Multi-timeframe analysis containing HTF data

    Returns:
        Tuple of (swing_high, swing_low) from HTF, or (None, None) if unavailable
    """
    htf_swing_hl = mtf_analysis.htf.swing_hl
    htf_ohlc = mtf_analysis.htf.ohlc

    if htf_swing_hl is None or htf_swing_hl.empty or 'HighLow' not in htf_swing_hl.columns:
        return None, None

    if htf_ohlc is None or htf_ohlc.empty:
        return None, None

    try:
        # Filter to only rows with actual swings (HighLow != 0)
        swings_only = htf_swing_hl[htf_swing_hl['HighLow'] != 0].copy()
        if len(swings_only) < 2:
            return None, None

        # Sort by index to ensure chronological order
        swings_only = swings_only.sort_index()
        swing_indices = swings_only.index.tolist()
        swing_types = swings_only['HighLow'].tolist()

        # Start from the MOST RECENT swing
        last_idx = swing_indices[-1]
        last_type = swing_types[-1]  # 1 = high, -1 = low

        # Find the NEAREST PRIOR swing of OPPOSITE type
        opposite_idx = None
        opposite_type = -last_type  # Looking for opposite

        for i in range(len(swing_indices) - 2, -1, -1):
            if swing_types[i] == opposite_type:
                opposite_idx = swing_indices[i]
                break

        if opposite_idx is None:
            return None, None

        # Extract price values based on swing type
        if last_idx not in htf_ohlc.index or opposite_idx not in htf_ohlc.index:
            return None, None

        if last_type == 1:
            # Most recent is a swing HIGH, prior opposite is a swing LOW
            swing_high = float(htf_ohlc.loc[last_idx, 'high'])
            swing_low = float(htf_ohlc.loc[opposite_idx, 'low'])
        else:
            # Most recent is a swing LOW, prior opposite is a swing HIGH
            swing_high = float(htf_ohlc.loc[opposite_idx, 'high'])
            swing_low = float(htf_ohlc.loc[last_idx, 'low'])

        # Validate the range
        if pd.isna(swing_high) or pd.isna(swing_low):
            return None, None

        if swing_high <= swing_low:
            # This shouldn't happen with proper swing detection, but guard anyway
            logger.debug(f"Invalid dealing range: high {swing_high} <= low {swing_low}")
            return None, None

        logger.debug(
            f"HTF dealing range: high={swing_high:.5f} (idx={last_idx if last_type == 1 else opposite_idx}), "
            f"low={swing_low:.5f} (idx={opposite_idx if last_type == 1 else last_idx})"
        )

        return swing_high, swing_low

    except (KeyError, IndexError, TypeError) as e:
        logger.debug(f"Error extracting HTF swing range: {e}")
        return None, None


def _extract_ltf_swing_range(mtf_analysis: MTFAnalysis) -> Tuple[Optional[float], Optional[float]]:
    """
    Extract swing high and low from Lower Timeframe for entry precision.

    LTF swings are used for:
    - Fine-tuning entry zones
    - Stop loss placement
    - Immediate structure context

    Args:
        mtf_analysis: Multi-timeframe analysis containing LTF data

    Returns:
        Tuple of (swing_high, swing_low) from LTF, or (None, None) if unavailable
    """
    ltf_swing_hl = mtf_analysis.ltf.swing_hl
    ltf_ohlc = mtf_analysis.ltf.ohlc

    if ltf_swing_hl is None or ltf_swing_hl.empty or 'HighLow' not in ltf_swing_hl.columns:
        return None, None

    if ltf_ohlc is None or ltf_ohlc.empty:
        return None, None

    swing_high_mask = ltf_swing_hl['HighLow'] == 1
    swing_low_mask = ltf_swing_hl['HighLow'] == -1

    if not swing_high_mask.any() or not swing_low_mask.any():
        return None, None

    swing_high_indices = ltf_swing_hl[swing_high_mask].index
    swing_low_indices = ltf_swing_hl[swing_low_mask].index

    try:
        swing_high_prices = ltf_ohlc.loc[ltf_ohlc.index.isin(swing_high_indices), 'high']
        swing_low_prices = ltf_ohlc.loc[ltf_ohlc.index.isin(swing_low_indices), 'low']
    except KeyError:
        return None, None

    if swing_high_prices.empty or swing_low_prices.empty:
        return None, None

    recent_count = min(5, len(swing_high_prices), len(swing_low_prices))
    if recent_count < 1:
        return None, None

    recent_highs = swing_high_prices.tail(recent_count)
    recent_lows = swing_low_prices.tail(recent_count)

    swing_high = float(recent_highs.max())
    swing_low = float(recent_lows.min())

    if pd.isna(swing_high) or pd.isna(swing_low) or swing_high <= swing_low:
        return None, None

    return swing_high, swing_low


def _resolve_displacement_indices(
    mtf_ohlc: pd.DataFrame,
    ltf_ohlc: pd.DataFrame,
    structure_bar_index: Optional[object],
) -> Tuple[Optional[int], Optional[int]]:
    if ltf_ohlc is None or ltf_ohlc.empty:
        return None, None

    end_idx = None
    if (
        structure_bar_index is not None
        and mtf_ohlc is not None
        and not mtf_ohlc.empty
        and "time" in mtf_ohlc.columns
        and structure_bar_index in mtf_ohlc.index
    ):
        structure_time = mtf_ohlc.loc[structure_bar_index, "time"]
        if structure_time is not None and not pd.isna(structure_time) and "time" in ltf_ohlc.columns:
            ltf_times = pd.to_datetime(ltf_ohlc["time"], utc=True, errors="coerce")
            if ltf_times.notna().any():
                structure_time = pd.to_datetime(structure_time, utc=True, errors="coerce")
                if structure_time is not None and not pd.isna(structure_time):
                    candidates = ltf_times[ltf_times <= structure_time]
                    if not candidates.empty:
                        end_idx = int(candidates.index[-1])

    if end_idx is None:
        end_idx = len(ltf_ohlc) - 1

    start_idx = None
    if isinstance(end_idx, int):
        start_idx = max(0, end_idx - DISPLACEMENT.lookback_bars + 1)

    return start_idx, end_idx


def _get_scored_order_blocks(
    ltf_ohlc: pd.DataFrame,
    swing_hl: pd.DataFrame,
    trade_direction: int,
    displacement_start_idx: Optional[object],
    current_price: float,
    atr: Optional[float],
    raw_order_blocks: Optional[pd.DataFrame],
    structure_bar_index: Optional[object],
) -> pd.DataFrame:
    if ltf_ohlc is None or ltf_ohlc.empty:
        return raw_order_blocks if raw_order_blocks is not None else pd.DataFrame()

    current_bar_index = ltf_ohlc.index[-1]
    scored = get_best_order_blocks_df(
        ltf_ohlc,
        swing_hl,
        trade_direction,
        displacement_start_idx=displacement_start_idx,
        current_price=current_price,
        atr=atr,
        order_blocks_df=raw_order_blocks,
        zone_registry=_ZONE_REGISTRY,
        structure_bar_index=structure_bar_index,
        current_bar_index=current_bar_index,
    )
    if scored is not None and not scored.empty:
        return scored
    return raw_order_blocks if raw_order_blocks is not None else pd.DataFrame()


def _get_scored_fvgs(
    ltf_ohlc: pd.DataFrame,
    trade_direction: int,
    current_price: float,
    atr: Optional[float],
    raw_fvgs: Optional[pd.DataFrame],
) -> pd.DataFrame:
    if ltf_ohlc is None or ltf_ohlc.empty:
        return raw_fvgs if raw_fvgs is not None else pd.DataFrame()

    current_bar_index = ltf_ohlc.index[-1]
    scored = get_valid_fvgs_df(
        ltf_ohlc,
        trade_direction,
        atr=atr,
        fvg_df=raw_fvgs,
        zone_registry=_ZONE_REGISTRY,
        current_bar_index=current_bar_index,
    )
    if isinstance(scored, pd.DataFrame):
        return scored
    return pd.DataFrame()


def generate_signal_from_analysis(
    symbol: str,
    trading_mode: TradingMode,
    account_balance: float,
    mtf_analysis: MTFAnalysis,
    risk_percent: float = 1.0,
    min_confluence: int = 3,
    min_rr: float = SMC_MIN_RR_RATIO,
    pip_value: Optional[float] = None,
    pip_size: Optional[float] = None,
    using_default_balance: bool = False,
    require_liquidity_sweep: bool = False,
    require_htf_bias_alignment: bool = False,
    skip_freshness_check: bool = False,
    allow_trend_following: bool = True,
    allow_extreme_zone_entries: bool = False,
    allow_near_zone: bool = True,
    skip_mitigation_check: bool = False,
    tp_mode: TPMode = DEFAULT_TP_MODE,
    # IDM (Inducement) SMC Settings - runtime overrides
    require_idm_sweep: Optional[bool] = None,  # None = use config default
    require_entry_after_sweep: Optional[bool] = None,  # None = use config default
    require_entry_after_displacement: Optional[bool] = None,  # None = use config default
) -> Optional[Signal]:
    """
    Core SMC signal construction from a precomputed MTFAnalysis.

    This is the pure analysis function used by both live trading and backtesting.
    It does not fetch data from MT5 or check real-time sessions.

    Signal Generation Modes:
    1. Counter-trend (strict): Requires structure confirmation (BOS/CHoCH) in the
       direction of the intended trade before entry. E.g., to SELL in premium,
       need bearish BOS/CHoCH first.
    2. Trend-following (allow_trend_following=True): Allows entries WITH the trend
       when price retraces to discount/premium zones. E.g., in a bullish trend,
       BUY when price pulls back to discount zone, using the existing bullish
       structure as confirmation.

    Args:
        symbol: Trading symbol (e.g., 'XAUUSD')
        trading_mode: Trading mode (swing, intraday, scalping)
        account_balance: Account balance for position sizing
        mtf_analysis: Pre-computed multi-timeframe analysis
        risk_percent: Risk percentage per trade (0.5-2.0)
        min_confluence: Minimum confluence score required (default 3/5)
        min_rr: Minimum risk:reward ratio required (default 2.0)
        pip_value: Pip value for position size calculation
        pip_size: Pip size for position size calculation
        using_default_balance: Flag indicating if account_balance is a default value
        require_liquidity_sweep: If True, enforce strict ICT SMC sequence
        require_htf_bias_alignment: If True, enforce HTF bias alignment
        skip_freshness_check: If True, skip data freshness validation (for backtesting)
        allow_trend_following: If True, allow WITH-trend entries from discount/premium
            zones without requiring counter-structure confirmation. This is essential
            for trending markets where counter-trend structure breaks are rare.
        allow_extreme_zone_entries: If True, allow entries at extreme zones (>85% or <15%)
            even without perfect structure confirmation. This is useful for catching
            potential reversal setups at market extremes. Use with caution.
        allow_near_zone: If True, allow entries when price is NEAR a zone (within buffer
            distance) rather than exactly inside it. Useful for limit-style entries
            and backtesting; set False for strict in-zone entries.
        skip_mitigation_check: If True, skip zone mitigation check. Essential for
            backtesting to avoid look-ahead bias (SMC library computes mitigation
            using full dataset, not just data up to current bar).

    Returns:
        Signal if valid setup found, None otherwise.
    """
    trace = _init_trace(symbol, trading_mode)

    ltf_ohlc = mtf_analysis.ltf.ohlc
    if ltf_ohlc.empty:
        logger.debug(f"[{symbol}] Skipping: empty LTF OHLC data")
        _record_block(trace, "input", {"reason": "empty_ltf_ohlc"})
        return None

    # Validate data freshness (skip for backtesting)
    if not skip_freshness_check:
        from data_fetcher import validate_ohlc_quality
        timeframes = get_timeframes(trading_mode)
        ltf_timeframe = timeframes.get("ltf", "M15")
        is_valid, quality_warnings = validate_ohlc_quality(ltf_ohlc, ltf_timeframe)
        if not is_valid:
            logger.info(f"[{symbol}] Skipping: {quality_warnings[0] if quality_warnings else 'data quality issue'}")
            _record_block(trace, "data_quality", {"reason": "data_quality", "warning": quality_warnings[:1] if quality_warnings else []})
            return None
        for warning in quality_warnings:
            logger.warning(f"[{symbol}] Data quality warning: {warning}")

    # Guard against NaN in the last close price
    last_close = ltf_ohlc['close'].iloc[-1]
    if pd.isna(last_close):
        logger.debug(f"[{symbol}] Skipping: last close price is NaN")
        _record_block(trace, "input", {"reason": "last_close_nan"})
        return None
    current_price = float(last_close)

    dealing_range = resolve_dealing_range(
        htf_ohlc=mtf_analysis.htf.ohlc,
        htf_swing_hl=mtf_analysis.htf.swing_hl,
        ltf_ohlc=mtf_analysis.ltf.ohlc,
        ltf_swing_hl=mtf_analysis.ltf.swing_hl,
        structure_details=None,
    )

    if dealing_range is None:
        logger.info(f"[{symbol}] BLOCKED: no valid swing range (need 2+ opposite swings in HTF/LTF)")
        _record_block(trace, "dealing_range", {"reason": "no_valid_range"})
        return None

    htf_swing_high = dealing_range.range_high
    htf_swing_low = dealing_range.range_low

    logger.info(
        f"[{symbol}] Analyzing: price={current_price:.2f}, "
        f"range=[{htf_swing_low:.2f} - {htf_swing_high:.2f}] ({dealing_range.source})"
    )

    # Also extract LTF swings for entry precision
    ltf_swing_high, ltf_swing_low = _extract_ltf_swing_range(mtf_analysis)

    # Use LTF swings if available, otherwise use HTF
    entry_swing_high = ltf_swing_high if ltf_swing_high else htf_swing_high
    entry_swing_low = ltf_swing_low if ltf_swing_low else htf_swing_low

    current_zone, price_position_ratio = classify_price_position(current_price, dealing_range)
    if current_zone == 'equilibrium' or price_position_ratio is None:
        logger.info(f"[{symbol}] BLOCKED: price in equilibrium/invalid range ({dealing_range.source})")
        _record_block(trace, "premium_discount", {"reason": "equilibrium_or_invalid", "source": dealing_range.source})
        return None

    price_position = price_position_ratio * 100

    if current_zone == 'premium':
        trade_direction = -1
        zone_type = 'premium'
        signal_type = 'SELL'
        logger.info(f"[{symbol}] Price in PREMIUM zone ({price_position:.1f}%) - looking for SELL")
    elif current_zone == 'discount':
        trade_direction = 1
        zone_type = 'discount'
        signal_type = 'BUY'
        logger.info(f"[{symbol}] Price in DISCOUNT zone ({price_position:.1f}%) - looking for BUY")
    else:
        logger.info(f"[{symbol}] BLOCKED: price in equilibrium zone ({price_position:.1f}%)")
        _record_block(trace, "premium_discount", {"reason": "equilibrium_zone", "position_pct": round(price_position, 2)})
        return None

    # OPTIONAL: Enforce HTF bias alignment for stricter ICT compliance
    if require_htf_bias_alignment:
        htf_bias = get_htf_bias(mtf_analysis.htf.ohlc, mtf_analysis.htf.bos_choch)
        if htf_bias not in (1, -1):
            logger.debug(f"[{symbol}] Skipping: HTF bias neutral (no clear BOS direction)")
            _record_block(trace, "htf_bias", {"reason": "neutral"})
            return None
        if htf_bias != trade_direction:
            logger.debug(
                f"[{symbol}] Skipping: HTF bias {htf_bias} opposes trade_direction {trade_direction}"
            )
            _record_block(trace, "htf_bias", {"reason": "mismatch", "htf_bias": htf_bias, "trade_direction": trade_direction})
            return None
        logger.debug(f"[{symbol}] HTF bias {htf_bias} aligns with trade direction")

    # STRUCTURE CONFIRMATION - Two modes:
    # 1. Counter-trend: Requires structure break in trade direction (e.g., bearish BOS for SELL)
    # 2. Trend-following: Allows trades WITH the trend when HTF bias aligns

    # First, try to find structure confirmation in the trade direction
    # Use extended recency window for backtesting to catch more valid structures
    structure_confirmed, structure_details = has_structure_confirmation(
        mtf_analysis,
        trade_direction,
        recency_window=80  # Extended from default for better coverage
    )

    # Get HTF bias for trend-following mode
    htf_bias = get_htf_bias(mtf_analysis.htf.ohlc, mtf_analysis.htf.bos_choch)

    # Trend-following logic:
    # In a BULLISH trend (htf_bias=1), allow BUY from DISCOUNT zone without requiring
    # new bullish structure, since the trend itself provides confirmation.
    # In a BEARISH trend (htf_bias=-1), allow SELL from PREMIUM zone similarly.
    is_trend_following_setup = False

    if not structure_confirmed and allow_trend_following:
        # Check for WITH-TREND pullback entry
        # BUY in discount during bullish trend, or SELL in premium during bearish trend
        if htf_bias == trade_direction:
            # This is a trend-following setup!
            # E.g., bullish bias (1) + BUY direction (1) from discount zone
            # E.g., bearish bias (-1) + SELL direction (-1) from premium zone
            is_trend_following_setup = True

            # For trend-following, we look for ANY recent structure in the trend direction
            # to use as our reference for OTE calculation
            # Try to find any bullish structure for BUY, any bearish structure for SELL
            _, trend_structure = has_structure_confirmation(
                mtf_analysis,
                htf_bias,  # Use HTF bias direction, not trade direction
                recency_window=100  # Look further back for trend structure
            )

            if trend_structure:
                structure_details = trend_structure
                structure_confirmed = True
                logger.info(f"[{symbol}] TREND-FOLLOWING: {signal_type} with HTF bias={htf_bias}, using existing trend structure")
            else:
                # Even without specific structure details, allow trend-following entry
                structure_confirmed = True
                structure_details = {
                    'type': 'trend_pullback',
                    'bar_index': None,
                    'level': None,
                    'strength': 1,
                    'impulse_high': None,
                    'impulse_low': None
                }
                logger.info(f"[{symbol}] TREND-FOLLOWING: {signal_type} in {zone_type} zone aligned with HTF bias={htf_bias}")

    # EXTREME ZONE ENTRIES: Allow counter-trend entries at market extremes
    # This relaxes structure requirements when price is at very extreme levels (>75% or <25%)
    # With widened premium/discount thresholds (60/40), extreme is now 75/25 (was 85/15)
    # The logic is that at extreme levels, even without perfect structure, the risk:reward
    # of a mean-reversion trade can be favorable if properly sized.
    if not structure_confirmed and allow_extreme_zone_entries:
        if price_position >= 75 or price_position <= 25:
            is_extreme_zone = True
            # Look for ANY structure in the trade direction (counter-trend) with extended window
            _, extreme_structure = has_structure_confirmation(
                mtf_analysis,
                trade_direction,
                recency_window=200  # Look much further back
            )

            if extreme_structure:
                structure_details = extreme_structure
                structure_confirmed = True
                logger.info(f"[{symbol}] EXTREME ZONE ({price_position:.1f}%): {signal_type} using extended structure search")
            else:
                # Even without structure, allow entry at extreme zones
                # This is a high-risk mode for catching major reversals
                structure_confirmed = True
                structure_details = {
                    'type': 'extreme_zone_reversal',
                    'bar_index': None,
                    'level': None,
                    'strength': 1,
                    'impulse_high': htf_swing_high,
                    'impulse_low': htf_swing_low
                }
                logger.info(f"[{symbol}] EXTREME ZONE ({price_position:.1f}%): {signal_type} without structure (USE CAUTION)")

    if not structure_confirmed:
        logger.info(f"[{symbol}] BLOCKED: no structure confirmation (BOS/CHoCH) for {signal_type} in MTF recency window")
        _record_block(trace, "structure_confirmation", {"reason": "missing"})
        return None

    structure_type = structure_details.get('type', 'unknown') if structure_details else 'unknown'
    structure_bar_index = structure_details.get('bar_index') if structure_details else None

    if is_trend_following_setup:
        logger.info(f"[{symbol}] Setup type: TREND-FOLLOWING pullback ({signal_type})")
    else:
        logger.info(f"[{symbol}] Structure confirmed: {structure_type.upper()} for {signal_type}")

    displacement_present = True
    displacement_score = 0.0
    atr = None
    disp_start_idx = None
    disp_end_idx = None
    if DISPLACEMENT.min_score > 0:
        disp_start_idx, disp_end_idx = _resolve_displacement_indices(
            mtf_analysis.mtf.ohlc,
            ltf_ohlc,
            structure_bar_index,
        )
        atr_window = ltf_ohlc.iloc[:disp_end_idx + 1] if isinstance(disp_end_idx, int) else ltf_ohlc
        atr = _calculate_atr(atr_window, period=14) if atr_window is not None else None
        displacement_score, displacement_details = score_displacement(
            ltf_ohlc,
            disp_start_idx,
            disp_end_idx,
            trade_direction,
            atr=atr,
            fvg=mtf_analysis.ltf.fvg,
        )
        displacement_present = displacement_score >= DISPLACEMENT.min_score
        if not displacement_present:
            reason = displacement_details.get("reason") if isinstance(displacement_details, dict) else None
            if reason == "missing_fvg":
                logger.info(f"[{symbol}] BLOCKED: No FVG created during displacement")
            logger.info(
                f"[{symbol}] BLOCKED: Displacement score {displacement_score:.2f} < {DISPLACEMENT.min_score}"
            )
            _record_block(
                trace,
                "displacement",
                {"reason": reason or "low_score", "score": round(displacement_score, 3), "min_score": DISPLACEMENT.min_score},
            )
            return None

    # ICT-CORRECT OTE: Use the impulse leg that created the structure break
    impulse_high = structure_details.get('impulse_high') if structure_details else None
    impulse_low = structure_details.get('impulse_low') if structure_details else None

    # Use impulse leg for OTE if available, otherwise fall back to HTF range
    ote_swing_high = impulse_high if impulse_high is not None else htf_swing_high
    ote_swing_low = impulse_low if impulse_low is not None else htf_swing_low

    # Check if price is in OTE zone for enhanced entry quality
    in_ote_zone = False
    if ote_swing_high is not None and ote_swing_low is not None and ote_swing_high > ote_swing_low:
        in_ote_zone = is_price_in_ote(current_price, ote_swing_high, ote_swing_low, trade_direction)
        if in_ote_zone:
            logger.debug(f"[{symbol}] Price in OTE zone (62-79% retracement of impulse leg)")

    # Detect IDM (Inducement) points between structure breaks
    # IDM is the internal swing that gets swept before trend continuation
    idm_df = None
    idm_swept = False
    idm_detected = False
    idm_level = None
    from config import IDM as IDM_CONFIG
    # Use runtime overrides if provided, otherwise fall back to config
    _require_idm_sweep = require_idm_sweep if require_idm_sweep is not None else IDM_CONFIG.require_idm_sweep
    _require_entry_after_sweep = require_entry_after_sweep if require_entry_after_sweep is not None else IDM_CONFIG.require_entry_after_sweep
    _require_entry_after_displacement = require_entry_after_displacement if require_entry_after_displacement is not None else IDM_CONFIG.require_entry_after_displacement
    if IDM_CONFIG.enabled:
        idm_df = idm_detector.detect_idm(
            ltf_ohlc,
            mtf_analysis.ltf.swing_hl,
            mtf_analysis.ltf.bos_choch,
        )
        if idm_df is not None and not idm_df.empty:
            current_bar_index = ltf_ohlc.index[-1] if ltf_ohlc is not None and not ltf_ohlc.empty else None
            idm_df = idm_detector.check_idm_swept(
                ltf_ohlc,
                idm_df,
                current_bar_index=current_bar_index,
            )
            idm_count = (idm_df['IDM'] != 0).sum()
            idm_detected = idm_count > 0
            swept_count = idm_df['IDMSwept'].sum()
            if idm_count > 0:
                logger.debug(f"[{symbol}] IDM detection: {idm_count} points, {swept_count} swept")
            # Check if relevant IDM was swept for this trade direction
            relevant_idm = idm_detector.get_active_idm(
                idm_df, trade_direction, current_price, atr=atr
            )
            if relevant_idm is not None and relevant_idm.swept:
                idm_swept = True
                idm_level = relevant_idm
                logger.debug(
                    f"[{symbol}] IDM sweep confirmed: {relevant_idm.idm_type.value} "
                    f"at {relevant_idm.price:.5f}"
                )

    # Optional IDM gate: block entries without IDM sweep if required
    if _require_idm_sweep and not idm_swept:
        logger.info(f"[{symbol}] BLOCKED: No IDM sweep detected (require_idm_sweep=True)")
        _record_block(trace, "idm_sweep", {"reason": "required_missing"})
        return None

    order_blocks_for_entry = _get_scored_order_blocks(
        ltf_ohlc,
        mtf_analysis.ltf.swing_hl,
        trade_direction,
        disp_start_idx,
        current_price,
        atr,
        mtf_analysis.ltf.order_blocks,
        structure_bar_index,
    )
    fvgs_for_entry = _get_scored_fvgs(
        ltf_ohlc,
        trade_direction,
        current_price,
        atr,
        mtf_analysis.ltf.fvg,
    )

    # Find entry zone on LTF
    # IMPORTANT: Use HTF swings for zone validation (same as used to determine zone_type)
    # Previously used entry_swing_high/low (LTF) which caused zone mismatch

    # SMC: Get minimum entry bar from IDM sweep (entry zones must form AFTER sweep)
    min_entry_bar = None
    if _require_entry_after_sweep and idm_level is not None:
        min_entry_bar = idm_detector.get_minimum_entry_bar(idm_level)
        if min_entry_bar is not None:
            logger.debug(f"[{symbol}] SMC: Entry zones must form after bar {min_entry_bar} (IDM sweep)")

    entry_zone = find_entry_zone(
        current_price,
        order_blocks_for_entry,
        fvgs_for_entry,
        zone_type,
        htf_swing_high,  # Use HTF for zone check consistency
        htf_swing_low,   # Use HTF for zone check consistency
        trade_direction,
        ohlc=ltf_ohlc,
        max_touches=6,  # Increased from 2 - allow zones with more touches in live trading
        check_mitigation=not skip_mitigation_check,  # Skip for backtesting to avoid look-ahead bias
        structure_bar_index=structure_bar_index,
        allow_near_zone=allow_near_zone,  # Respect caller-configured entry style
        min_entry_bar_index=min_entry_bar,  # SMC: only zones formed after IDM sweep
    )

    if entry_zone is None:
        ob_count = len(order_blocks_for_entry) if order_blocks_for_entry is not None else 0
        fvg_count = len(fvgs_for_entry) if fvgs_for_entry is not None else 0
        logger.info(f"[{symbol}] BLOCKED: no valid entry zone. OBs={ob_count}, FVGs={fvg_count}.")
        _record_block(trace, "entry_zone", {"reason": "no_zone", "ob_count": ob_count, "fvg_count": fvg_count})
        return None

    refinement_info = {"refined": False, "timeframe": None}
    refined_ohlc = None
    entry_zone, refined_ohlc, refinement_info = _refine_entry_zone(
        symbol=symbol,
        trade_direction=trade_direction,
        zone_type=zone_type,
        swing_high=htf_swing_high,
        swing_low=htf_swing_low,
        entry_zone=entry_zone,
        allow_near_zone=allow_near_zone,
        skip_mitigation_check=skip_mitigation_check,
    )

    # Validate entry zone structure
    if entry_zone['top'] <= entry_zone['bottom']:
        logger.debug(f"[{symbol}] Skipping: malformed entry zone (top <= bottom)")
        _record_block(trace, "entry_zone", {"reason": "malformed"})
        return None

    # Calculate confluence with timeframe awareness
    confluence_score, confluence_factors = calculate_confluence(
        mtf_analysis,
        trade_direction,
        current_price,
        ote_swing_high,
        ote_swing_low,
        structure_confirmed=True,
        structure_details=structure_details,
        order_blocks=order_blocks_for_entry,
        fvgs=fvgs_for_entry,
        idm_df=idm_df,
        atr=atr,
    )

    if confluence_score < min_confluence:
        logger.info(f"[{symbol}] BLOCKED: low confluence ({confluence_score}/{min_confluence}). Factors: {confluence_factors}")
        _record_block(
            trace,
            "confluence",
            {"score": confluence_score, "min_confluence": min_confluence, "factors": confluence_factors},
        )
        return None

    # Enforce strict SMC sequence if required
    has_liquidity_sweep = any("Liquidity sweep" in f for f in confluence_factors)
    if require_liquidity_sweep and not has_liquidity_sweep:
        logger.debug(f"[{symbol}] Skipping: no liquidity sweep (require_liquidity_sweep=True)")
        _record_block(trace, "liquidity_sweep", {"reason": "required_missing"})
        return None

    # Use optimal entry price from entry zone
    entry_price = entry_zone.get('entry_price', (entry_zone['top'] + entry_zone['bottom']) / 2)

    entry_range = resolve_dealing_range(
        htf_ohlc=mtf_analysis.htf.ohlc,
        htf_swing_hl=mtf_analysis.htf.swing_hl,
        ltf_ohlc=mtf_analysis.ltf.ohlc,
        ltf_swing_hl=mtf_analysis.ltf.swing_hl,
        structure_details=structure_details,
    )
    if entry_range is None:
        entry_range = dealing_range

    entry_valid, entry_position_ratio = validate_price_in_zone(entry_price, zone_type, entry_range)
    if not entry_valid and entry_range.source == "structure_impulse":
        fallback_range = resolve_dealing_range(
            htf_ohlc=mtf_analysis.htf.ohlc,
            htf_swing_hl=mtf_analysis.htf.swing_hl,
            ltf_ohlc=mtf_analysis.ltf.ohlc,
            ltf_swing_hl=mtf_analysis.ltf.swing_hl,
            structure_details=None,
        )
        if fallback_range is not None:
            fallback_valid, fallback_ratio = validate_price_in_zone(
                entry_price, zone_type, fallback_range
            )
            if fallback_valid:
                logger.debug(
                    f"[{symbol}] Entry price in {zone_type} zone using fallback range "
                    f"({fallback_range.source})"
                )
                entry_valid = True
                entry_position_ratio = fallback_ratio
                entry_range = fallback_range

    if not entry_valid:
        position_pct = entry_position_ratio * 100 if entry_position_ratio is not None else None
        if position_pct is None:
            logger.info(f"[{symbol}] BLOCKED: entry price not in {zone_type} zone ({entry_range.source})")
        else:
            logger.info(
                f"[{symbol}] BLOCKED: entry price not in {zone_type} zone "
                f"({position_pct:.1f}%, {entry_range.source})"
            )
        _record_block(
            trace,
            "entry_zone",
            {"reason": "entry_not_in_zone", "zone_type": zone_type, "position_pct": position_pct, "source": entry_range.source},
        )
        return None

    entry_ohlc = refined_ohlc if refined_ohlc is not None else ltf_ohlc

    # Calculate stop loss with improved buffer
    try:
        stop_loss = calculate_sl(entry_zone, trade_direction, entry_ohlc)
    except ValueError as e:
        logger.debug(f"[{symbol}] Skipping: SL calculation failed - {e}")
        _record_block(trace, "stop_loss", {"reason": "calc_failed", "error": str(e)})
        return None

    # Find opposing zones for TP targets
    # Pass current_bar_index to avoid look-ahead bias in backtesting
    current_bar_index = ltf_ohlc.index[-1] if ltf_ohlc is not None and not ltf_ohlc.empty else None
    opposing_zones = find_opposing_zones(
        entry_price,
        trade_direction,
        mtf_analysis.ltf.order_blocks,
        mtf_analysis.ltf.fvg,
        ltf_ohlc,
        current_bar_index=current_bar_index
    )

    # Calculate TP levels with opposing zones as targets
    # Returns (tp1, tp2, tp3, tp1_source, tp2_source, tp3_source) for 3-tier partial TP system
    fixed_rr_applied = False
    try:
        tp1, tp2, tp3, tp1_source, tp2_source, tp3_source = calculate_tp(
            entry_price,
            mtf_analysis.ltf.swing_hl,
            mtf_analysis.ltf.liquidity,
            trade_direction,
            mtf_analysis.ltf.ohlc,
            opposing_zones=opposing_zones,
            tp_mode=tp_mode
        )
    except ValueError as e:
        logger.debug(f"[{symbol}] Skipping: TP calculation failed - {e}")
        _record_block(trace, "take_profit", {"reason": "calc_failed", "error": str(e)})
        return None

    if FORCE_FIXED_RR:
        fixed_tp1 = _calculate_fixed_tp(entry_price, stop_loss, trade_direction, FIXED_RR_RATIO)
        if fixed_tp1 is not None:
            tp1 = fixed_tp1
            tp1_source = "fixed_rr"
            tp1, tp2, tp3, tp2_adjusted, tp3_adjusted = _ensure_tp_order(
                entry_price,
                stop_loss,
                trade_direction,
                tp1,
                tp2,
                tp3,
            )
            if tp2_adjusted:
                tp2_source = "fixed_rr_extension"
            if tp3_adjusted:
                tp3_source = "fixed_rr_extension"
            fixed_rr_applied = True

    try:
        entry_exec = apply_execution_model(entry_price, trade_direction, ohlc=entry_ohlc, symbol=symbol)
        sl_exec = apply_execution_model(stop_loss, -trade_direction, ohlc=entry_ohlc, symbol=symbol)
    except ValueError as e:
        logger.debug(f"[{symbol}] Execution model skipped - {e}")
        entry_exec = entry_price
        sl_exec = stop_loss

    position_size = calculate_position_size(
        account_balance,
        risk_percent,
        entry_price,
        stop_loss,
        pip_value,
        pip_size,
        symbol=symbol
    )

    if position_size <= 0:
        logger.debug(f"[{symbol}] Skipping: position size <= 0 (untradeable)")
        _record_block(trace, "position_size", {"reason": "untradeable"})
        return None

    if fixed_rr_applied:
        rr_ratio = FIXED_RR_RATIO
    else:
        rr_ratio = adjust_rr_for_commission(
            entry_exec,
            sl_exec,
            tp1,
            position_size,
            pip_value,
            pip_size,
        )

        if not meets_min_rr(rr_ratio, min_rr):
            logger.info(f"[{symbol}] BLOCKED: RR too low ({rr_ratio:.2f} < {min_rr})")
            _record_block(trace, "risk_reward", {"rr": round(rr_ratio, 3), "min_rr": min_rr})
            return None

    allowed, risk_details = _RISK_GUARD.check(symbol)
    if not allowed:
        logger.info(f"[{symbol}] BLOCKED: risk limits ({risk_details.get('reason')})")
        _record_block(trace, "risk_limits", risk_details)
        return None

    # --- 3-Tier Partial Take Profit Configuration ---
    # Compute fractions and per-leg position sizes if partial TP is enabled
    meta = get_instrument_meta(symbol)
    min_lot = meta.min_lot if meta else 0.01

    def _round_lot_size(size: float) -> float:
        return round_lot(symbol, size, round_down=True) if meta else round(size, 2)

    # For 3-tier system, need at least 3x min_lot
    if ENABLE_PARTIAL_TP and position_size >= min_lot * 3:
        tp1_fraction = PARTIAL_TP1_FRACTION
        tp2_fraction = PARTIAL_TP2_FRACTION
        tp3_fraction = PARTIAL_TP3_FRACTION
        # Normalize to ensure they sum to 1.0
        total_fraction = tp1_fraction + tp2_fraction + tp3_fraction
        if total_fraction > 0:
            tp1_fraction = tp1_fraction / total_fraction
            tp2_fraction = tp2_fraction / total_fraction
            tp3_fraction = tp3_fraction / total_fraction
        # Pre-compute lot sizes for each TP level
        tp1_position_size = _round_lot_size(position_size * tp1_fraction)
        tp2_position_size = _round_lot_size(position_size * tp2_fraction)
        tp3_position_size = position_size - tp1_position_size - tp2_position_size
        if meta is None:
            tp3_position_size = round(tp3_position_size, 2)

        # Check if all three legs have minimum lot size
        if tp1_position_size >= min_lot and tp2_position_size >= min_lot and tp3_position_size >= min_lot:
            tp1_fraction = tp1_position_size / position_size
            tp2_fraction = tp2_position_size / position_size
            tp3_fraction = tp3_position_size / position_size
            move_sl_to_be = True
            trail_sl_after_tp2 = True
        elif tp1_position_size >= min_lot and (tp2_position_size + tp3_position_size) >= min_lot:
            # Fall back to 2-tier if position too small for 3-tier
            tp2_position_size = position_size - tp1_position_size
            tp3_position_size = 0.0
            tp3_fraction = 0.0
            tp1_fraction = tp1_position_size / position_size
            tp2_fraction = tp2_position_size / position_size
            move_sl_to_be = True
            trail_sl_after_tp2 = False
        else:
            # Position too small for partial TP, fall back to full position at TP1
            tp1_fraction = 1.0
            tp2_fraction = 0.0
            tp3_fraction = 0.0
            tp1_position_size = position_size
            tp2_position_size = 0.0
            tp3_position_size = 0.0
            move_sl_to_be = False
            trail_sl_after_tp2 = False
    elif ENABLE_PARTIAL_TP and position_size >= min_lot * 2:
        # Fall back to 2-tier if position large enough for 2 but not 3 tiers
        tp1_fraction = 0.5
        tp2_fraction = 0.5
        tp3_fraction = 0.0
        tp1_position_size = _round_lot_size(position_size * tp1_fraction)
        tp2_position_size = position_size - tp1_position_size
        tp3_position_size = 0.0
        if tp1_position_size >= min_lot and tp2_position_size >= min_lot:
            tp1_fraction = tp1_position_size / position_size
            tp2_fraction = tp2_position_size / position_size
            move_sl_to_be = True
        else:
            tp1_fraction = 1.0
            tp2_fraction = 0.0
            tp1_position_size = position_size
            tp2_position_size = 0.0
            move_sl_to_be = False
        trail_sl_after_tp2 = False
    else:
        # Legacy behavior or position too small: full position closes at TP1
        tp1_fraction = 1.0
        tp2_fraction = 0.0
        tp3_fraction = 0.0
        tp1_position_size = None
        tp2_position_size = None
        tp3_position_size = None
        move_sl_to_be = False
        trail_sl_after_tp2 = False

    # Build confluence factors with additional context
    enhanced_factors = confluence_factors.copy()
    if entry_zone.get('is_fresh'):
        enhanced_factors.append("Fresh zone (first touch)")
    if entry_zone.get('zone_source') == 'order_block':
        enhanced_factors.append("Entry at Order Block")
    elif entry_zone.get('zone_source') == 'fvg':
        enhanced_factors.append("Entry at FVG")
    elif entry_zone.get('zone_source') == 'inverse_fvg':
        enhanced_factors.append("Entry at Inverse FVG")

    zone_id = entry_zone.get('zone_id')
    zone_ohlc = entry_ohlc if entry_ohlc is not None else ltf_ohlc
    if zone_id and zone_ohlc is not None and not zone_ohlc.empty:
        _ZONE_REGISTRY.mark_signaled(zone_id, zone_ohlc.index[-1])

    metadata, notes = _build_signal_context(
        zone_type=zone_type,
        price_position_pct=price_position,
        dealing_range_source=dealing_range.source if dealing_range else None,
        entry_range_source=entry_range.source if entry_range else None,
        entry_zone=entry_zone,
        entry_price=entry_price,
        structure_type=structure_type,
        structure_bar_index=structure_bar_index,
        displacement_score=displacement_score,
        in_ote_zone=in_ote_zone,
        is_trend_following=is_trend_following_setup,
        has_liquidity_sweep=has_liquidity_sweep,
        htf_bias=htf_bias,
    )
    trade_style = _resolve_trade_style(trading_mode, is_trend_following_setup)
    if refinement_info.get("refined"):
        metadata["entry_refinement"] = refinement_info
        notes.append(f"Entry refined to {refinement_info.get('timeframe')}")
    metadata["trade_style"] = trade_style

    idm_type = None
    idm_price = None
    idm_distance_atr = None
    bars_since_idm_sweep = None
    if idm_level is not None:
        idm_type = idm_level.idm_type.value if idm_level.idm_type else None
        idm_price = idm_level.price
        if atr is not None and atr > 0:
            idm_distance_atr = abs(entry_price - idm_level.price) / atr
        current_idm_bar = None
        if entry_ohlc is not None and not entry_ohlc.empty:
            current_idm_bar = entry_ohlc.index[-1]
        elif ltf_ohlc is not None and not ltf_ohlc.empty:
            current_idm_bar = ltf_ohlc.index[-1]
        if current_idm_bar is not None and idm_level.sweep_bar_index is not None:
            try:
                bars_since_idm_sweep = int(current_idm_bar) - int(idm_level.sweep_bar_index)
            except (TypeError, ValueError):
                bars_since_idm_sweep = None

    # Capture feature snapshot for ML/analytics
    feature_snapshot = capture_signal_features(
        symbol=symbol,
        signal_type=signal_type,
        entry_price=entry_price,
        stop_loss=stop_loss,
        tp1=tp1,
        tp2=tp2,
        tp3=tp3,
        risk_reward=rr_ratio,
        position_size=position_size,
        zone_type=zone_type,
        zone_source=entry_zone.get('zone_source'),
        zone_id=entry_zone.get('zone_id'),
        zone_top=entry_zone.get('top'),
        zone_bottom=entry_zone.get('bottom'),
        zone_touches=entry_zone.get('touches'),
        zone_is_fresh=entry_zone.get('is_fresh'),
        zone_invalidation=entry_zone.get('invalidation'),
        price_position_pct=price_position,
        dealing_range_source=dealing_range.source if dealing_range else None,
        current_session=get_current_session(),
        htf_bias=htf_bias,
        structure_type=structure_type,
        structure_bar_index=structure_bar_index if isinstance(structure_bar_index, int) else None,
        impulse_high=structure_details.get('impulse_high') if structure_details else None,
        impulse_low=structure_details.get('impulse_low') if structure_details else None,
        displacement_score=displacement_score,
        in_ote_zone=in_ote_zone,
        confluence_score=confluence_score,
        confluence_factors=enhanced_factors,
        has_liquidity_sweep=has_liquidity_sweep,
        idm_detected=idm_detected,
        idm_swept=idm_swept,
        idm_type=idm_type,
        idm_price=idm_price,
        idm_distance_atr=idm_distance_atr,
        bars_since_idm_sweep=bars_since_idm_sweep,
        is_trend_following=is_trend_following_setup,
        tp1_source=tp1_source,
        tp2_source=tp2_source,
        tp3_source=tp3_source,
        tp_mode=tp_mode.value if tp_mode else None,
        gate_results=trace.gates if trace else None,
        metadata=metadata,
    )

    signal = Signal(
        signal_type=signal_type,
        symbol=symbol,
        entry_zone=(entry_zone['top'], entry_zone['bottom']),
        stop_loss=stop_loss,
        tp1=tp1,
        tp2=tp2,
        risk_reward=rr_ratio,
        position_size=position_size,
        confluence_score=confluence_score,
        confluence_factors=enhanced_factors,
        timestamp=datetime.now(timezone.utc),
        using_default_balance=using_default_balance,
        account_balance_used=account_balance,
        # 3-Tier Partial TP fields
        tp3=tp3,
        tp1_fraction=tp1_fraction,
        tp2_fraction=tp2_fraction,
        tp3_fraction=tp3_fraction,
        tp1_position_size=tp1_position_size,
        tp2_position_size=tp2_position_size,
        tp3_position_size=tp3_position_size,
        move_sl_to_be_on_tp1=move_sl_to_be,
        trail_sl_after_tp2=trail_sl_after_tp2,
        tp1_source=tp1_source,
        tp2_source=tp2_source,
        tp3_source=tp3_source,
        entry_price=entry_price,
        notes=notes,
        metadata=metadata,
        trade_style=trade_style,
        # Outcome tracking fields
        outcome=SignalOutcome.PENDING,
        feature_snapshot=feature_snapshot,
    )

    # ML scoring (US-012)
    if ML_SCORING.enabled and is_scorer_ready():
        ml_score = score_signal(signal)
        signal.ml_score = ml_score
        if ml_score is not None:
            logger.info(f"ML score for {symbol}: {ml_score:.3f}")
            if ml_score < ML_SCORING.min_score:
                if ML_SCORING.filter_mode == MLFilterMode.BLOCK:
                    _record_block(trace, "ml_score", {
                        "score": ml_score,
                        "min_score": ML_SCORING.min_score,
                        "reason": "ML score below threshold"
                    })
                    return None
                elif ML_SCORING.filter_mode == MLFilterMode.WARN:
                    signal.notes.append(f"Low ML score: {ml_score:.2f}")

    _record_success(trace, {"signal_type": signal_type, "rr": round(rr_ratio, 3)})
    return signal


def generate_signal(
    symbol: str,
    trading_mode: TradingMode,
    account_balance: float,
    risk_percent: float = 1.0,
    min_confluence: int = 3,
    min_rr: float = SMC_MIN_RR_RATIO,
    pip_value: Optional[float] = None,
    pip_size: Optional[float] = None,
    using_default_balance: bool = False,
    require_high_probability_session: bool = False,
    require_liquidity_sweep: bool = False,
    require_htf_bias_alignment: bool = False,
    allow_trend_following: bool = True,
    tp_mode: TPMode = DEFAULT_TP_MODE,
    allow_near_zone: bool = True
) -> Optional[Tuple[Signal, MTFAnalysis]]:
    """
    Generate a trading signal by combining all SMC components.

    Signal Generation Flow:
    1. Fetch and validate data across all timeframes
    2. Determine HTF dealing range (premium/discount zones from HTF swings)
    3. Determine trade direction based on current price position in HTF range
    4. Find entry zone on LTF (Order Block or FVG)
    5. Calculate confluence score from multiple factors
    6. Calculate risk management levels (SL, TP1, TP2)
    7. Validate minimum RR and position size

    Args:
        symbol: Trading symbol (e.g., 'XAUUSD')
        trading_mode: Trading mode (swing, intraday, scalping)
        account_balance: Account balance for position sizing
        risk_percent: Risk percentage per trade (0.5-2.0)
        min_confluence: Minimum confluence score required (default 3/5)
        min_rr: Minimum risk:reward ratio required (default 2.0)
        pip_value: Pip value for position size calculation
        pip_size: Pip size for position size calculation
        using_default_balance: Flag indicating if account_balance is a default value
        require_high_probability_session: If True, only generate signals during
            London/New York sessions (higher institutional activity)
        require_liquidity_sweep: If True, enforce strict ICT SMC sequence by
            requiring a liquidity sweep before entry. Sweeps are normally optional
            confluence; this flag makes them mandatory.
        require_htf_bias_alignment: If True, enforce that trade direction must
            align with HTF bias (BOS direction). This prevents counter-trend trades
            where price is in premium/discount but HTF structure suggests otherwise.
            Stricter ICT compliance but may reduce signal frequency.
        allow_near_zone: If True, allow entries when price is NEAR a zone (within buffer
            distance) rather than exactly inside it. Useful for limit-style entries.

    Returns:
        Tuple of (Signal, MTFAnalysis) if valid setup found, None otherwise.
        Returns MTFAnalysis to avoid redundant API calls for chart generation.
    """
    trace = _init_trace(symbol, trading_mode)

    # Check market session if required
    if require_high_probability_session:
        if not is_high_probability_session():
            current_session = get_current_session()
            logger.debug(f"[{symbol}] Skipping: not in high-probability session (current: {current_session})")
            _record_block(trace, "session", {"reason": "low_probability", "session": current_session})
            return None

    # Prefer dynamic pip config from MT5 broker over hardcoded values
    if pip_value is None or pip_size is None:
        dynamic_pip_value, dynamic_pip_size = get_dynamic_pip_config(symbol)
        if dynamic_pip_value is not None and dynamic_pip_size is not None:
            pip_value = dynamic_pip_value
            pip_size = dynamic_pip_size
            logger.debug(f"[{symbol}] Using dynamic pip config from broker: value={pip_value}, size={pip_size}")
        else:
            if pip_value is None:
                pip_value = get_pip_value(symbol)
            if pip_size is None:
                pip_size = get_pip_size(symbol)
            if pip_value is not None and pip_size is not None:
                logger.debug(f"[{symbol}] Using static pip config (MT5 lookup failed): value={pip_value}, size={pip_size}")

    # Validate pip inputs
    if pip_value is None or pip_size is None or pip_value <= 0 or pip_size <= 0:
        logger.debug(f"[{symbol}] Skipping: invalid pip config (pip_value={pip_value}, pip_size={pip_size})")
        _record_block(trace, "pip_config", {"reason": "invalid", "pip_value": pip_value, "pip_size": pip_size})
        return None

    # Fetch MTF analysis from MT5
    mtf_analysis = analyze_mtf(symbol, trading_mode)
    if mtf_analysis is None:
        logger.debug(f"[{symbol}] Skipping: MTF analysis failed or no data")
        _record_block(trace, "mtf_analysis", {"reason": "no_data"})
        return None

    # Use the core signal generation function
    signal = generate_signal_from_analysis(
        symbol=symbol,
        trading_mode=trading_mode,
        account_balance=account_balance,
        mtf_analysis=mtf_analysis,
        risk_percent=risk_percent,
        min_confluence=min_confluence,
        min_rr=min_rr,
        pip_value=pip_value,
        pip_size=pip_size,
        using_default_balance=using_default_balance,
        require_liquidity_sweep=require_liquidity_sweep,
        require_htf_bias_alignment=require_htf_bias_alignment,
        skip_freshness_check=False,
        allow_trend_following=allow_trend_following,
        allow_near_zone=allow_near_zone,
        tp_mode=tp_mode
    )

    if signal is None:
        return None

    return (signal, mtf_analysis)


def generate_signal_with_strategy_comparison(
    symbol: str,
    trading_mode: TradingMode,
    account_balance: float,
    risk_percent: float = 1.0,
    min_confluence: int = 3,
    min_rr: float = SMC_MIN_RR_RATIO,
    pip_value: Optional[float] = None,
    pip_size: Optional[float] = None,
    using_default_balance: bool = False,
    require_liquidity_sweep: bool = False,
    require_htf_bias_alignment: bool = False,
    allow_trend_following: bool = True,
    tp_mode: TPMode = DEFAULT_TP_MODE,
    allow_near_zone: bool = True,
    strategies: Optional[List[EntryStrategy]] = None,
    min_quality_score: float = 0.5
) -> Optional[Tuple[Signal, MTFAnalysis, Dict[EntryStrategy, Optional[ScoredEntryZone]], str]]:
    """
    Generate a trading signal with multi-strategy entry zone comparison.
    
    This function runs all specified entry strategies and returns:
    1. The best signal (using highest quality entry)
    2. The MTF analysis data
    3. Comparison of all strategy results
    4. A formatted comparison message for Telegram
    
    This enables A/B testing of different entry zone strategies in real-time.
    
    Args:
        symbol: Trading symbol
        trading_mode: Trading mode
        account_balance: Account balance for position sizing
        risk_percent: Risk percentage per trade
        min_confluence: Minimum confluence score required
        min_rr: Minimum risk:reward ratio
        pip_value: Pip value for position sizing
        pip_size: Pip size for calculations
        using_default_balance: Flag for default balance warning
        require_liquidity_sweep: Require liquidity sweep for entry
        require_htf_bias_alignment: Require HTF bias alignment
        allow_trend_following: Allow trend-following entries
        tp_mode: Take profit calculation mode
        allow_near_zone: Allow entries near zones (not just inside)
        strategies: List of strategies to evaluate (default: all)
        min_quality_score: Minimum quality score for valid entries
    
    Returns:
        Tuple of (Signal, MTFAnalysis, strategy_results, comparison_message) or None
    """
    trace = _init_trace(symbol, trading_mode)

    if strategies is None:
        strategies = list(EntryStrategy)
    
    # Check market session if needed
    if not is_high_probability_session():
        current_session = get_current_session()
        logger.debug(f"[{symbol}] Info: not in high-probability session (current: {current_session})")
    
    # Get pip configuration
    if pip_value is None or pip_size is None:
        dynamic_pip_value, dynamic_pip_size = get_dynamic_pip_config(symbol)
        if dynamic_pip_value is not None and dynamic_pip_size is not None:
            pip_value = dynamic_pip_value
            pip_size = dynamic_pip_size
        else:
            if pip_value is None:
                pip_value = get_pip_value(symbol)
            if pip_size is None:
                pip_size = get_pip_size(symbol)
    
    if pip_value is None or pip_size is None or pip_value <= 0 or pip_size <= 0:
        logger.debug(f"[{symbol}] Skipping: invalid pip config")
        _record_block(trace, "pip_config", {"reason": "invalid", "pip_value": pip_value, "pip_size": pip_size})
        return None
    
    # Fetch MTF analysis
    mtf_analysis = analyze_mtf(symbol, trading_mode)
    if mtf_analysis is None:
        logger.debug(f"[{symbol}] Skipping: MTF analysis failed")
        _record_block(trace, "mtf_analysis", {"reason": "no_data"})
        return None
    
    ltf_ohlc = mtf_analysis.ltf.ohlc
    if ltf_ohlc.empty:
        logger.debug(f"[{symbol}] Skipping: empty LTF OHLC")
        _record_block(trace, "input", {"reason": "empty_ltf_ohlc"})
        return None
    
    # Validate data freshness
    timeframes = get_timeframes(trading_mode)
    ltf_timeframe = timeframes.get("ltf", "M15")
    is_valid, quality_warnings = validate_ohlc_quality(ltf_ohlc, ltf_timeframe)
    if not is_valid:
        logger.info(f"[{symbol}] Skipping: data quality issue")
        _record_block(trace, "data_quality", {"reason": "data_quality", "warning": quality_warnings[:1] if quality_warnings else []})
        return None
    
    # Get current price
    last_close = ltf_ohlc['close'].iloc[-1]
    if pd.isna(last_close):
        _record_block(trace, "input", {"reason": "last_close_nan"})
        return None
    current_price = float(last_close)
    
    dealing_range = resolve_dealing_range(
        htf_ohlc=mtf_analysis.htf.ohlc,
        htf_swing_hl=mtf_analysis.htf.swing_hl,
        ltf_ohlc=mtf_analysis.ltf.ohlc,
        ltf_swing_hl=mtf_analysis.ltf.swing_hl,
        structure_details=None,
    )

    if dealing_range is None:
        logger.info(f"[{symbol}] BLOCKED: no valid swing range")
        _record_block(trace, "dealing_range", {"reason": "no_valid_range"})
        return None

    htf_swing_high = dealing_range.range_high
    htf_swing_low = dealing_range.range_low

    current_zone, price_position_ratio = classify_price_position(current_price, dealing_range)
    price_position = price_position_ratio * 100 if price_position_ratio is not None else None
    
    if current_zone == 'premium':
        trade_direction = -1
        zone_type = 'premium'
        signal_type = 'SELL'
    elif current_zone == 'discount':
        trade_direction = 1
        zone_type = 'discount'
        signal_type = 'BUY'
    else:
        _record_block(trace, "premium_discount", {"reason": "equilibrium_zone"})
        return None
    
    # Structure confirmation
    structure_confirmed, structure_details = has_structure_confirmation(
        mtf_analysis, trade_direction, recency_window=80
    )
    
    htf_bias = get_htf_bias(mtf_analysis.htf.ohlc, mtf_analysis.htf.bos_choch)

    if require_htf_bias_alignment:
        if htf_bias not in (1, -1):
            logger.debug(f"[{symbol}] Skipping: HTF bias neutral (no clear BOS direction)")
            _record_block(trace, "htf_bias", {"reason": "neutral"})
            return None
        if htf_bias != trade_direction:
            logger.debug(
                f"[{symbol}] Skipping: HTF bias {htf_bias} opposes trade_direction {trade_direction}"
            )
            _record_block(trace, "htf_bias", {"reason": "mismatch", "htf_bias": htf_bias, "trade_direction": trade_direction})
            return None
    
    is_trend_following_setup = False
    if not structure_confirmed and allow_trend_following:
        if htf_bias == trade_direction:
            _, trend_structure = has_structure_confirmation(
                mtf_analysis, htf_bias, recency_window=100
            )
            if trend_structure:
                structure_details = trend_structure
                structure_confirmed = True
                is_trend_following_setup = True
            else:
                structure_confirmed = True
                structure_details = {
                    'type': 'trend_pullback', 'bar_index': None,
                    'level': None, 'strength': 1,
                    'impulse_high': None, 'impulse_low': None
                }
                is_trend_following_setup = True
    
    if not structure_confirmed:
        logger.info(f"[{symbol}] BLOCKED: no structure confirmation")
        _record_block(trace, "structure_confirmation", {"reason": "missing"})
        return None

    displacement_present = True
    displacement_score = 0.0
    disp_start_idx = None
    disp_end_idx = None
    atr = None
    if DISPLACEMENT.min_score > 0:
        disp_start_idx, disp_end_idx = _resolve_displacement_indices(
            mtf_analysis.mtf.ohlc,
            ltf_ohlc,
            structure_details.get('bar_index') if structure_details else None,
        )
        atr_window = ltf_ohlc.iloc[:disp_end_idx + 1] if isinstance(disp_end_idx, int) else ltf_ohlc
        atr = _calculate_atr(atr_window, period=14) if atr_window is not None else None
        displacement_score, displacement_details = score_displacement(
            ltf_ohlc,
            disp_start_idx,
            disp_end_idx,
            trade_direction,
            atr=atr,
            fvg=mtf_analysis.ltf.fvg,
        )
        displacement_present = displacement_score >= DISPLACEMENT.min_score
        if not displacement_present:
            reason = displacement_details.get("reason") if isinstance(displacement_details, dict) else None
            if reason == "missing_fvg":
                logger.info(f"[{symbol}] BLOCKED: No FVG created during displacement")
            logger.info(
                f"[{symbol}] BLOCKED: Displacement score {displacement_score:.2f} < {DISPLACEMENT.min_score}"
            )
            _record_block(
                trace,
                "displacement",
                {"reason": reason or "low_score", "score": round(displacement_score, 3), "min_score": DISPLACEMENT.min_score},
            )
            return None
    
    # Extract impulse leg for OTE
    impulse_high = structure_details.get('impulse_high') if structure_details else None
    impulse_low = structure_details.get('impulse_low') if structure_details else None
    structure_bar_index = structure_details.get('bar_index') if structure_details else None

    in_ote_zone = False
    if impulse_high is not None and impulse_low is not None and impulse_high > impulse_low:
        in_ote_zone = is_price_in_ote(current_price, impulse_high, impulse_low, trade_direction)
    
    # Detect IDM (Inducement) points between structure breaks
    # IDM is the internal swing that gets swept before trend continuation
    idm_df = None
    idm_swept = False
    idm_detected = False
    idm_level = None
    from config import IDM as IDM_CONFIG
    # Use config defaults for this function (no runtime override parameters)
    _require_idm_sweep = IDM_CONFIG.require_idm_sweep
    _require_entry_after_sweep = IDM_CONFIG.require_entry_after_sweep
    if IDM_CONFIG.enabled:
        idm_df = idm_detector.detect_idm(
            ltf_ohlc,
            mtf_analysis.ltf.swing_hl,
            mtf_analysis.ltf.bos_choch,
        )
        if idm_df is not None and not idm_df.empty:
            current_bar_index = ltf_ohlc.index[-1] if ltf_ohlc is not None and not ltf_ohlc.empty else None
            idm_df = idm_detector.check_idm_swept(
                ltf_ohlc,
                idm_df,
                current_bar_index=current_bar_index,
            )
            idm_count = (idm_df['IDM'] != 0).sum()
            idm_detected = idm_count > 0
            swept_count = idm_df['IDMSwept'].sum()
            if idm_count > 0:
                logger.debug(f"[{symbol}] IDM detection: {idm_count} points, {swept_count} swept")
            # Check if relevant IDM was swept for this trade direction
            relevant_idm = idm_detector.get_active_idm(
                idm_df, trade_direction, current_price, atr=atr
            )
            if relevant_idm is not None and relevant_idm.swept:
                idm_swept = True
                idm_level = relevant_idm
                logger.debug(
                    f"[{symbol}] IDM sweep confirmed: {relevant_idm.idm_type.value} "
                    f"at {relevant_idm.price:.5f}"
                )

    # Optional IDM gate: block entries without IDM sweep if required
    if _require_idm_sweep and not idm_swept:
        logger.info(f"[{symbol}] BLOCKED: No IDM sweep detected (require_idm_sweep=True)")
        _record_block(trace, "idm_sweep", {"reason": "required_missing"})
        return None

    order_blocks_for_entry = _get_scored_order_blocks(
        ltf_ohlc,
        mtf_analysis.ltf.swing_hl,
        trade_direction,
        disp_start_idx,
        current_price,
        atr,
        mtf_analysis.ltf.order_blocks,
        structure_bar_index,
    )
    fvgs_for_entry = _get_scored_fvgs(
        ltf_ohlc,
        trade_direction,
        current_price,
        atr,
        mtf_analysis.ltf.fvg,
    )

    # === MULTI-STRATEGY ENTRY ZONE COMPARISON ===
    strategy_results = find_entry_zone_multi_strategy(
        current_price=current_price,
        order_blocks=order_blocks_for_entry,
        fvgs=fvgs_for_entry,
        zone_type=zone_type,
        swing_high=htf_swing_high,
        swing_low=htf_swing_low,
        trade_direction=trade_direction,
        ohlc=ltf_ohlc,
        max_touches=6,
        check_mitigation=True,
        structure_bar_index=structure_bar_index,
        allow_near_zone=allow_near_zone,
        strategies=strategies,
        htf_order_blocks=mtf_analysis.htf.order_blocks if hasattr(mtf_analysis.htf, 'order_blocks') else None,
        htf_fvgs=mtf_analysis.htf.fvg if hasattr(mtf_analysis.htf, 'fvg') else None,
        impulse_high=impulse_high,
        impulse_low=impulse_low,
        liquidity=mtf_analysis.ltf.liquidity,
        structure_confirmed=structure_confirmed,
        displacement_present=displacement_present,
        raw_fvgs=mtf_analysis.ltf.fvg,
        ltf_swing_hl=mtf_analysis.ltf.swing_hl,
        ltf_recency_window=getattr(mtf_analysis.ltf, 'recency_window', 20),
    )
    
    # Get best entry
    best_result = get_best_entry_by_strategy(strategy_results, min_quality_score)
    
    if best_result is None:
        logger.info(f"[{symbol}] BLOCKED: no entry zones meet quality threshold ({min_quality_score})")
        _record_block(trace, "entry_zone", {"reason": "quality_threshold", "min_quality_score": min_quality_score})
        return None
    
    best_strategy, best_zone = best_result
    
    # Build entry zone dict from scored zone
    entry_zone = {
        'top': best_zone.top,
        'bottom': best_zone.bottom,
        'entry_price': best_zone.entry_price,
        'zone_source': best_zone.zone_source,
        'touches': best_zone.touches,
        'is_fresh': best_zone.touches == 0,
        'zone_id': best_zone.zone_id,
    }

    refinement_info = {"refined": False, "timeframe": None}
    refined_ohlc = None
    entry_zone, refined_ohlc, refinement_info = _refine_entry_zone(
        symbol=symbol,
        trade_direction=trade_direction,
        zone_type=zone_type,
        swing_high=htf_swing_high,
        swing_low=htf_swing_low,
        entry_zone=entry_zone,
        allow_near_zone=allow_near_zone,
        skip_mitigation_check=False,
    )
    
    # Calculate confluence
    confluence_score, confluence_factors = calculate_confluence(
        mtf_analysis, trade_direction, current_price,
        impulse_high if impulse_high else htf_swing_high,
        impulse_low if impulse_low else htf_swing_low,
        structure_confirmed=True,
        structure_details=structure_details,
        order_blocks=order_blocks_for_entry,
        fvgs=fvgs_for_entry,
        idm_df=idm_df,
        atr=atr,
    )
    
    if confluence_score < min_confluence:
        logger.info(f"[{symbol}] BLOCKED: low confluence ({confluence_score}/{min_confluence})")
        _record_block(
            trace,
            "confluence",
            {"score": confluence_score, "min_confluence": min_confluence, "factors": confluence_factors},
        )
        return None

    has_liquidity_sweep = any("Liquidity sweep" in f for f in confluence_factors)
    if require_liquidity_sweep and not has_liquidity_sweep:
        logger.debug(f"[{symbol}] Skipping: no liquidity sweep (require_liquidity_sweep=True)")
        _record_block(trace, "liquidity_sweep", {"reason": "required_missing"})
        return None
    
    # Entry price and SL/TP
    entry_price = entry_zone['entry_price']

    entry_range = resolve_dealing_range(
        htf_ohlc=mtf_analysis.htf.ohlc,
        htf_swing_hl=mtf_analysis.htf.swing_hl,
        ltf_ohlc=mtf_analysis.ltf.ohlc,
        ltf_swing_hl=mtf_analysis.ltf.swing_hl,
        structure_details=structure_details,
    )
    if entry_range is None:
        entry_range = dealing_range

    entry_valid, entry_position_ratio = validate_price_in_zone(entry_price, zone_type, entry_range)
    if not entry_valid and entry_range.source == "structure_impulse":
        fallback_range = resolve_dealing_range(
            htf_ohlc=mtf_analysis.htf.ohlc,
            htf_swing_hl=mtf_analysis.htf.swing_hl,
            ltf_ohlc=mtf_analysis.ltf.ohlc,
            ltf_swing_hl=mtf_analysis.ltf.swing_hl,
            structure_details=None,
        )
        if fallback_range is not None:
            fallback_valid, fallback_ratio = validate_price_in_zone(
                entry_price, zone_type, fallback_range
            )
            if fallback_valid:
                logger.debug(
                    f"[{symbol}] Entry price in {zone_type} zone using fallback range "
                    f"({fallback_range.source})"
                )
                entry_valid = True
                entry_position_ratio = fallback_ratio
                entry_range = fallback_range

    if not entry_valid:
        position_pct = entry_position_ratio * 100 if entry_position_ratio is not None else None
        if position_pct is None:
            logger.info(f"[{symbol}] BLOCKED: entry price not in {zone_type} zone ({entry_range.source})")
        else:
            logger.info(
                f"[{symbol}] BLOCKED: entry price not in {zone_type} zone "
                f"({position_pct:.1f}%, {entry_range.source})"
            )
        _record_block(
            trace,
            "entry_zone",
            {"reason": "entry_not_in_zone", "zone_type": zone_type, "position_pct": position_pct, "source": entry_range.source},
        )
        return None

    entry_ohlc = refined_ohlc if refined_ohlc is not None else ltf_ohlc

    try:
        stop_loss = calculate_sl(entry_zone, trade_direction, entry_ohlc)
    except ValueError as e:
        logger.debug(f"[{symbol}] SL calculation failed: {e}")
        _record_block(trace, "stop_loss", {"reason": "calc_failed", "error": str(e)})
        return None
    
    current_bar_index = ltf_ohlc.index[-1] if not ltf_ohlc.empty else None
    opposing_zones = find_opposing_zones(
        entry_price, trade_direction,
        mtf_analysis.ltf.order_blocks, mtf_analysis.ltf.fvg,
        ltf_ohlc, current_bar_index=current_bar_index
    )
    
    fixed_rr_applied = False
    try:
        tp1, tp2, tp3, tp1_source, tp2_source, tp3_source = calculate_tp(
            entry_price, mtf_analysis.ltf.swing_hl, mtf_analysis.ltf.liquidity,
            trade_direction, ltf_ohlc, opposing_zones=opposing_zones, tp_mode=tp_mode
        )
    except ValueError as e:
        logger.debug(f"[{symbol}] TP calculation failed: {e}")
        _record_block(trace, "take_profit", {"reason": "calc_failed", "error": str(e)})
        return None

    if FORCE_FIXED_RR:
        fixed_tp1 = _calculate_fixed_tp(entry_price, stop_loss, trade_direction, FIXED_RR_RATIO)
        if fixed_tp1 is not None:
            tp1 = fixed_tp1
            tp1_source = "fixed_rr"
            tp1, tp2, tp3, tp2_adjusted, tp3_adjusted = _ensure_tp_order(
                entry_price,
                stop_loss,
                trade_direction,
                tp1,
                tp2,
                tp3,
            )
            if tp2_adjusted:
                tp2_source = "fixed_rr_extension"
            if tp3_adjusted:
                tp3_source = "fixed_rr_extension"
            fixed_rr_applied = True

    try:
        entry_exec = apply_execution_model(entry_price, trade_direction, ohlc=entry_ohlc, symbol=symbol)
        sl_exec = apply_execution_model(stop_loss, -trade_direction, ohlc=entry_ohlc, symbol=symbol)
    except ValueError as e:
        logger.debug(f"[{symbol}] Execution model skipped - {e}")
        entry_exec = entry_price
        sl_exec = stop_loss

    position_size = calculate_position_size(
        account_balance, risk_percent, entry_price, stop_loss, pip_value, pip_size, symbol=symbol
    )
    
    if position_size <= 0:
        _record_block(trace, "position_size", {"reason": "untradeable"})
        return None

    if fixed_rr_applied:
        rr_ratio = FIXED_RR_RATIO
    else:
        rr_ratio = adjust_rr_for_commission(
            entry_exec,
            sl_exec,
            tp1,
            position_size,
            pip_value,
            pip_size,
        )
        
        if not meets_min_rr(rr_ratio, min_rr):
            logger.info(f"[{symbol}] BLOCKED: RR too low ({rr_ratio:.2f} < {min_rr})")
            _record_block(trace, "risk_reward", {"rr": round(rr_ratio, 3), "min_rr": min_rr})
            return None

    allowed, risk_details = _RISK_GUARD.check(symbol)
    if not allowed:
        logger.info(f"[{symbol}] BLOCKED: risk limits ({risk_details.get('reason')})")
        _record_block(trace, "risk_limits", risk_details)
        return None
    
    # 3-Tier Partial TP config
    meta = get_instrument_meta(symbol)
    min_lot = meta.min_lot if meta else 0.01

    def _round_lot_size(size: float) -> float:
        return round_lot(symbol, size, round_down=True) if meta else round(size, 2)

    # For 3-tier system, need at least 3x min_lot
    if ENABLE_PARTIAL_TP and position_size >= min_lot * 3:
        tp1_fraction = PARTIAL_TP1_FRACTION
        tp2_fraction = PARTIAL_TP2_FRACTION
        tp3_fraction = PARTIAL_TP3_FRACTION
        total_fraction = tp1_fraction + tp2_fraction + tp3_fraction
        if total_fraction > 0:
            tp1_fraction = tp1_fraction / total_fraction
            tp2_fraction = tp2_fraction / total_fraction
            tp3_fraction = tp3_fraction / total_fraction
        tp1_position_size = _round_lot_size(position_size * tp1_fraction)
        tp2_position_size = _round_lot_size(position_size * tp2_fraction)
        tp3_position_size = position_size - tp1_position_size - tp2_position_size
        if meta is None:
            tp3_position_size = round(tp3_position_size, 2)

        if tp1_position_size >= min_lot and tp2_position_size >= min_lot and tp3_position_size >= min_lot:
            tp1_fraction = tp1_position_size / position_size
            tp2_fraction = tp2_position_size / position_size
            tp3_fraction = tp3_position_size / position_size
            move_sl_to_be = True
            trail_sl_after_tp2 = True
        elif tp1_position_size >= min_lot and (tp2_position_size + tp3_position_size) >= min_lot:
            tp2_position_size = position_size - tp1_position_size
            tp3_position_size = 0.0
            tp3_fraction = 0.0
            tp1_fraction = tp1_position_size / position_size
            tp2_fraction = tp2_position_size / position_size
            move_sl_to_be = True
            trail_sl_after_tp2 = False
        else:
            tp1_fraction, tp2_fraction, tp3_fraction = 1.0, 0.0, 0.0
            tp1_position_size = position_size
            tp2_position_size = 0.0
            tp3_position_size = 0.0
            move_sl_to_be = False
            trail_sl_after_tp2 = False
    elif ENABLE_PARTIAL_TP and position_size >= min_lot * 2:
        tp1_fraction, tp2_fraction, tp3_fraction = 0.5, 0.5, 0.0
        tp1_position_size = _round_lot_size(position_size * 0.5)
        tp2_position_size = position_size - tp1_position_size
        tp3_position_size = 0.0
        if tp1_position_size >= min_lot and tp2_position_size >= min_lot:
            tp1_fraction = tp1_position_size / position_size
            tp2_fraction = tp2_position_size / position_size
            move_sl_to_be = True
        else:
            tp1_fraction, tp2_fraction = 1.0, 0.0
            tp1_position_size = position_size
            tp2_position_size = 0.0
            move_sl_to_be = False
        trail_sl_after_tp2 = False
    else:
        tp1_fraction, tp2_fraction, tp3_fraction = 1.0, 0.0, 0.0
        tp1_position_size, tp2_position_size, tp3_position_size = None, None, None
        move_sl_to_be = False
        trail_sl_after_tp2 = False
    
    # Add strategy info to confluence factors
    enhanced_factors = confluence_factors.copy()
    enhanced_factors.append(f"Entry Strategy: {best_strategy.value.upper()}")
    enhanced_factors.append(f"Entry Quality: {best_zone.quality_score:.2f}")
    if entry_zone.get('zone_source') == 'order_block':
        enhanced_factors.append("Entry at Order Block")
    elif entry_zone.get('zone_source') == 'fvg':
        enhanced_factors.append("Entry at FVG")
    elif entry_zone.get('zone_source') == 'inverse_fvg':
        enhanced_factors.append("Entry at Inverse FVG")
    if best_zone.ote_alignment_score >= 0.7:
        enhanced_factors.append("OTE aligned (62-79% fib)")
    if best_zone.mtf_alignment_score >= 0.7:
        enhanced_factors.append("MTF zone confluence")
    if best_zone.session_score >= 0.8:
        session_info = best_zone.score_breakdown.get('session_info', 'High probability session')
        enhanced_factors.append(session_info)

    zone_id = entry_zone.get('zone_id')
    zone_ohlc = entry_ohlc if entry_ohlc is not None else ltf_ohlc
    if zone_id and zone_ohlc is not None and not zone_ohlc.empty:
        _ZONE_REGISTRY.mark_signaled(zone_id, zone_ohlc.index[-1])
    
    structure_type = structure_details.get('type', 'unknown') if structure_details else 'unknown'
    metadata, notes = _build_signal_context(
        zone_type=zone_type,
        price_position_pct=price_position,
        dealing_range_source=dealing_range.source if dealing_range else None,
        entry_range_source=entry_range.source if entry_range else None,
        entry_zone=entry_zone,
        entry_price=entry_price,
        structure_type=structure_type,
        structure_bar_index=structure_bar_index,
        displacement_score=displacement_score,
        in_ote_zone=in_ote_zone,
        is_trend_following=is_trend_following_setup,
        has_liquidity_sweep=has_liquidity_sweep,
        htf_bias=htf_bias,
        strategy_name=best_strategy.value,
        strategy_quality=best_zone.quality_score,
    )
    trade_style = _resolve_trade_style(trading_mode, is_trend_following_setup)
    if refinement_info.get("refined"):
        metadata["entry_refinement"] = refinement_info
        notes.append(f"Entry refined to {refinement_info.get('timeframe')}")
    metadata["trade_style"] = trade_style

    idm_type = None
    idm_price = None
    idm_distance_atr = None
    bars_since_idm_sweep = None
    if idm_level is not None:
        idm_type = idm_level.idm_type.value if idm_level.idm_type else None
        idm_price = idm_level.price
        if atr is not None and atr > 0:
            idm_distance_atr = abs(entry_price - idm_level.price) / atr
        current_idm_bar = None
        if entry_ohlc is not None and not entry_ohlc.empty:
            current_idm_bar = entry_ohlc.index[-1]
        elif ltf_ohlc is not None and not ltf_ohlc.empty:
            current_idm_bar = ltf_ohlc.index[-1]
        if current_idm_bar is not None and idm_level.sweep_bar_index is not None:
            try:
                bars_since_idm_sweep = int(current_idm_bar) - int(idm_level.sweep_bar_index)
            except (TypeError, ValueError):
                bars_since_idm_sweep = None

    # Capture feature snapshot for ML/analytics
    feature_snapshot = capture_signal_features(
        symbol=symbol,
        signal_type=signal_type,
        entry_price=entry_price,
        stop_loss=stop_loss,
        tp1=tp1,
        tp2=tp2,
        tp3=tp3,
        risk_reward=rr_ratio,
        position_size=position_size,
        zone_type=zone_type,
        zone_source=entry_zone.get('zone_source'),
        zone_id=entry_zone.get('zone_id'),
        zone_top=entry_zone.get('top'),
        zone_bottom=entry_zone.get('bottom'),
        zone_touches=entry_zone.get('touches'),
        zone_is_fresh=entry_zone.get('is_fresh'),
        zone_invalidation=entry_zone.get('invalidation'),
        price_position_pct=price_position,
        dealing_range_source=dealing_range.source if dealing_range else None,
        current_session=get_current_session(),
        htf_bias=htf_bias,
        structure_type=structure_type,
        structure_bar_index=structure_bar_index if isinstance(structure_bar_index, int) else None,
        impulse_high=impulse_high,
        impulse_low=impulse_low,
        displacement_score=displacement_score,
        in_ote_zone=in_ote_zone,
        confluence_score=confluence_score,
        confluence_factors=enhanced_factors,
        has_liquidity_sweep=has_liquidity_sweep,
        idm_detected=idm_detected,
        idm_swept=idm_swept,
        idm_type=idm_type,
        idm_price=idm_price,
        idm_distance_atr=idm_distance_atr,
        bars_since_idm_sweep=bars_since_idm_sweep,
        is_trend_following=is_trend_following_setup,
        tp1_source=tp1_source,
        tp2_source=tp2_source,
        tp3_source=tp3_source,
        tp_mode=tp_mode.value if tp_mode else None,
        strategy_name=best_strategy.value,
        strategy_quality=best_zone.quality_score,
        gate_results=trace.gates if trace else None,
        metadata=metadata,
    )

    signal = Signal(
        signal_type=signal_type,
        symbol=symbol,
        entry_zone=(entry_zone['top'], entry_zone['bottom']),
        stop_loss=stop_loss,
        tp1=tp1,
        tp2=tp2,
        risk_reward=rr_ratio,
        position_size=position_size,
        confluence_score=confluence_score,
        confluence_factors=enhanced_factors,
        timestamp=datetime.now(timezone.utc),
        using_default_balance=using_default_balance,
        account_balance_used=account_balance,
        # 3-Tier Partial TP fields
        tp3=tp3,
        tp1_fraction=tp1_fraction,
        tp2_fraction=tp2_fraction,
        tp3_fraction=tp3_fraction,
        tp1_position_size=tp1_position_size,
        tp2_position_size=tp2_position_size,
        tp3_position_size=tp3_position_size,
        move_sl_to_be_on_tp1=move_sl_to_be,
        trail_sl_after_tp2=trail_sl_after_tp2,
        tp1_source=tp1_source,
        tp2_source=tp2_source,
        tp3_source=tp3_source,
        entry_price=entry_price,
        notes=notes,
        metadata=metadata,
        trade_style=trade_style,
        # Outcome tracking fields
        outcome=SignalOutcome.PENDING,
        feature_snapshot=feature_snapshot,
    )
    
    # Generate comparison message for Telegram
    meta = get_instrument_meta(symbol)
    decimals = meta.price_decimals if meta else (1 if symbol.startswith('US') else 2)
    comparison_message = format_strategy_comparison_message(strategy_results, symbol, decimals)
    
    # Add recommendation to the message
    recommendation = get_strategy_recommendation(strategy_results)
    comparison_message = f"{comparison_message}\n\nRecommendation: {recommendation}"

    _record_success(trace, {"signal_type": signal_type, "rr": round(rr_ratio, 3)})
    return (signal, mtf_analysis, strategy_results, comparison_message)
