import pytest

from config import PREMIUM_DISCOUNT, get_swing_length
from premium_discount import resolve_dealing_range, classify_price_position, validate_price_in_zone
from smc_detector import get_swing_points
from snapshot_utils import load_mt5_snapshot


def test_entry_price_validation_against_mt5_snapshot():
    meta, frames = load_mt5_snapshot()
    htf = frames["htf"]
    ltf = frames["ltf"]

    htf_swing = get_swing_points(htf, get_swing_length(meta["timeframes"]["htf"]))
    ltf_swing = get_swing_points(ltf, get_swing_length(meta["timeframes"]["ltf"]))

    dealing_range = resolve_dealing_range(
        htf_ohlc=htf,
        htf_swing_hl=htf_swing,
        ltf_ohlc=ltf,
        ltf_swing_hl=ltf_swing,
        structure_details=None,
    )
    if dealing_range is None:
        pytest.skip("No dealing range available from MT5 snapshot.")

    current_price = float(ltf["close"].iloc[-1])
    current_zone, _ = classify_price_position(current_price, dealing_range)
    if current_zone == "equilibrium":
        pytest.skip("Current price in equilibrium; entry-vs-current check not meaningful.")

    range_low = dealing_range.range_low
    range_size = dealing_range.range_size
    discount_price = range_low + range_size * (PREMIUM_DISCOUNT.discount_threshold * 0.5)
    premium_price = range_low + range_size * ((PREMIUM_DISCOUNT.premium_threshold + 1.0) / 2.0)

    entry_wrong = discount_price if current_zone == "premium" else premium_price
    entry_right = premium_price if current_zone == "premium" else discount_price

    valid_wrong, _ = validate_price_in_zone(entry_wrong, current_zone, dealing_range)
    valid_right, _ = validate_price_in_zone(entry_right, current_zone, dealing_range)

    assert valid_wrong is False
    assert valid_right is True
