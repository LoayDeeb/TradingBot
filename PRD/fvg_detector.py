import logging
from dataclasses import dataclass
from typing import List, Optional, Tuple, Dict

import pandas as pd

from config import SMC_FVG_PARTIAL_FILL_THRESHOLD
from smc_detector import get_fvg
from risk_management import _calculate_atr
from zone_registry import ZoneRegistry, ZoneState

logger = logging.getLogger(__name__)

MIN_FVG_ATR_RATIO = 0.3
MAX_FVG_ATR_RATIO = 3.0


@dataclass
class FairValueGap:
    index: object
    top: float
    bottom: float
    direction: int
    size: float
    ce_level: float
    fill_percent: float
    fill_state: str
    is_valid: bool
    mitigated_index: Optional[object]
    broken_index: Optional[object]


def _safe_df(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    return df if isinstance(df, pd.DataFrame) else pd.DataFrame()


def _resolve_index_pos(ohlc: pd.DataFrame, idx: Optional[object]) -> Optional[int]:
    if idx is None or ohlc is None or ohlc.empty:
        return None
    if isinstance(idx, int):
        return idx if 0 <= idx < len(ohlc) else None
    try:
        if idx in ohlc.index:
            loc = ohlc.index.get_loc(idx)
            if isinstance(loc, slice):
                return int(loc.start or 0)
            if isinstance(loc, (list, tuple)) and loc:
                return int(loc[0])
            return int(loc)
    except Exception:
        pass
    try:
        if isinstance(ohlc.index, pd.DatetimeIndex):
            ts = pd.Timestamp(idx)
            if ts in ohlc.index:
                loc = ohlc.index.get_loc(ts)
                if isinstance(loc, slice):
                    return int(loc.start or 0)
                return int(loc)
    except Exception:
        pass
    try:
        return int(idx)
    except (TypeError, ValueError):
        return None


def _extract_index_value(raw_value: Optional[object]) -> Optional[object]:
    if raw_value is None or pd.isna(raw_value):
        return None
    try:
        if float(raw_value) == 0.0:
            return None
    except (TypeError, ValueError):
        return raw_value
    return raw_value


def _get_price_columns(ohlc: pd.DataFrame) -> Tuple[Optional[str], Optional[str]]:
    high_col = "high" if "high" in ohlc.columns else ("High" if "High" in ohlc.columns else None)
    low_col = "low" if "low" in ohlc.columns else ("Low" if "Low" in ohlc.columns else None)
    return high_col, low_col


def _calculate_fvg_fill_percent(
    fvg_top: float,
    fvg_bottom: float,
    ohlc: pd.DataFrame,
    fvg_start_index: Optional[object],
) -> float:
    if ohlc is None or ohlc.empty:
        return 0.0

    fvg_range = fvg_top - fvg_bottom
    if fvg_range <= 0:
        return 1.0

    start_pos = _resolve_index_pos(ohlc, fvg_start_index)
    if start_pos is None:
        return 0.0

    current_pos = len(ohlc) - 1
    if start_pos >= current_pos:
        return 0.0

    bars_to_check = ohlc.iloc[start_pos + 1:current_pos]
    if bars_to_check.empty:
        return 0.0

    high_col, low_col = _get_price_columns(ohlc)
    if high_col is None or low_col is None:
        return 0.0

    max_fill = 0.0
    for _, bar in bars_to_check.iterrows():
        bar_low = bar.get(low_col)
        bar_high = bar.get(high_col)
        if pd.isna(bar_low) or pd.isna(bar_high):
            continue
        try:
            bar_low = float(bar_low)
            bar_high = float(bar_high)
        except (TypeError, ValueError):
            continue
        overlap_top = min(bar_high, fvg_top)
        overlap_bottom = max(bar_low, fvg_bottom)
        if overlap_top > overlap_bottom:
            fill_amount = overlap_top - overlap_bottom
            max_fill = max(max_fill, fill_amount)

    fill_percentage = max_fill / fvg_range
    return min(1.0, max(0.0, fill_percentage))


def detect_fvgs(
    ohlc: pd.DataFrame,
    direction: int,
    atr: Optional[float] = None,
    lookback: int = 50,
    fvg_df: Optional[pd.DataFrame] = None,
    max_fill_threshold: float = SMC_FVG_PARTIAL_FILL_THRESHOLD,
) -> List[FairValueGap]:
    if direction not in (1, -1):
        return []
    if ohlc is None or ohlc.empty:
        return []

    raw_fvg = _safe_df(fvg_df)
    if raw_fvg.empty:
        raw_fvg = _safe_df(get_fvg(ohlc))
    if raw_fvg.empty or "FVG" not in raw_fvg.columns:
        return []

    current_pos = len(ohlc) - 1
    start_pos = max(0, current_pos - lookback)

    if atr is None or pd.isna(atr) or atr <= 0:
        atr = _calculate_atr(ohlc)

    fvgs: List[FairValueGap] = []

    for idx, row in raw_fvg.iterrows():
        fvg_value = row.get("FVG")
        if pd.isna(fvg_value) or fvg_value == 0:
            continue
        try:
            fvg_dir = int(fvg_value)
        except (TypeError, ValueError):
            continue
        if fvg_dir != direction:
            continue

        fvg_pos = _resolve_index_pos(ohlc, idx)
        if fvg_pos is None or fvg_pos < start_pos:
            continue

        fvg_top = row.get("Top")
        fvg_bottom = row.get("Bottom")
        if pd.isna(fvg_top) or pd.isna(fvg_bottom):
            continue
        try:
            fvg_top = float(fvg_top)
            fvg_bottom = float(fvg_bottom)
        except (TypeError, ValueError):
            continue
        if fvg_top <= fvg_bottom:
            continue

        size = fvg_top - fvg_bottom
        if atr is not None and not pd.isna(atr) and atr > 0:
            ratio = size / atr if atr > 0 else 0.0
            if ratio < MIN_FVG_ATR_RATIO or ratio > MAX_FVG_ATR_RATIO:
                continue

        fill_percent = _calculate_fvg_fill_percent(fvg_top, fvg_bottom, ohlc, idx)
        is_valid = fill_percent <= max_fill_threshold

        if fill_percent <= 0:
            fill_state = "unfilled"
        elif fill_percent < SMC_FVG_PARTIAL_FILL_THRESHOLD:
            fill_state = "partial"
        elif fill_percent <= max_fill_threshold:
            fill_state = "mostly_filled"
        else:
            fill_state = "filled"

        ce_level = fvg_bottom + (size * 0.5)

        fvgs.append(
            FairValueGap(
                index=idx,
                top=fvg_top,
                bottom=fvg_bottom,
                direction=fvg_dir,
                size=size,
                ce_level=ce_level,
                fill_percent=fill_percent,
                fill_state=fill_state,
                is_valid=is_valid,
                mitigated_index=_extract_index_value(row.get("MitigatedIndex")),
                broken_index=_extract_index_value(row.get("BrokenIndex")),
            )
        )

    return fvgs


def _register_zone(
    fvg: FairValueGap,
    zone_registry: Optional[ZoneRegistry],
    current_idx: Optional[int],
) -> bool:
    if zone_registry is None:
        return True

    zone_id = f"fvg:{fvg.direction}:{fvg.index}:{fvg.top:.5f}:{fvg.bottom:.5f}"
    zone_registry.upsert_zone(
        ZoneState(
            zone_id=zone_id,
            zone_type="fvg",
            direction=fvg.direction,
            top=fvg.top,
            bottom=fvg.bottom,
            formed_index=int(fvg.index) if isinstance(fvg.index, int) else fvg.index,
            touches=0,
            mitigated_index=fvg.mitigated_index,
            broken_index=fvg.broken_index,
            last_signaled_at=None,
        )
    )
    return zone_registry.is_zone_valid(zone_id, current_idx)


def get_valid_fvgs(
    ohlc: pd.DataFrame,
    direction: int,
    atr: Optional[float] = None,
    lookback: int = 50,
    max_fill_threshold: float = SMC_FVG_PARTIAL_FILL_THRESHOLD,
    fvg_df: Optional[pd.DataFrame] = None,
    zone_registry: Optional[ZoneRegistry] = None,
    current_bar_index: Optional[object] = None,
) -> List[FairValueGap]:
    fvgs = detect_fvgs(
        ohlc,
        direction,
        atr=atr,
        lookback=lookback,
        fvg_df=fvg_df,
        max_fill_threshold=max_fill_threshold,
    )
    if not fvgs:
        return []

    current_pos = _resolve_index_pos(ohlc, current_bar_index)
    if current_pos is None:
        current_pos = len(ohlc) - 1

    valid: List[FairValueGap] = []
    for fvg in fvgs:
        if not fvg.is_valid:
            continue
        if not _register_zone(fvg, zone_registry, current_pos):
            continue
        valid.append(fvg)

    if not valid:
        return []

    valid.sort(key=lambda gap: (gap.fill_percent, _resolve_index_pos(ohlc, gap.index) or 0))
    return valid


def fvgs_to_df(fvgs: List[FairValueGap]) -> pd.DataFrame:
    if not fvgs:
        return pd.DataFrame()

    rows: List[Dict[str, object]] = []
    indices: List[object] = []
    for fvg in fvgs:
        rows.append(
            {
                "FVG": fvg.direction,
                "Top": fvg.top,
                "Bottom": fvg.bottom,
                "CE": fvg.ce_level,
                "FillPct": fvg.fill_percent,
                "FillState": fvg.fill_state,
                "ZoneId": f"fvg:{fvg.direction}:{fvg.index}:{fvg.top:.5f}:{fvg.bottom:.5f}",
                "MitigatedIndex": fvg.mitigated_index if fvg.mitigated_index is not None else 0.0,
                "BrokenIndex": fvg.broken_index if fvg.broken_index is not None else 0.0,
            }
        )
        indices.append(fvg.index)

    df = pd.DataFrame(rows, index=indices)
    try:
        df = df.sort_index()
    except Exception:
        pass
    return df


def get_valid_fvgs_df(
    ohlc: pd.DataFrame,
    direction: int,
    atr: Optional[float] = None,
    lookback: int = 50,
    max_fill_threshold: float = SMC_FVG_PARTIAL_FILL_THRESHOLD,
    fvg_df: Optional[pd.DataFrame] = None,
    zone_registry: Optional[ZoneRegistry] = None,
    current_bar_index: Optional[object] = None,
) -> pd.DataFrame:
    fvgs = get_valid_fvgs(
        ohlc,
        direction,
        atr=atr,
        lookback=lookback,
        max_fill_threshold=max_fill_threshold,
        fvg_df=fvg_df,
        zone_registry=zone_registry,
        current_bar_index=current_bar_index,
    )
    return fvgs_to_df(fvgs)


def calculate_fvg_fill_percent(
    fvg_top: float,
    fvg_bottom: float,
    ohlc: pd.DataFrame,
    fvg_start_index: Optional[object],
) -> float:
    return _calculate_fvg_fill_percent(fvg_top, fvg_bottom, ohlc, fvg_start_index)
