import pandas as pd
import logging
from smartmoneyconcepts import smc
from config import SMC_CLOSE_BREAK_ONLY, SMC_LIQUIDITY_RANGE_PERCENT

logger = logging.getLogger(__name__)


def _ensure_volume_column(ohlc: pd.DataFrame) -> pd.DataFrame:
    """
    Ensure OHLC DataFrame has a 'volume' column.

    The smartmoneyconcepts library may require volume data for some calculations.
    If volume is missing, we add a dummy column with zeros to prevent errors.
    This is safe because SMC calculations primarily use price data.
    """
    if 'volume' not in ohlc.columns:
        ohlc = ohlc.copy()
        ohlc['volume'] = 0
    return ohlc


def get_swing_points(ohlc: pd.DataFrame, swing_length: int = 10) -> pd.DataFrame:
    try:
        ohlc = _ensure_volume_column(ohlc)
        swing_hl = smc.swing_highs_lows(ohlc, swing_length)
        return swing_hl if swing_hl is not None else pd.DataFrame()
    except Exception as e:
        logger.warning(f"Error getting swing points: {e}")
        return pd.DataFrame()


def get_structure_breaks(ohlc: pd.DataFrame, swing_hl: pd.DataFrame, close_break: bool = None) -> pd.DataFrame:
    """
    Get BOS (Break of Structure) and CHoCH (Change of Character) events.
    
    Args:
        ohlc: OHLC DataFrame
        swing_hl: Swing high/low DataFrame
        close_break: If True, require close to break level. If False, wick can break.
                     Defaults to SMC_CLOSE_BREAK_ONLY from config.
    
    Returns:
        DataFrame with BOS and CHOCH columns
    """
    if close_break is None:
        close_break = SMC_CLOSE_BREAK_ONLY
    
    try:
        ohlc = _ensure_volume_column(ohlc)
        bos_choch = smc.bos_choch(ohlc, swing_hl, close_break=close_break)
        return bos_choch if bos_choch is not None else pd.DataFrame()
    except Exception as e:
        logger.warning(f"Error getting structure breaks: {e}")
        return pd.DataFrame()


def get_order_blocks(ohlc: pd.DataFrame, swing_hl: pd.DataFrame) -> pd.DataFrame:
    try:
        ohlc = _ensure_volume_column(ohlc)
        ob = smc.ob(ohlc, swing_hl)
        return ob if ob is not None else pd.DataFrame()
    except Exception as e:
        logger.warning(f"Error getting order blocks: {e}")
        return pd.DataFrame()


def get_fvg(ohlc: pd.DataFrame) -> pd.DataFrame:
    try:
        ohlc = _ensure_volume_column(ohlc)
        fvg = smc.fvg(ohlc, join_consecutive=True)
        return fvg if fvg is not None else pd.DataFrame()
    except Exception as e:
        logger.warning(f"Error getting FVG: {e}")
        return pd.DataFrame()


def get_liquidity(ohlc: pd.DataFrame, swing_hl: pd.DataFrame, range_percent: float = None) -> pd.DataFrame:
    """
    Detect liquidity pools (clusters of stop losses) near swing points.
    
    Args:
        ohlc: OHLC DataFrame
        swing_hl: Swing high/low DataFrame
        range_percent: Distance from swing level to consider as liquidity pool.
                       Defaults to SMC_LIQUIDITY_RANGE_PERCENT from config.
    
    Returns:
        DataFrame with Liquidity and Swept columns
    """
    if range_percent is None:
        range_percent = SMC_LIQUIDITY_RANGE_PERCENT
    
    try:
        ohlc = _ensure_volume_column(ohlc)
        liquidity = smc.liquidity(ohlc, swing_hl, range_percent=range_percent)
        return liquidity if liquidity is not None else pd.DataFrame()
    except Exception as e:
        logger.warning(f"Error getting liquidity: {e}")
        return pd.DataFrame()
