import pandas as pd

from fvg_detector import (
    calculate_fvg_fill_percent,
    get_valid_fvgs_df,
    fvgs_to_df,
    FairValueGap,
)
from zone_registry import ZoneRegistry


def test_fvg_fill_excludes_current_bar():
    ohlc = pd.DataFrame(
        [
            {"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0},
            {"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0},
            {"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0},
            {"open": 9.2, "high": 9.5, "low": 8.5, "close": 9.0},
            {"open": 9.3, "high": 9.4, "low": 8.6, "close": 9.1},
            {"open": 10.0, "high": 11.0, "low": 7.0, "close": 10.0},
        ]
    )

    fill = calculate_fvg_fill_percent(10.0, 8.0, ohlc, 2)
    assert abs(fill - 0.5) < 1e-6


def test_fvg_detector_filters_overfilled():
    ohlc = pd.DataFrame(
        [
            {"open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0},
            {"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0},
            {"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0},
            {"open": 9.2, "high": 9.95, "low": 9.05, "close": 9.4},
            {"open": 9.6, "high": 9.8, "low": 9.3, "close": 9.5},
            {"open": 10.0, "high": 10.2, "low": 9.7, "close": 10.0},
        ]
    )

    fvg_df = pd.DataFrame(
        [{"FVG": 1, "Top": 10.0, "Bottom": 9.0}],
        index=[2],
    )

    result = get_valid_fvgs_df(
        ohlc,
        direction=1,
        atr=2.0,
        max_fill_threshold=0.75,
        fvg_df=fvg_df,
        zone_registry=ZoneRegistry(),
        current_bar_index=5,
    )

    assert result.empty


def test_fvg_zone_id_and_dedup():
    ohlc = pd.DataFrame(
        [
            {"open": 10.0, "high": 10.2, "low": 9.8, "close": 10.0},
            {"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0},
            {"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0},
            {"open": 9.4, "high": 9.7, "low": 9.3, "close": 9.5},
            {"open": 9.6, "high": 9.8, "low": 9.4, "close": 9.7},
            {"open": 10.0, "high": 10.2, "low": 9.7, "close": 10.0},
        ]
    )

    fvg_df = pd.DataFrame(
        [{"FVG": 1, "Top": 10.0, "Bottom": 9.0}],
        index=[2],
    )

    registry = ZoneRegistry()
    result = get_valid_fvgs_df(
        ohlc,
        direction=1,
        atr=2.0,
        max_fill_threshold=0.9,
        fvg_df=fvg_df,
        zone_registry=registry,
        current_bar_index=5,
    )

    assert "ZoneId" in result.columns
    zone_id = result.iloc[0]["ZoneId"]
    registry.mark_signaled(zone_id, 5)

    result_after = get_valid_fvgs_df(
        ohlc,
        direction=1,
        atr=2.0,
        max_fill_threshold=0.9,
        fvg_df=fvg_df,
        zone_registry=registry,
        current_bar_index=5,
    )

    assert result_after.empty


def test_fvgs_to_df_contains_zone_id():
    fvg = FairValueGap(
        index=2,
        top=10.0,
        bottom=9.0,
        direction=1,
        size=1.0,
        ce_level=9.5,
        fill_percent=0.25,
        fill_state="partial",
        is_valid=True,
        mitigated_index=None,
        broken_index=None,
    )
    df = fvgs_to_df([fvg])
    assert df.iloc[0]["ZoneId"] == "fvg:1:2:10.00000:9.00000"
