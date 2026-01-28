import logging
from dataclasses import dataclass
from typing import List, Optional, Dict, Tuple

import pandas as pd

from config import ORDER_BLOCK, OBType
from smc_detector import get_order_blocks
from zone_registry import ZoneRegistry, ZoneState
from risk_management import _calculate_atr

logger = logging.getLogger(__name__)


@dataclass
class OrderBlock:
    """Represents a scored Order Block."""
    index: object
    top: float
    bottom: float
    direction: int
    ob_type: OBType
    score: float
    touches: int
    is_mitigated: bool
    displacement_index: Optional[object]
    mitigated_index: Optional[object]
    broken_index: Optional[object]

    @property
    def midpoint(self) -> float:
        return (self.top + self.bottom) / 2

    @property
    def size(self) -> float:
        return self.top - self.bottom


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


def _get_price_columns(ohlc: pd.DataFrame) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    high_col = "high" if "high" in ohlc.columns else ("High" if "High" in ohlc.columns else None)
    low_col = "low" if "low" in ohlc.columns else ("Low" if "Low" in ohlc.columns else None)
    close_col = "close" if "close" in ohlc.columns else ("Close" if "Close" in ohlc.columns else None)
    return high_col, low_col, close_col


def _index_before(index_value: Optional[object], current_bar: Optional[object]) -> bool:
    if index_value is None or current_bar is None:
        return False
    try:
        if hasattr(index_value, "timestamp") and hasattr(current_bar, "timestamp"):
            return index_value <= current_bar
    except Exception:
        return False
    try:
        return int(index_value) <= int(current_bar)
    except (TypeError, ValueError):
        return False


def detect_order_blocks(
    ohlc: pd.DataFrame,
    swing_hl: Optional[pd.DataFrame],
    direction: int,
    displacement_start_idx: Optional[object],
    lookback: Optional[int] = None,
    order_blocks_df: Optional[pd.DataFrame] = None,
) -> List[OrderBlock]:
    """
    Detect order blocks prior to displacement using SMC OB candidates.
    """
    if direction not in (1, -1):
        return []
    if ohlc is None or ohlc.empty:
        return []

    raw_obs = _safe_df(order_blocks_df)
    if raw_obs.empty:
        raw_obs = _safe_df(get_order_blocks(ohlc, swing_hl))
    if raw_obs.empty or "OB" not in raw_obs.columns:
        return []

    lookback = ORDER_BLOCK.lookback_bars if lookback is None else lookback
    displacement_pos = _resolve_index_pos(ohlc, displacement_start_idx)
    if displacement_pos is None:
        displacement_pos = len(ohlc) - 1
    search_start = max(0, displacement_pos - lookback)

    order_blocks: List[OrderBlock] = []

    for idx, row in raw_obs.iterrows():
        ob_val = row.get("OB")
        if pd.isna(ob_val) or ob_val == 0:
            continue
        try:
            ob_dir = int(ob_val)
        except (TypeError, ValueError):
            continue
        if ob_dir != direction:
            continue

        ob_pos = _resolve_index_pos(ohlc, idx)
        if ob_pos is None or ob_pos < search_start or ob_pos >= displacement_pos:
            continue

        ob_top = row.get("Top")
        ob_bottom = row.get("Bottom")
        if pd.isna(ob_top) or pd.isna(ob_bottom):
            continue
        try:
            ob_top = float(ob_top)
            ob_bottom = float(ob_bottom)
        except (TypeError, ValueError):
            continue
        if ob_top <= ob_bottom:
            continue

        order_blocks.append(
            OrderBlock(
                index=idx,
                top=ob_top,
                bottom=ob_bottom,
                direction=direction,
                ob_type=OBType.REGULAR,
                score=0.0,
                touches=0,
                is_mitigated=False,
                displacement_index=displacement_start_idx,
                mitigated_index=_extract_index_value(row.get("MitigatedIndex")),
                broken_index=_extract_index_value(row.get("BrokenIndex")),
            )
        )

    return order_blocks


