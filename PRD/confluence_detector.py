"""
Confluence detection module.

Handles:
- OB + FVG overlap detection (A++ setup)
- Multi-timeframe POI stacking (A+++ setup)
- Confluence zone scoring
"""

from dataclasses import dataclass
from typing import Dict, List, Tuple, Optional

import pandas as pd

from config import CONFLUENCE, OBType
from order_block_detector import OrderBlock
from fvg_detector import FairValueGap
from zone_registry import ZoneRegistry, ZoneState


@dataclass
class ConfluenceZone:
    """Represents a confluence zone (OB+FVG overlap)."""

    ob: OrderBlock
    fvg: FairValueGap
    overlap_top: float
    overlap_bottom: float
    overlap_percent: float
    combined_score: float
    grade: str

    @property
    def midpoint(self) -> float:
        return (self.overlap_top + self.overlap_bottom) / 2

    @property
    def size(self) -> float:
        return self.overlap_top - self.overlap_bottom


def _coerce_float(value: Optional[object]) -> Optional[float]:
    if value is None or pd.isna(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _min_index(idx_a: Optional[object], idx_b: Optional[object]) -> Optional[object]:
    if idx_a is None:
        return idx_b
    if idx_b is None:
        return idx_a
    try:
        if hasattr(idx_a, "timestamp") and hasattr(idx_b, "timestamp"):
            return idx_a if idx_a <= idx_b else idx_b
    except Exception:
        return idx_a
    try:
        a_int = int(idx_a)
        b_int = int(idx_b)
        return idx_a if a_int <= b_int else idx_b
    except (TypeError, ValueError):
        return idx_a


def _register_zone(
    zone_registry: Optional[ZoneRegistry],
    zone_id: str,
    zone_type: str,
    direction: int,
    top: float,
    bottom: float,
    formed_index: Optional[object],
    touches: int,
    mitigated_index: Optional[object],
    broken_index: Optional[object],
    current_bar_index: Optional[object],
) -> bool:
    if zone_registry is None:
        return True

    zone_registry.upsert_zone(
        ZoneState(
            zone_id=zone_id,
            zone_type=zone_type,
            direction=direction,
            top=top,
            bottom=bottom,
            formed_index=formed_index if formed_index is not None else 0,
            touches=touches,
            mitigated_index=mitigated_index,
            broken_index=broken_index,
            last_signaled_at=None,
        )
    )
    return zone_registry.is_zone_valid(zone_id, current_bar_index)


def calculate_zone_overlap(
    zone1_top: float,
    zone1_bottom: float,
    zone2_top: float,
    zone2_bottom: float,
) -> Tuple[float, float, float]:
    """
    Calculate overlap between two price zones.

    Returns:
        (overlap_top, overlap_bottom, overlap_percent)
    """
    overlap_top = min(zone1_top, zone2_top)
    overlap_bottom = max(zone1_bottom, zone2_bottom)

    if overlap_top <= overlap_bottom:
        return 0.0, 0.0, 0.0

    overlap_size = overlap_top - overlap_bottom
    smaller_zone_size = min(
        zone1_top - zone1_bottom,
        zone2_top - zone2_bottom,
    )

    if smaller_zone_size <= 0:
        return 0.0, 0.0, 0.0

    overlap_percent = overlap_size / smaller_zone_size
    return overlap_top, overlap_bottom, overlap_percent


def find_ob_fvg_confluence(
    order_blocks: List[OrderBlock],
    fvgs: List[FairValueGap],
    direction: int,
    current_price: Optional[float],
    overlap_threshold: Optional[float] = None,
) -> List[ConfluenceZone]:
    """
    Find Order Blocks that overlap with FVGs.

    This is the A++ setup - highest probability SMC entry.
    """
    if overlap_threshold is None:
        overlap_threshold = CONFLUENCE.ob_fvg_overlap_threshold

    confluence_zones: List[ConfluenceZone] = []

    for ob in order_blocks or []:
        if ob.direction != direction or ob.is_mitigated:
            continue

        for fvg in fvgs or []:
            if fvg.direction != direction or not fvg.is_valid:
                continue

            overlap_top, overlap_bottom, overlap_pct = calculate_zone_overlap(
                ob.top,
                ob.bottom,
                fvg.top,
                fvg.bottom,
            )

            if overlap_pct >= overlap_threshold:
                combined_score = (ob.score + 0.7) / 2
                combined_score += CONFLUENCE.ob_fvg_confluence_bonus
                combined_score = min(1.0, combined_score)

                confluence_zones.append(
                    ConfluenceZone(
                        ob=ob,
                        fvg=fvg,
                        overlap_top=overlap_top,
                        overlap_bottom=overlap_bottom,
                        overlap_percent=overlap_pct,
                        combined_score=combined_score,
                        grade="A++",
                    )
                )

    price_ref = _coerce_float(current_price)
    if price_ref is None:
        price_ref = 0.0

    confluence_zones.sort(
        key=lambda zone: (zone.combined_score, -abs(price_ref - zone.midpoint)),
        reverse=True,
    )
    return confluence_zones


def _expand_bounds(top: float, bottom: float, tolerance: float) -> Tuple[float, float]:
    mid = (top + bottom) / 2
    zone_size = abs(top - bottom)
    pad = max(abs(mid) * tolerance, zone_size * tolerance)
    return top + pad, bottom - pad


def check_mtf_stack(
    htf_zones: List[Dict],
    ltf_zones: List[Dict],
    tolerance: Optional[float] = None,
) -> List[Dict]:
    """
    Check for Multi-Timeframe POI stacking.

    Returns stacked zones with combined metadata.
    """
    if tolerance is None:
        tolerance = CONFLUENCE.mtf_stack_tolerance

    stacked: List[Dict] = []

    for htf in htf_zones or []:
        htf_top = _coerce_float(htf.get("top", htf.get("overlap_top")))
        htf_bottom = _coerce_float(htf.get("bottom", htf.get("overlap_bottom")))
        if htf_top is None or htf_bottom is None or htf_top <= htf_bottom:
            continue

        htf_top_adj, htf_bottom_adj = _expand_bounds(htf_top, htf_bottom, tolerance)

        for ltf in ltf_zones or []:
            ltf_top = _coerce_float(ltf.get("top", ltf.get("overlap_top")))
            ltf_bottom = _coerce_float(ltf.get("bottom", ltf.get("overlap_bottom")))
            if ltf_top is None or ltf_bottom is None or ltf_top <= ltf_bottom:
                continue

            ltf_top_adj, ltf_bottom_adj = _expand_bounds(ltf_top, ltf_bottom, tolerance)

            overlap_top, overlap_bottom, overlap_pct = calculate_zone_overlap(
                htf_top_adj,
                htf_bottom_adj,
                ltf_top_adj,
                ltf_bottom_adj,
            )

            if overlap_pct > 0:
                stacked.append(
                    {
                        "htf_zone": htf,
                        "ltf_zone": ltf,
                        "entry_top": ltf_top,
                        "entry_bottom": ltf_bottom,
                        "overlap_percent": overlap_pct,
                        "grade": "A+++",
                        "score_bonus": CONFLUENCE.mtf_stack_bonus,
                    }
                )

    stacked.sort(key=lambda item: item.get("overlap_percent", 0), reverse=True)
    return stacked


def _is_unfilled_fvg(fvg: FairValueGap) -> bool:
    state = getattr(fvg, "fill_state", None)
    if isinstance(state, str):
        return state == "unfilled"
    if hasattr(state, "value"):
        return state.value == "unfilled"
    return False


def get_best_entry_zone(
    order_blocks: List[OrderBlock],
    fvgs: List[FairValueGap],
    direction: int,
    current_price: float,
    htf_zones: Optional[List[Dict]] = None,
    zone_registry: Optional[ZoneRegistry] = None,
    current_bar_index: Optional[object] = None,
) -> Optional[Dict]:
    """
    Get the best entry zone, prioritizing confluence.
    """
    confluence_zones = find_ob_fvg_confluence(
        order_blocks,
        fvgs,
        direction,
        current_price,
    )

    for best in confluence_zones:
        formed_index = _min_index(best.ob.index, best.fvg.index)
        mitigated_index = best.ob.mitigated_index or best.fvg.mitigated_index
        broken_index = best.ob.broken_index or best.fvg.broken_index

        if htf_zones and CONFLUENCE.mtf_stack_enabled:
            ltf_zones = [{"top": best.overlap_top, "bottom": best.overlap_bottom}]
            stacked = check_mtf_stack(htf_zones, ltf_zones)

            if stacked:
                stack = stacked[0]
                zone_id = f"mtf_stack:{best.ob.index}:{best.fvg.index}"
                if not _register_zone(
                    zone_registry,
                    zone_id,
                    "mtf_stack",
                    direction,
                    stack["entry_top"],
                    stack["entry_bottom"],
                    formed_index,
                    best.ob.touches,
                    mitigated_index,
                    broken_index,
                    current_bar_index,
                ):
                    continue
                return {
                    "id": zone_id,
                    "type": "mtf_stack",
                    "grade": "A+++",
                    "top": stack["entry_top"],
                    "bottom": stack["entry_bottom"],
                    "entry_level": (stack["entry_top"] + stack["entry_bottom"]) / 2,
                    "score": min(1.0, best.combined_score + stack["score_bonus"]),
                    "confluence": best,
                    "htf_zone": stack["htf_zone"],
                }

        zone_id = f"confluence:{best.ob.index}:{best.fvg.index}"
        if not _register_zone(
            zone_registry,
            zone_id,
            "confluence",
            direction,
            best.overlap_top,
            best.overlap_bottom,
            formed_index,
            best.ob.touches,
            mitigated_index,
            broken_index,
            current_bar_index,
        ):
            continue
        return {
            "id": zone_id,
            "type": "ob_fvg_confluence",
            "grade": "A++",
            "top": best.overlap_top,
            "bottom": best.overlap_bottom,
            "entry_level": best.midpoint,
            "score": best.combined_score,
            "ob": best.ob,
            "fvg": best.fvg,
        }

    extreme_obs = [
        ob for ob in order_blocks or []
        if ob.direction == direction and ob.ob_type == OBType.EXTREME and not ob.is_mitigated
    ]
    extreme_obs.sort(key=lambda ob: ob.score, reverse=True)
    for ob in extreme_obs:
        zone_id = f"ob:{direction}:{ob.index}:{ob.top:.5f}:{ob.bottom:.5f}"
        if not _register_zone(
            zone_registry,
            zone_id,
            "ob",
            direction,
            ob.top,
            ob.bottom,
            ob.index,
            ob.touches,
            ob.mitigated_index,
            ob.broken_index,
            current_bar_index,
        ):
            continue
        return {
            "id": zone_id,
            "type": "extreme_ob",
            "grade": "A+",
            "top": ob.top,
            "bottom": ob.bottom,
            "entry_level": ob.midpoint,
            "score": ob.score,
            "ob": ob,
        }

    fresh_fvgs = [
        fvg for fvg in fvgs or []
        if fvg.direction == direction and fvg.is_valid and _is_unfilled_fvg(fvg)
    ]
    fresh_fvgs.sort(key=lambda gap: gap.fill_percent)
    for fvg in fresh_fvgs:
        zone_id = f"fvg:{direction}:{fvg.index}:{fvg.top:.5f}:{fvg.bottom:.5f}"
        if not _register_zone(
            zone_registry,
            zone_id,
            "fvg",
            direction,
            fvg.top,
            fvg.bottom,
            fvg.index,
            0,
            fvg.mitigated_index,
            fvg.broken_index,
            current_bar_index,
        ):
            continue
        return {
            "id": zone_id,
            "type": "fresh_fvg",
            "grade": "A+",
            "top": fvg.top,
            "bottom": fvg.bottom,
            "entry_level": fvg.ce_level,
            "score": 0.7,
            "fvg": fvg,
        }

    valid_obs = [
        ob for ob in order_blocks or []
        if ob.direction == direction and ob.score >= 0.5 and not ob.is_mitigated
    ]
    valid_obs.sort(key=lambda ob: ob.score, reverse=True)
    for ob in valid_obs:
        zone_id = f"ob:{direction}:{ob.index}:{ob.top:.5f}:{ob.bottom:.5f}"
        if not _register_zone(
            zone_registry,
            zone_id,
            "ob",
            direction,
            ob.top,
            ob.bottom,
            ob.index,
            ob.touches,
            ob.mitigated_index,
            ob.broken_index,
            current_bar_index,
        ):
            continue
        return {
            "id": zone_id,
            "type": "order_block",
            "grade": "A",
            "top": ob.top,
            "bottom": ob.bottom,
            "entry_level": ob.midpoint,
            "score": ob.score,
            "ob": ob,
        }

    return None
