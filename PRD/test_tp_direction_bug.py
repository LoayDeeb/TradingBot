"""
Test to verify the TP direction bug fix.

The bug: For SELL trades, opposing_fvg targets above entry were being 
selected as TP1, resulting in invalid TP (wrong direction).

Root cause: When selecting the target edge from opposing zones:
- For SELL, we get 'top' of bullish opposing zones (below entry)
- But if the zone spans across entry, the 'top' could be above entry
- The _is_valid_tp check should filter these out
"""

import pandas as pd
import math
from typing import Dict, List, Optional, Tuple

# Import the actual functions
from risk_management import calculate_tp, _is_valid_tp
from config import TPMode, STRUCTURE_TP_SOURCES, LIQUIDITY_TP_SOURCES


def test_is_valid_tp_for_sell():
    """Test that _is_valid_tp correctly rejects prices above entry for SELL."""
    entry = 49160.70
    direction = -1  # SELL
    
    # Invalid targets (above entry for SELL)
    invalid_targets = [49532.78, 49500.00, 49200.00, 49161.00]
    for target in invalid_targets:
        result = _is_valid_tp(target, entry, direction)
        assert not result, f"_is_valid_tp({target}, {entry}, {direction}) should be False but got {result}"
        print(f"✓ _is_valid_tp({target}) correctly returned False for SELL")
    
    # Valid targets (below entry for SELL)
    valid_targets = [49059.22, 48763.00, 48885.95, 49000.00]
    for target in valid_targets:
        result = _is_valid_tp(target, entry, direction)
        assert result, f"_is_valid_tp({target}, {entry}, {direction}) should be True but got {result}"
        print(f"✓ _is_valid_tp({target}) correctly returned True for SELL")


def test_calculate_tp_sell_direction():
    """Test that calculate_tp returns valid TP targets for SELL trades."""
    entry = 49160.70
    direction = -1  # SELL
    
    # Create mock opposing zones - some valid (below entry), some invalid (above entry)
    opposing_zones = {
        'order_blocks': [
            {'price': 48900.0, 'top': 48950.0, 'bottom': 48850.0},  # Valid: below entry
            {'price': 49400.0, 'top': 49450.0, 'bottom': 49350.0},  # Invalid: above entry
        ],
        'fvgs': [
            {'price': 48800.0, 'top': 48850.0, 'bottom': 48750.0},  # Valid: below entry
            # Problematic case: zone mid is below entry but top is above
            {'price': 49100.0, 'top': 49532.78, 'bottom': 48667.22},  # Invalid top!
        ]
    }
    
    # Create minimal swing_levels and liquidity_levels DataFrames
    swing_levels = pd.DataFrame({'HighLow': [0]})
    liquidity_levels = pd.DataFrame({'Level': [49059.22, 48763.00], 'Swept': [0, 0]})
    
    # Create minimal OHLC for ATR calculation
    ohlc = pd.DataFrame({
        'high': [49200.0] * 20,
        'low': [49000.0] * 20,
        'close': [49100.0] * 20,
    })
    
    tp1, tp2, tp1_source, tp2_source = calculate_tp(
        entry=entry,
        swing_levels=swing_levels,
        liquidity_levels=liquidity_levels,
        direction=direction,
        ohlc=ohlc,
        opposing_zones=opposing_zones,
        tp_mode=TPMode.SMC
    )
    
    print(f"\nSELL Trade TP Results:")
    print(f"Entry: {entry}")
    print(f"TP1: {tp1} ({tp1_source})")
    print(f"TP2: {tp2} ({tp2_source})")
    
    # Verify TP1 is BELOW entry for SELL
    assert tp1 < entry, f"TP1 ({tp1}) should be below entry ({entry}) for SELL trade"
    print(f"✓ TP1 {tp1} is correctly below entry {entry}")
    
    # Verify TP2 is BELOW entry for SELL
    assert tp2 < entry, f"TP2 ({tp2}) should be below entry ({entry}) for SELL trade"
    print(f"✓ TP2 {tp2} is correctly below entry {entry}")
    
    # Verify TP2 is further from entry than TP1 (for SELL, TP2 < TP1 < entry)
    assert tp2 < tp1, f"TP2 ({tp2}) should be further below than TP1 ({tp1}) for SELL"
    print(f"✓ TP2 {tp2} is further below than TP1 {tp1}")


