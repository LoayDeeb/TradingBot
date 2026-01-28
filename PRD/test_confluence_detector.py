from config import OBType
from confluence_detector import (
    calculate_zone_overlap,
    find_ob_fvg_confluence,
    check_mtf_stack,
    get_best_entry_zone,
)
from order_block_detector import OrderBlock
from fvg_detector import FairValueGap


def _make_ob(index: int, top: float, bottom: float, score: float) -> OrderBlock:
    return OrderBlock(
        index=index,
        top=top,
        bottom=bottom,
        direction=1,
        ob_type=OBType.REGULAR,
        score=score,
        touches=0,
        is_mitigated=False,
        displacement_index=None,
        mitigated_index=None,
        broken_index=None,
    )


def _make_fvg(index: int, top: float, bottom: float) -> FairValueGap:
    return FairValueGap(
        index=index,
        top=top,
        bottom=bottom,
        direction=1,
        size=top - bottom,
        ce_level=(top + bottom) / 2,
        fill_percent=0.0,
        fill_state="unfilled",
        is_valid=True,
        mitigated_index=None,
        broken_index=None,
    )


def test_calculate_zone_overlap():
    overlap_top, overlap_bottom, overlap_pct = calculate_zone_overlap(
        110.0, 100.0, 105.0, 95.0
    )
    assert overlap_top == 105.0
    assert overlap_bottom == 100.0
    assert abs(overlap_pct - 0.5) < 1e-6


def test_find_ob_fvg_confluence_overlap_and_sort():
    ob_high = _make_ob(1, 110.0, 100.0, score=0.9)
    ob_low = _make_ob(2, 109.0, 101.0, score=0.6)
    fvg = _make_fvg(3, 108.0, 102.0)

    results = find_ob_fvg_confluence(
        [ob_low, ob_high],
        [fvg],
        direction=1,
        current_price=105.0,
        overlap_threshold=0.2,
    )

    assert len(results) == 2
    assert results[0].ob == ob_high
    assert results[0].grade == "A++"


def test_check_mtf_stack_overlap():
    htf_zones = [{"top": 110.0, "bottom": 100.0}]
    ltf_zones = [{"top": 108.0, "bottom": 102.0}]

    stacked = check_mtf_stack(htf_zones, ltf_zones, tolerance=0.0)

    assert len(stacked) == 1
    assert stacked[0]["grade"] == "A+++"


def test_get_best_entry_zone_prefers_mtf_stack():
    ob = _make_ob(1, 110.0, 100.0, score=0.8)
    fvg = _make_fvg(2, 108.0, 102.0)
    htf_zones = [{"top": 112.0, "bottom": 98.0}]

    best = get_best_entry_zone(
        [ob],
        [fvg],
        direction=1,
        current_price=105.0,
        htf_zones=htf_zones,
    )

    assert best is not None
    assert best["grade"] == "A+++"
    assert best["type"] == "mtf_stack"


def test_get_best_entry_zone_fallback_extreme_ob():
    ob = _make_ob(1, 110.0, 100.0, score=0.7)
    ob.ob_type = OBType.EXTREME

    best = get_best_entry_zone(
        [ob],
        [],
        direction=1,
        current_price=105.0,
    )

    assert best is not None
    assert best["grade"] == "A+"
    assert best["type"] == "extreme_ob"