def find_extreme_ob(
    order_blocks: List[OrderBlock],
    ohlc: pd.DataFrame,
    displacement_start_idx: Optional[object],
) -> Optional[OrderBlock]:
    if not order_blocks or ohlc is None or ohlc.empty:
        return None

    displacement_pos = _resolve_index_pos(ohlc, displacement_start_idx)
    if displacement_pos is None:
        return None

    candidates: List[Tuple[int, OrderBlock]] = []
    for ob in order_blocks:
        ob_pos = _resolve_index_pos(ohlc, ob.index)
        if ob_pos is None or ob_pos >= displacement_pos:
            continue
        candidates.append((ob_pos, ob))

    if not candidates:
        return None

    ob_pos, extreme = max(candidates, key=lambda item: item[0])
    if displacement_pos - ob_pos <= 2:
        extreme.ob_type = OBType.EXTREME
        return extreme
    return None


def _mark_propulsion_ob(
    order_blocks: List[OrderBlock],
    ohlc: pd.DataFrame,
    structure_bar_index: Optional[object],
) -> Optional[OrderBlock]:
    if not order_blocks or ohlc is None or ohlc.empty or structure_bar_index is None:
        return None

    structure_pos = _resolve_index_pos(ohlc, structure_bar_index)
    if structure_pos is None:
        return None

    candidates: List[Tuple[int, OrderBlock]] = []
    for ob in order_blocks:
        ob_pos = _resolve_index_pos(ohlc, ob.index)
        if ob_pos is None or ob_pos > structure_pos:
            continue
        candidates.append((ob_pos, ob))

    if not candidates:
        return None

    ob_pos, propulsion = max(candidates, key=lambda item: item[0])
    if structure_pos - ob_pos <= 2 and propulsion.ob_type == OBType.REGULAR:
        propulsion.ob_type = OBType.PROPULSION
        return propulsion
    return None


def detect_breaker_blocks(
    ohlc: pd.DataFrame,
    failed_order_blocks: List[OrderBlock],
    current_idx: Optional[object],
) -> List[OrderBlock]:
    breakers: List[OrderBlock] = []
    if ohlc is None or ohlc.empty:
        return breakers

    high_col, low_col, close_col = _get_price_columns(ohlc)
    if high_col is None or low_col is None or close_col is None:
        return breakers

    current_pos = _resolve_index_pos(ohlc, current_idx)
    if current_pos is None:
        current_pos = len(ohlc) - 1

    for ob in failed_order_blocks:
        ob_pos = _resolve_index_pos(ohlc, ob.index)
        if ob_pos is None or ob_pos >= current_pos:
            continue

        data_since = ohlc.iloc[ob_pos:current_pos + 1]
        if data_since.empty:
            continue

        current_close = ohlc.iloc[current_pos][close_col]
        if pd.isna(current_close):
            continue
        try:
            current_close = float(current_close)
        except (TypeError, ValueError):
            continue

        if ob.direction == 1:
            broke_below = (data_since[low_col] < ob.bottom).any()
            back_above = current_close > ob.top
            if broke_below and back_above:
                breakers.append(
                    OrderBlock(
                        index=ob.index,
                        top=ob.top,
                        bottom=ob.bottom,
                        direction=-1,
                        ob_type=OBType.BREAKER,
                        score=0.0,
                        touches=ob.touches + 1,
                        is_mitigated=False,
                        displacement_index=ob.displacement_index,
                        mitigated_index=None,
                        broken_index=None,
                    )
                )
        else:
            broke_above = (data_since[high_col] > ob.top).any()
            back_below = current_close < ob.bottom
            if broke_above and back_below:
                breakers.append(
                    OrderBlock(
                        index=ob.index,
                        top=ob.top,
                        bottom=ob.bottom,
                        direction=1,
                        ob_type=OBType.BREAKER,
                        score=0.0,
                        touches=ob.touches + 1,
                        is_mitigated=False,
                        displacement_index=ob.displacement_index,
                        mitigated_index=None,
                        broken_index=None,
                    )
                )

    return breakers


