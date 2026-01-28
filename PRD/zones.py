from typing import Literal, Optional, Tuple
import math

from config import PREMIUM_DISCOUNT


# Premium/Discount Zone Thresholds (config-driven)
PREMIUM_THRESHOLD = PREMIUM_DISCOUNT.premium_threshold
DISCOUNT_THRESHOLD = PREMIUM_DISCOUNT.discount_threshold

# ICT Optimal Trade Entry (OTE) Zone - Fibonacci retracement levels
OTE_FIB_START = 0.62  # 62% retracement
OTE_FIB_END = 0.79    # 79% retracement
OTE_FIB_OPTIMAL = 0.705  # 70.5% - the sweet spot


def calculate_equilibrium(swing_high: float, swing_low: float) -> Optional[float]:
    """
    Calculate the equilibrium level (50%) between swing high and swing low.

    Args:
        swing_high: The swing high price level
        swing_low: The swing low price level

    Returns:
        The equilibrium price level (50% between high and low), or None if inputs are invalid
    """
    # Validate inputs for None/non-numeric, NaN, and infinity
    try:
        swing_high = float(swing_high)
        swing_low = float(swing_low)
    except (TypeError, ValueError):
        return None
    if math.isnan(swing_high) or math.isnan(swing_low):
        return None
    if math.isinf(swing_high) or math.isinf(swing_low):
        return None

    # Validate swing range is valid (high should be >= low)
    if swing_high < swing_low:
        return None

    return (swing_high + swing_low) / 2


def calculate_price_position(
    current_price: float,
    swing_high: float,
    swing_low: float
) -> Optional[float]:
    """
    Calculate where the current price sits within the swing range as a percentage.

    Args:
        current_price: The current market price
        swing_high: The swing high price level
        swing_low: The swing low price level

    Returns:
        Position as decimal (0.0 = at swing low, 1.0 = at swing high)
        Returns None if inputs are invalid
    """
    try:
        current_price = float(current_price)
        swing_high = float(swing_high)
        swing_low = float(swing_low)
    except (TypeError, ValueError):
        return None

    for val in [current_price, swing_high, swing_low]:
        if math.isnan(val) or math.isinf(val):
            return None

    swing_range = swing_high - swing_low
    if swing_range <= 0:
        return None

    return (current_price - swing_low) / swing_range


def get_zone(
    current_price: float,
    equilibrium: Optional[float],
    swing_high: float,
    swing_low: float
) -> Literal['premium', 'discount', 'equilibrium']:
    """
    Determine if current price is in premium, discount, or equilibrium zone.

    ICT Zone Definitions (config-driven):
    - Premium Zone: Above premium threshold (sell zone)
    - Discount Zone: Below discount threshold (buy zone)
    - Equilibrium Zone: Between thresholds

    Args:
        current_price: The current market price
        equilibrium: The equilibrium level (50%), or None if invalid
        swing_high: The swing high price level
        swing_low: The swing low price level

    Returns:
        'premium' if price is above 70% of range (sell zone)
        'discount' if price is below 30% of range (buy zone)
        'equilibrium' if price is in 30-70% range or inputs invalid
    """
    # Guard against invalid equilibrium
    if equilibrium is None:
        return 'equilibrium'

    # Guard against None/non-numeric, NaN, and infinity values in all numeric inputs
    try:
        current_price = float(current_price)
        equilibrium = float(equilibrium)
        swing_high = float(swing_high)
        swing_low = float(swing_low)
    except (TypeError, ValueError):
        return 'equilibrium'
    for val in [current_price, equilibrium, swing_high, swing_low]:
        if math.isnan(val) or math.isinf(val):
            return 'equilibrium'

    # Edge case: swing_high == swing_low means no valid range
    if swing_high == swing_low:
        return 'equilibrium'

    # Calculate price position within range (0.0 to 1.0)
    price_position = calculate_price_position(current_price, swing_high, swing_low)
    if price_position is None:
        return 'equilibrium'

    # Apply ICT zone thresholds
    if price_position >= PREMIUM_THRESHOLD:
        return 'premium'
    if price_position <= DISCOUNT_THRESHOLD:
        return 'discount'
    return 'equilibrium'


def calculate_ote_zone(
    swing_high: float,
    swing_low: float,
    direction: int
) -> Optional[Tuple[float, float, float]]:
    """
    Calculate the Optimal Trade Entry (OTE) zone based on Fibonacci retracements.

    ICT OTE Zone: 62% - 79% retracement of the impulse move.
    This is where institutional orders typically cluster.

    For LONG trades (direction=1):
        After an impulse UP, we wait for price to retrace DOWN into OTE
        OTE is 62-79% retracement from the high (measuring down from high)

    For SHORT trades (direction=-1):
        After an impulse DOWN, we wait for price to retrace UP into OTE
        OTE is 62-79% retracement from the low (measuring up from low)

    Args:
        swing_high: The swing high of the impulse move
        swing_low: The swing low of the impulse move
        direction: 1 for long setup, -1 for short setup

    Returns:
        Tuple of (ote_top, ote_bottom, ote_optimal) price levels
        Returns None if inputs are invalid
    """
    try:
        swing_high = float(swing_high)
        swing_low = float(swing_low)
    except (TypeError, ValueError):
        return None

    for val in [swing_high, swing_low]:
        if math.isnan(val) or math.isinf(val):
            return None

    if direction not in (1, -1):
        return None

    swing_range = swing_high - swing_low
    if swing_range <= 0:
        return None

    if direction == 1:
        # LONG setup: After impulse UP, price retraces DOWN
        # Fibonacci retracement measured from the HIGH going down
        # 62% retracement = high - (range * 0.62)
        ote_top = swing_high - (swing_range * OTE_FIB_START)      # 62% = top of OTE
        ote_bottom = swing_high - (swing_range * OTE_FIB_END)     # 79% = bottom of OTE
        ote_optimal = swing_high - (swing_range * OTE_FIB_OPTIMAL)  # 70.5% = sweet spot
    else:
        # SHORT setup: After impulse DOWN, price retraces UP
        # Fibonacci retracement measured from the LOW going up
        # 62% retracement = low + (range * 0.62)
        ote_bottom = swing_low + (swing_range * OTE_FIB_START)    # 62% = bottom of OTE
        ote_top = swing_low + (swing_range * OTE_FIB_END)         # 79% = top of OTE
        ote_optimal = swing_low + (swing_range * OTE_FIB_OPTIMAL)  # 70.5% = sweet spot

    return (ote_top, ote_bottom, ote_optimal)


def is_price_in_ote(
    current_price: float,
    swing_high: float,
    swing_low: float,
    direction: int
) -> bool:
    """
    Check if current price is within the Optimal Trade Entry zone.

    Args:
        current_price: The current market price
        swing_high: The swing high of the impulse
        swing_low: The swing low of the impulse
        direction: 1 for long setup, -1 for short setup

    Returns:
        True if price is within OTE zone
    """
    ote = calculate_ote_zone(swing_high, swing_low, direction)
    if ote is None:
        return False

    ote_top, ote_bottom, _ = ote

    try:
        current_price = float(current_price)
    except (TypeError, ValueError):
        return False

    if math.isnan(current_price) or math.isinf(current_price):
        return False

    # Check if price is within OTE bounds
    return ote_bottom <= current_price <= ote_top
