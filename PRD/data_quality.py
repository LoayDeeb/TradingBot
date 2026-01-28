from dataclasses import dataclass
from typing import Dict, List, Optional

import pandas as pd


@dataclass
class NormalizationResult:
    df: pd.DataFrame
    issues: List[str]
    stats: Dict[str, int]


def normalize_ohlc(
    df: pd.DataFrame,
    context: str = "",
    enforce_utc: bool = True,
    sort_ascending: bool = True,
    drop_invalid_time: bool = True,
    drop_duplicates: bool = True,
    fill_na_method: str = "ffill_bfill",
    required_columns: Optional[List[str]] = None,
) -> NormalizationResult:
    """
    Normalize OHLC data to make downstream logic deterministic.

    Steps:
    - Lowercase columns
    - Validate required columns (open/high/low/close)
    - Normalize time to UTC and drop invalid timestamps
    - Sort ascending and de-duplicate on time
    - Fill NaNs in required OHLC columns
    """
    if required_columns is None:
        required_columns = ["open", "high", "low", "close"]

    issues: List[str] = []
    stats: Dict[str, int] = {
        "rows_before": 0,
        "rows_after": 0,
        "invalid_time_dropped": 0,
        "duplicates_dropped": 0,
        "nan_filled": 0,
        "nan_rows_dropped": 0,
    }

    if df is None or df.empty:
        issues.append("empty dataframe")
        return NormalizationResult(df if df is not None else pd.DataFrame(), issues, stats)

    working = df.copy()
    stats["rows_before"] = len(working)

    working.columns = [str(col).lower() for col in working.columns]

    missing = [col for col in required_columns if col not in working.columns]
    if missing:
        ctx = f" ({context})" if context else ""
        raise ValueError(f"Missing required OHLC columns{ctx}: {', '.join(missing)}")

    if "time" in working.columns:
        working["time"] = pd.to_datetime(working["time"], errors="coerce", utc=enforce_utc)
        if drop_invalid_time:
            invalid_mask = working["time"].isna()
            if invalid_mask.any():
                invalid_count = int(invalid_mask.sum())
                stats["invalid_time_dropped"] = invalid_count
                working = working.loc[~invalid_mask]
                issues.append(f"dropped {invalid_count} invalid time rows")

        if drop_duplicates:
            before = len(working)
            working = working.drop_duplicates(subset=["time"], keep="last")
            stats["duplicates_dropped"] = before - len(working)

        if sort_ascending:
            working = working.sort_values("time")

    if sort_ascending and "time" not in working.columns:
        working = working.sort_index()

    if fill_na_method == "ffill_bfill":
        for col in required_columns:
            if working[col].isna().any():
                before_na = int(working[col].isna().sum())
                working[col] = working[col].ffill().bfill()
                after_na = int(working[col].isna().sum())
                stats["nan_filled"] += max(before_na - after_na, 0)

    remaining_nans = [col for col in required_columns if working[col].isna().any()]
    if remaining_nans:
        before = len(working)
        working = working.dropna(subset=required_columns)
        dropped = before - len(working)
        stats["nan_rows_dropped"] = dropped
        issues.append(
            f"dropped {dropped} rows with remaining NaNs in {', '.join(remaining_nans)}"
        )

    working = working.reset_index(drop=True)
    stats["rows_after"] = len(working)

    return NormalizationResult(working, issues, stats)
