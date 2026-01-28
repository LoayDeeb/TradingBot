import pandas as pd
import pytest

from config import SMC_FVG_PARTIAL_FILL_THRESHOLD
from entry import _check_fvg_fill_percentage, _is_zone_mitigated
from smc_detector import get_fvg
from snapshot_utils import load_mt5_snapshot


def _manual_fvg_fill_excluding_current(
    ohlc: pd.DataFrame,
    fvg_top: float,
    fvg_bottom: float,
    fvg_index,
) -> float | None:
    if fvg_index not in ohlc.index:
        return None

    fvg_range = fvg_top - fvg_bottom
    if fvg_range <= 0:
        return 1.0

    zone_pos = ohlc.index.get_loc(fvg_index)
    subsequent = ohlc.iloc[zone_pos + 1:-1]
    if subsequent.empty:
        return 0.0

    max_fill = 0.0
    for _, bar in subsequent.iterrows():
        bar_low = bar.get("low", bar.get("Low"))
        bar_high = bar.get("high", bar.get("High"))
        if pd.isna(bar_low) or pd.isna(bar_high):
            continue
        overlap_top = min(bar_high, fvg_top)
        overlap_bottom = max(bar_low, fvg_bottom)
        if overlap_top > overlap_bottom:
            max_fill = max(max_fill, overlap_top - overlap_bottom)

    return min(1.0, max_fill / fvg_range)


def test_entry_fvg_fill_excludes_current_bar_mt5():
    _, frames = load_mt5_snapshot()
    ohlc = frames["ltf"]
    fvg_df = get_fvg(ohlc)
    if fvg_df.empty or "FVG" not in fvg_df.columns:
        pytest.skip("No FVGs in MT5 snapshot.")

    candidates = fvg_df[fvg_df["FVG"] != 0]
    if candidates.empty:
        pytest.skip("No active FVGs in MT5 snapshot.")

    row = candidates.iloc[0]
    fvg_top = float(row["Top"])
    fvg_bottom = float(row["Bottom"])
    fvg_index = row.name

    manual_fill = _manual_fvg_fill_excluding_current(ohlc, fvg_top, fvg_bottom, fvg_index)
    if manual_fill is None:
        pytest.skip("FVG index not aligned with OHLC.")

    fill = _check_fvg_fill_percentage(fvg_top, fvg_bottom, ohlc, fvg_index)
    assert abs(fill - manual_fill) < 1e-9


def test_entry_fvg_partial_mitigation_threshold_mt5():
    _, frames = load_mt5_snapshot()
    ohlc = frames["ltf"]
    fvg_df = get_fvg(ohlc)
    if fvg_df.empty or "MitigatedIndex" not in fvg_df.columns:
        pytest.skip("No mitigation data in MT5 snapshot.")

    mitigated = fvg_df.copy()
    mitigated["MitigatedIndex"] = pd.to_numeric(mitigated["MitigatedIndex"], errors="coerce")
    mitigated = mitigated[mitigated["MitigatedIndex"] > 0]
    if mitigated.empty:
        pytest.skip("No mitigated FVGs in MT5 snapshot.")

    row = mitigated.iloc[0]
    fvg_top = float(row["Top"])
    fvg_bottom = float(row["Bottom"])
    fvg_index = row.name

    fill = _check_fvg_fill_percentage(fvg_top, fvg_bottom, ohlc, fvg_index)
    current_bar_index = ohlc.index[-1]

    mitigated_result = _is_zone_mitigated(
        row,
        current_bar_index,
        fully_mitigated_only=True,
        is_fvg=True,
        fill_percentage=fill,
    )

    if fill >= SMC_FVG_PARTIAL_FILL_THRESHOLD:
        assert mitigated_result is True
    else:
        assert mitigated_result is False
