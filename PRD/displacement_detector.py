import logging
from typing import Dict, Optional, Tuple

import pandas as pd

from config import DISPLACEMENT
from risk_management import _calculate_atr
from smc_detector import get_fvg

logger = logging.getLogger(__name__)


def _get_price_columns(
    ohlc: pd.DataFrame,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    open_col = "open" if "open" in ohlc.columns else ("Open" if "Open" in ohlc.columns else None)
    high_col = "high" if "high" in ohlc.columns else ("High" if "High" in ohlc.columns else None)
    low_col = "low" if "low" in ohlc.columns else ("Low" if "Low" in ohlc.columns else None)
    close_col = "close" if "close" in ohlc.columns else ("Close" if "Close" in ohlc.columns else None)
    return open_col, high_col, low_col, close_col


def _resolve_index_pos(ohlc: pd.DataFrame, idx: Optional[object]) -> Optional[int]:
    if idx is None:
        return None
    if isinstance(idx, int):
        return idx
    try:
        if idx in ohlc.index:
            loc = ohlc.index.get_loc(idx)
            if isinstance(loc, slice):
                return int(loc.start or 0)
            try:
                return int(loc)
            except (TypeError, ValueError):
                try:
                    return int(loc[0])
                except Exception:
                    return None
    except Exception:
        return None
    try:
        return int(idx)
    except (TypeError, ValueError):
        return None


def _calculate_simple_atr(
    ohlc: pd.DataFrame,
    high_col: str,
    low_col: str,
) -> Optional[float]:
    try:
        ranges = ohlc[high_col] - ohlc[low_col]
        ranges = ranges.dropna()
        if ranges.empty:
            return None
        mean_range = ranges.mean()
        if pd.isna(mean_range) or mean_range <= 0:
            return None
        return float(mean_range)
    except Exception:
        return None


def _safe_df(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    return df if isinstance(df, pd.DataFrame) else pd.DataFrame()


def _filter_fvg_window(
    fvg: pd.DataFrame,
    ohlc: pd.DataFrame,
    start_pos: int,
    end_pos: int,
) -> pd.DataFrame:
    if fvg.empty or ohlc.empty:
        return pd.DataFrame()
    try:
        positions = ohlc.index.get_indexer(fvg.index)
        mask = (positions >= start_pos) & (positions <= end_pos)
        return fvg.loc[fvg.index[mask]]
    except Exception:
        return pd.DataFrame()


def score_displacement(
    ohlc: pd.DataFrame,
    start_idx: Optional[object],
    end_idx: Optional[object],
    direction: int,
    atr: Optional[float] = None,
    fvg: Optional[pd.DataFrame] = None,
) -> Tuple[float, Dict]:
    """
    Score displacement strength between start and end indices.

    Returns (score, details). Score is 0.0-1.0.
    """
    details: Dict[str, object] = {
        "score": 0.0,
        "reason": None,
        "start_index": start_idx,
        "end_index": end_idx,
        "direction": direction,
    }

    if direction not in (1, -1):
        details["reason"] = "invalid_direction"
        return 0.0, details

    if ohlc is None or ohlc.empty:
        details["reason"] = "empty_ohlc"
        return 0.0, details

    open_col, high_col, low_col, close_col = _get_price_columns(ohlc)
    if open_col is None or high_col is None or low_col is None or close_col is None:
        details["reason"] = "missing_ohlc_columns"
        return 0.0, details

    start_pos = _resolve_index_pos(ohlc, start_idx)
    end_pos = _resolve_index_pos(ohlc, end_idx)

    if end_pos is None:
        end_pos = len(ohlc) - 1
    if start_pos is None:
        start_pos = max(0, end_pos - DISPLACEMENT.lookback_bars + 1)

    start_pos = max(0, min(int(start_pos), len(ohlc) - 1))
    end_pos = max(0, min(int(end_pos), len(ohlc) - 1))

    if end_pos < start_pos:
        start_pos, end_pos = end_pos, start_pos

    window = ohlc.iloc[start_pos:end_pos + 1]
    if window.empty:
        details["reason"] = "empty_window"
        return 0.0, details

    ranges = []
    body_ratios = []
    opposite_wick_ratios = []
    overlap_ratios = []
    directional_matches = 0
    valid_candles = 0

    prev_high = None
    prev_low = None
    prev_range = None

    for _, row in window.iterrows():
        try:
            open_val = row[open_col]
            high_val = row[high_col]
            low_val = row[low_col]
            close_val = row[close_col]
        except KeyError:
            continue

        if pd.isna(open_val) or pd.isna(high_val) or pd.isna(low_val) or pd.isna(close_val):
            continue

        try:
            open_val = float(open_val)
            high_val = float(high_val)
            low_val = float(low_val)
            close_val = float(close_val)
        except (TypeError, ValueError):
            continue

        candle_range = high_val - low_val
        if candle_range <= 0:
            continue

        body = abs(close_val - open_val)
        body_ratio = body / candle_range if candle_range > 0 else 0.0

        upper_wick = max(0.0, high_val - max(open_val, close_val))
        lower_wick = max(0.0, min(open_val, close_val) - low_val)
        opposite_wick = lower_wick if direction == 1 else upper_wick
        opposite_wick_ratio = opposite_wick / candle_range if candle_range > 0 else 1.0

        if (close_val - open_val) * direction > 0:
            directional_matches += 1

        ranges.append(candle_range)
        body_ratios.append(body_ratio)
        opposite_wick_ratios.append(opposite_wick_ratio)
        valid_candles += 1

        if prev_high is not None and prev_low is not None and prev_range:
            overlap = max(0.0, min(high_val, prev_high) - max(low_val, prev_low))
            denom = max(candle_range, prev_range)
            overlap_ratio = overlap / denom if denom > 0 else 1.0
            overlap_ratios.append(overlap_ratio)

        prev_high = high_val
        prev_low = low_val
        prev_range = candle_range

    if valid_candles == 0:
        details["reason"] = "no_valid_candles"
        return 0.0, details

    avg_body_ratio = sum(body_ratios) / len(body_ratios) if body_ratios else 0.0
    avg_range = sum(ranges) / len(ranges) if ranges else 0.0
    avg_opposite_wick_ratio = (
        sum(opposite_wick_ratios) / len(opposite_wick_ratios) if opposite_wick_ratios else 1.0
    )
    avg_overlap_ratio = sum(overlap_ratios) / len(overlap_ratios) if overlap_ratios else 0.5

    body_score = 0.0
    if DISPLACEMENT.min_body_ratio > 0:
        body_score = min(1.0, avg_body_ratio / DISPLACEMENT.min_body_ratio)

    atr_source = "provided"
    atr_value = atr
    if atr_value is None or pd.isna(atr_value) or atr_value <= 0:
        atr_source = "calculated"
        atr_value = _calculate_atr(ohlc.iloc[:end_pos + 1], period=14)
    if atr_value is None or pd.isna(atr_value) or atr_value <= 0:
        atr_source = "range_mean"
        atr_value = _calculate_simple_atr(ohlc.iloc[:end_pos + 1], high_col, low_col)

    atr_score = 0.0
    atr_multiple = None
    if atr_value is not None and atr_value > 0:
        atr_multiple = avg_range / atr_value if atr_value > 0 else 0.0
        if DISPLACEMENT.min_atr_multiple > 0:
            atr_score = min(1.0, atr_multiple / DISPLACEMENT.min_atr_multiple)

    base_momentum = max(0.0, min(1.0, 1.0 - avg_overlap_ratio))
    directional_bias = directional_matches / valid_candles if valid_candles > 0 else 0.0
    momentum_score = base_momentum

    commitment_score = max(0.0, min(1.0, 1.0 - avg_opposite_wick_ratio))

    has_fvg = False
    fvg_count = 0
    fvg_score = 0.0
    if DISPLACEMENT.fvg_created_weight > 0 or DISPLACEMENT.require_fvg_creation:
        fvg_df = _safe_df(fvg)
        if fvg_df.empty:
            try:
                fvg_df = _safe_df(get_fvg(ohlc))
            except Exception as exc:
                logger.debug(f"Failed to compute FVG for displacement scoring: {exc}")
                fvg_df = pd.DataFrame()

        if not fvg_df.empty and "FVG" in fvg_df.columns:
            fvg_window = _filter_fvg_window(fvg_df, ohlc, start_pos, end_pos)
            if not fvg_window.empty:
                direction_series = fvg_window["FVG"].dropna()
                if not direction_series.empty:
                    fvg_count = int((direction_series == direction).sum())
                    has_fvg = fvg_count > 0
        fvg_score = 1.0 if has_fvg else 0.0

    if DISPLACEMENT.require_fvg_creation and not has_fvg:
        details.update(
            {
                "score": 0.0,
                "start_pos": start_pos,
                "end_pos": end_pos,
                "window_size": len(window),
                "valid_candles": valid_candles,
                "avg_body_ratio": avg_body_ratio,
                "body_score": body_score,
                "atr": atr_value,
                "atr_source": atr_source,
                "atr_multiple": atr_multiple,
                "atr_score": atr_score,
                "avg_overlap_ratio": avg_overlap_ratio,
                "momentum_score": momentum_score,
                "directional_bias": directional_bias,
                "avg_opposite_wick_ratio": avg_opposite_wick_ratio,
                "commitment_score": commitment_score,
                "has_fvg": has_fvg,
                "fvg_count": fvg_count,
                "fvg_score": fvg_score,
                "reason": "missing_fvg",
            }
        )
        return 0.0, details

    weights_sum = (
        DISPLACEMENT.body_ratio_weight
        + DISPLACEMENT.atr_multiple_weight
        + DISPLACEMENT.fvg_created_weight
        + DISPLACEMENT.momentum_weight
        + DISPLACEMENT.commitment_weight
    )

    if weights_sum <= 0:
        details["reason"] = "invalid_weights"
        return 0.0, details

    raw_score = (
        body_score * DISPLACEMENT.body_ratio_weight
        + atr_score * DISPLACEMENT.atr_multiple_weight
        + fvg_score * DISPLACEMENT.fvg_created_weight
        + momentum_score * DISPLACEMENT.momentum_weight
        + commitment_score * DISPLACEMENT.commitment_weight
    )
    final_score = max(0.0, min(1.0, raw_score / weights_sum))

    details.update(
        {
            "score": final_score,
            "start_pos": start_pos,
            "end_pos": end_pos,
            "window_size": len(window),
            "valid_candles": valid_candles,
            "avg_body_ratio": avg_body_ratio,
            "body_score": body_score,
            "atr": atr_value,
            "atr_source": atr_source,
            "atr_multiple": atr_multiple,
            "atr_score": atr_score,
            "avg_overlap_ratio": avg_overlap_ratio,
            "momentum_score": momentum_score,
            "directional_bias": directional_bias,
            "avg_opposite_wick_ratio": avg_opposite_wick_ratio,
            "commitment_score": commitment_score,
            "has_fvg": has_fvg,
            "fvg_count": fvg_count,
            "fvg_score": fvg_score,
        }
    )

    return final_score, details
