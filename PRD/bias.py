import pandas as pd
from typing import Optional
from smc_detector import get_swing_points, get_structure_breaks


def get_htf_bias(
    ohlc: pd.DataFrame,
    precomputed_bos_choch: Optional[pd.DataFrame] = None
) -> int:
    """
    Determine HTF (Higher Timeframe) bias based on BOS direction.

    Args:
        ohlc: OHLC DataFrame for the higher timeframe
        precomputed_bos_choch: Optional pre-computed BOS/CHoCH DataFrame
            to avoid redundant calculations when MTFAnalysis already has it

    Returns:
        1 for bullish bias, -1 for bearish bias, 0 for neutral
    """
    if ohlc is None or ohlc.empty:
        return 0

    # Use pre-computed data if available, otherwise calculate
    if precomputed_bos_choch is not None:
        bos_choch = precomputed_bos_choch
    else:
        swing_hl = get_swing_points(ohlc)
        if swing_hl is None or swing_hl.empty:
            return 0
        bos_choch = get_structure_breaks(ohlc, swing_hl)

    if bos_choch is None or bos_choch.empty or 'BOS' not in bos_choch.columns:
        return 0

    bos_series = bos_choch['BOS'].dropna()

    if bos_series.empty:
        return 0

    latest_bos = bos_series.iloc[-1]

    # Guard against NaN values that might slip through
    if pd.isna(latest_bos):
        return 0

    if latest_bos > 0:
        return 1
    elif latest_bos < 0:
        return -1
    else:
        return 0