def test_calculate_tp_buy_direction():
    """Test that calculate_tp returns valid TP targets for BUY trades."""
    entry = 49160.70
    direction = 1  # BUY
    
    # Create mock opposing zones
    opposing_zones = {
        'order_blocks': [
            {'price': 49400.0, 'top': 49450.0, 'bottom': 49350.0},  # Valid: above entry
            {'price': 48900.0, 'top': 48950.0, 'bottom': 48850.0},  # Invalid: below entry
        ],
        'fvgs': [
            {'price': 49600.0, 'top': 49650.0, 'bottom': 49550.0},  # Valid: above entry
        ]
    }
    
    swing_levels = pd.DataFrame({'HighLow': [0]})
    liquidity_levels = pd.DataFrame({'Level': [49500.0, 49800.0], 'Swept': [0, 0]})
    
    ohlc = pd.DataFrame({
        'high': [49200.0] * 20,
        'low': [49000.0] * 20,
        'close': [49100.0] * 20,
    })
    
    tp1, tp2, tp1_source, tp2_source = calculate_tp(
        entry=entry,
        swing_levels=swing_levels,
        liquidity_levels=liquidity_levels,
        direction=direction,
        ohlc=ohlc,
        opposing_zones=opposing_zones,
        tp_mode=TPMode.SMC
    )
    
    print(f"\nBUY Trade TP Results:")
    print(f"Entry: {entry}")
    print(f"TP1: {tp1} ({tp1_source})")
    print(f"TP2: {tp2} ({tp2_source})")
    
    # Verify TP1 is ABOVE entry for BUY
    assert tp1 > entry, f"TP1 ({tp1}) should be above entry ({entry}) for BUY trade"
    print(f"✓ TP1 {tp1} is correctly above entry {entry}")
    
    # Verify TP2 is ABOVE entry for BUY
    assert tp2 > entry, f"TP2 ({tp2}) should be above entry ({entry}) for BUY trade"
    print(f"✓ TP2 {tp2} is correctly above entry {entry}")
    
    # Verify TP2 is further from entry than TP1 (for BUY, entry < TP1 < TP2)
    assert tp2 > tp1, f"TP2 ({tp2}) should be further above than TP1 ({tp1}) for BUY"
    print(f"✓ TP2 {tp2} is further above than TP1 {tp1}")


def test_distance_from_entry_filtering():
    """Test that the _distance_from_entry filter correctly handles direction."""
    entry = 49160.70
    
    # Helper matching the one in calculate_tp
    def _distance_from_entry(price: float, direction: int) -> float:
        return (price - entry) if direction == 1 else (entry - price)
    
    # For SELL: prices below entry should have POSITIVE distance
    direction = -1
    below_price = 49059.22
    above_price = 49532.78
    
    below_dist = _distance_from_entry(below_price, direction)
    above_dist = _distance_from_entry(above_price, direction)
    
    assert below_dist > 0, f"Distance for {below_price} should be positive for SELL, got {below_dist}"
    assert above_dist < 0, f"Distance for {above_price} should be negative for SELL, got {above_dist}"
    print(f"✓ SELL: below entry {below_price} has positive distance {below_dist:.2f}")
    print(f"✓ SELL: above entry {above_price} has negative distance {above_dist:.2f}")
    
    # For BUY: prices above entry should have POSITIVE distance  
    direction = 1
    below_dist = _distance_from_entry(below_price, direction)
    above_dist = _distance_from_entry(above_price, direction)
    
    assert below_dist < 0, f"Distance for {below_price} should be negative for BUY, got {below_dist}"
    assert above_dist > 0, f"Distance for {above_price} should be positive for BUY, got {above_dist}"
    print(f"✓ BUY: below entry {below_price} has negative distance {below_dist:.2f}")
    print(f"✓ BUY: above entry {above_price} has positive distance {above_dist:.2f}")


if __name__ == "__main__":
    print("=" * 60)
    print("Testing TP Direction Bug Fix")
    print("=" * 60)
    
    print("\n1. Testing _is_valid_tp for SELL trades:")
    test_is_valid_tp_for_sell()
    
    print("\n2. Testing _distance_from_entry filtering:")
    test_distance_from_entry_filtering()
    
    print("\n3. Testing calculate_tp for SELL trades:")
    test_calculate_tp_sell_direction()
    
    print("\n4. Testing calculate_tp for BUY trades:")
    test_calculate_tp_buy_direction()
    
    print("\n" + "=" * 60)
    print("All tests passed!")
    print("=" * 60)
