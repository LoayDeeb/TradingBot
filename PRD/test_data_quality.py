from data_quality import normalize_ohlc
from snapshot_utils import load_mt5_snapshot


def test_normalize_ohlc_mt5_snapshot_is_clean():
    _, frames = load_mt5_snapshot()
    ltf = frames["ltf"]

    result = normalize_ohlc(ltf, context="MT5 snapshot")

    assert result.stats["invalid_time_dropped"] == 0
    assert result.stats["duplicates_dropped"] == 0
    assert result.stats["nan_rows_dropped"] == 0
    assert result.stats["nan_filled"] == 0
    assert not result.df["time"].isna().any()
    assert result.df["time"].dt.tz is not None
    assert result.df["time"].is_monotonic_increasing
    assert not result.df[["open", "high", "low", "close"]].isna().any().any()