def count_ob_touches(
    ob: OrderBlock,
    ohlc: pd.DataFrame,
    since_idx: Optional[object],
    assume_stale_on_mismatch: bool = True,
) -> int:
    if ohlc is None or ohlc.empty:
        return -1 if assume_stale_on_mismatch else 0

    zone_pos = _resolve_index_pos(ohlc, since_idx)
    if zone_pos is None:
        return -1 if assume_stale_on_mismatch else 0

    subsequent_bars = ohlc.iloc[zone_pos + 1:]
    if len(subsequent_bars) > 1:
        bars_to_check = subsequent_bars.iloc[:-1]
    else:
        bars_to_check = pd.DataFrame()

    if bars_to_check.empty:
        return 0

    high_col, low_col, _ = _get_price_columns(ohlc)
    if high_col is None or low_col is None:
        return -1 if assume_stale_on_mismatch else 0

    touches = 0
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
        if bar_low <= ob.top and bar_high >= ob.bottom:
            touches += 1

    return touches


def score_order_block(
    ob: OrderBlock,
    ohlc: pd.DataFrame,
    current_price: Optional[float],
    atr: Optional[float],
) -> float:
    score = ORDER_BLOCK.regular_base_score

    if ob.ob_type == OBType.EXTREME:
        score += ORDER_BLOCK.extreme_bonus
    elif ob.ob_type == OBType.BREAKER:
        score += ORDER_BLOCK.breaker_bonus
    elif ob.ob_type == OBType.PROPULSION:
        score += ORDER_BLOCK.propulsion_bonus

    if ob.touches == 0:
        score += ORDER_BLOCK.fresh_bonus
    else:
        score -= ob.touches * ORDER_BLOCK.touch_penalty

    if atr is not None and not pd.isna(atr) and atr > 0 and ob.size > atr * ORDER_BLOCK.max_atr_multiple:
        score -= ORDER_BLOCK.size_penalty

    if ob.is_mitigated:
        score -= 0.20

    if (
        current_price is not None
        and atr is not None
        and not pd.isna(atr)
        and atr > 0
    ):
        try:
            current_price = float(current_price)
            distance = abs(current_price - ob.midpoint)
            if distance <= atr:
                score += ORDER_BLOCK.proximity_bonus
            elif distance > atr * ORDER_BLOCK.proximity_atr_multiple:
                score -= ORDER_BLOCK.proximity_penalty
        except (TypeError, ValueError):
            pass

    score = max(0.0, min(1.0, score))
    ob.score = score
    return score


def _resolve_atr(ohlc: pd.DataFrame, current_pos: Optional[int], atr: Optional[float]) -> Optional[float]:
    if atr is not None and not pd.isna(atr) and atr > 0:
        return float(atr)
    if ohlc is None or ohlc.empty:
        return None
    window = ohlc
    if isinstance(current_pos, int) and current_pos > 0:
        window = ohlc.iloc[:current_pos + 1]
    atr_value = _calculate_atr(window, period=14)
    if atr_value is None or pd.isna(atr_value) or atr_value <= 0:
        return None
    return float(atr_value)


def _register_zone(
    ob: OrderBlock,
    zone_registry: Optional[ZoneRegistry],
    current_idx: Optional[int],
) -> bool:
    if zone_registry is None:
        return True

    zone_id = f"ob:{ob.direction}:{ob.index}:{ob.top:.5f}:{ob.bottom:.5f}"
    zone_registry.upsert_zone(
        ZoneState(
            zone_id=zone_id,
            zone_type="ob",
            direction=ob.direction,
            top=ob.top,
            bottom=ob.bottom,
            formed_index=int(ob.index) if isinstance(ob.index, int) else ob.index,
            touches=ob.touches,
            mitigated_index=ob.mitigated_index if ob.mitigated_index is not None else None,
            broken_index=ob.broken_index if ob.broken_index is not None else None,
            last_signaled_at=None,
        )
    )
    return zone_registry.is_zone_valid(zone_id, current_idx)


