import logging
from typing import Optional

import pandas as pd

logger = logging.getLogger(__name__)


def _infer_time_step(times: pd.Series) -> Optional[pd.Timedelta]:
    diffs = times.sort_values().diff().dropna()
    if diffs.empty:
        return None
    return diffs.median()


def align_ltf_to_htf(
    ltf: pd.DataFrame,
    htf: pd.DataFrame,
    time_col: str = "time",
) -> pd.DataFrame:
    """
    Trim LTF bars to the HTF time range to avoid boundary drift.
    Includes the full span of the most recent HTF bar.
    """
    if ltf is None or htf is None:
        return ltf
    if ltf.empty or htf.empty:
        return ltf
    if time_col not in ltf.columns or time_col not in htf.columns:
        return ltf

    ltf_time = pd.to_datetime(ltf[time_col], errors="coerce", utc=True)
    htf_time = pd.to_datetime(htf[time_col], errors="coerce", utc=True)

    if ltf_time.isna().all() or htf_time.isna().all():
        return ltf

    htf_time_clean = htf_time.dropna().sort_values()
    ltf_time_clean = ltf_time.dropna()

    if htf_time_clean.empty or ltf_time_clean.empty:
        return ltf

    first_htf = htf_time_clean.iloc[0]
    last_htf = htf_time_clean.iloc[-1]
    htf_step = _infer_time_step(htf_time_clean)
    last_htf_end = last_htf + htf_step if htf_step is not None else last_htf

    aligned = ltf.copy()
    aligned[time_col] = ltf_time
    aligned = aligned[(aligned[time_col] >= first_htf) & (aligned[time_col] < last_htf_end)]

    dropped = len(ltf) - len(aligned)
    if dropped > 0:
        logger.debug(
            f"Aligned LTF to HTF range: dropped {dropped} bars outside "
            f"{first_htf} - {last_htf_end}"
        )

    return aligned.reset_index(drop=True)