def get_best_order_blocks(
    ohlc: pd.DataFrame,
    swing_hl: Optional[pd.DataFrame],
    direction: int,
    displacement_start_idx: Optional[object],
    current_price: Optional[float],
    atr: Optional[float],
    max_results: int = 3,
    order_blocks_df: Optional[pd.DataFrame] = None,
    zone_registry: Optional[ZoneRegistry] = None,
    structure_bar_index: Optional[object] = None,
    current_bar_index: Optional[object] = None,
) -> List[OrderBlock]:
    """
    Get the best quality order blocks for entry.
    """
    order_blocks = detect_order_blocks(
        ohlc,
        swing_hl,
        direction,
        displacement_start_idx,
        order_blocks_df=order_blocks_df,
    )
    if not order_blocks:
        return []

    current_pos = _resolve_index_pos(ohlc, current_bar_index)
    if current_pos is None:
        current_pos = len(ohlc) - 1

    atr_value = _resolve_atr(ohlc, current_pos, atr)

    find_extreme_ob(order_blocks, ohlc, displacement_start_idx)
    _mark_propulsion_ob(order_blocks, ohlc, structure_bar_index)

    valid_obs: List[OrderBlock] = []
    failed_obs: List[OrderBlock] = []

    for ob in order_blocks:
        ob.touches = count_ob_touches(ob, ohlc, ob.index)
        if ob.touches < 0:
            ob.is_mitigated = True
            ob.ob_type = OBType.MITIGATED
            failed_obs.append(ob)
            continue

        ob.is_mitigated = ob.touches >= ORDER_BLOCK.max_touches
        if _index_before(ob.mitigated_index, current_bar_index) or _index_before(
            ob.broken_index, current_bar_index
        ):
            ob.is_mitigated = True
            ob.ob_type = OBType.MITIGATED

        if ob.is_mitigated:
            failed_obs.append(ob)
            continue

        score_order_block(ob, ohlc, current_price, atr_value)
        if not _register_zone(ob, zone_registry, current_pos):
            ob.is_mitigated = True
            ob.ob_type = OBType.MITIGATED
            failed_obs.append(ob)
            continue

        valid_obs.append(ob)

    breakers = detect_breaker_blocks(ohlc, failed_obs, current_bar_index)
    for breaker in breakers:
        score_order_block(breaker, ohlc, current_price, atr_value)
    valid_obs.extend(breakers)

    valid_obs = [ob for ob in valid_obs if not ob.is_mitigated and ob.score >= 0.4]
    if not valid_obs:
        return []

    valid_obs.sort(
        key=lambda ob: (
            1 if ob.ob_type == OBType.EXTREME else 0,
            ob.score,
        ),
        reverse=True,
    )

    return valid_obs[:max_results]


def order_blocks_to_df(order_blocks: List[OrderBlock]) -> pd.DataFrame:
    if not order_blocks:
        return pd.DataFrame()

    rows: List[Dict[str, object]] = []
    indices: List[object] = []
    for ob in order_blocks:
        rows.append(
            {
                "OB": ob.direction,
                "Top": ob.top,
                "Bottom": ob.bottom,
                "Score": ob.score,
                "Touches": ob.touches,
                "OBType": ob.ob_type.value,
                "ZoneId": f"ob:{ob.direction}:{ob.index}:{ob.top:.5f}:{ob.bottom:.5f}",
                "MitigatedIndex": ob.mitigated_index if ob.mitigated_index is not None else 0.0,
                "BrokenIndex": ob.broken_index if ob.broken_index is not None else 0.0,
            }
        )
        indices.append(ob.index)

    df = pd.DataFrame(rows, index=indices)
    try:
        df = df.sort_index()
    except Exception:
        pass
    return df


def get_best_order_blocks_df(
    ohlc: pd.DataFrame,
    swing_hl: Optional[pd.DataFrame],
    direction: int,
    displacement_start_idx: Optional[object],
    current_price: Optional[float],
    atr: Optional[float],
    max_results: int = 3,
    order_blocks_df: Optional[pd.DataFrame] = None,
    zone_registry: Optional[ZoneRegistry] = None,
    structure_bar_index: Optional[object] = None,
    current_bar_index: Optional[object] = None,
) -> pd.DataFrame:
    obs = get_best_order_blocks(
        ohlc,
        swing_hl,
        direction,
        displacement_start_idx,
        current_price,
        atr,
        max_results=max_results,
        order_blocks_df=order_blocks_df,
        zone_registry=zone_registry,
        structure_bar_index=structure_bar_index,
        current_bar_index=current_bar_index,
    )
    return order_blocks_to_df(obs)
