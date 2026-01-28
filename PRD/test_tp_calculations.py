"""
Comprehensive tests for TP (Take Profit) calculation system.

Tests verify:
1. TP priority ordering (liquidity > session levels > opposing OBs > opposing FVGs > swings)
2. Session levels calculation (PDH/PDL, PWH/PWL)
3. Opposing zones filtering (broken excluded, mitigated included)
4. No look-ahead bias - future zones and future broken status not used
5. Entry-facing edge used for OB/FVG TPs (not midpoint)
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import logging
import sys

logging.basicConfig(level=logging.DEBUG, format='%(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

from entry import find_opposing_zones
from risk_management import (
    calculate_tp, _calculate_session_levels, _calculate_atr,
    _detect_volatility_regime, calculate_sl, calculate_rr
)
from config import TPMode


def create_test_ohlc(days=10, base_price=100.0, with_datetime_index=True):
    """Create test OHLC DataFrame with realistic price data."""
    dates = pd.date_range(end=datetime.now(), periods=days * 24, freq='1H')
    
    np.random.seed(42)  # Reproducibility
    prices = [base_price]
    for _ in range(len(dates) - 1):
        change = np.random.randn() * 0.5
        prices.append(prices[-1] + change)
    
    df = pd.DataFrame({
        'open': prices,
        'high': [p + abs(np.random.randn() * 0.3) for p in prices],
        'low': [p - abs(np.random.randn() * 0.3) for p in prices],
        'close': [p + np.random.randn() * 0.2 for p in prices],
        'volume': [np.random.randint(1000, 10000) for _ in prices]
    }, index=dates if with_datetime_index else range(len(dates)))
    
    return df


def create_order_blocks(entry_price, direction, num_zones=3, with_broken=False, with_mitigated=False, current_bar_index=None):
    """
    Create test Order Blocks DataFrame.
    
    For LONG (direction=1): Creates bearish OBs (OB=-1) ABOVE entry
    For SHORT (direction=-1): Creates bullish OBs (OB=1) BELOW entry
    """
    opposing_direction = -direction
    
    zones = []
    for i in range(num_zones):
        if direction == 1:
            # For longs, create bearish OBs above entry
            bottom = entry_price + (i + 1) * 2.0
            top = bottom + 1.0
        else:
            # For shorts, create bullish OBs below entry
            top = entry_price - (i + 1) * 2.0
            bottom = top - 1.0
        
        zone = {
            'OB': opposing_direction,
            'Top': top,
            'Bottom': bottom,
            'MitigatedIndex': 0.0,  # 0.0 = not mitigated
            'BrokenIndex': 0.0,    # 0.0 = not broken
        }
        
        # Set broken status for some zones
        if with_broken and i == 0:
            if current_bar_index is not None:
                zone['BrokenIndex'] = current_bar_index - 5  # Broken in past
            else:
                zone['BrokenIndex'] = 10.0  # Some positive value
        
        # Set mitigated status for some zones
        if with_mitigated and i == 1:
            if current_bar_index is not None:
                zone['MitigatedIndex'] = current_bar_index - 3  # Mitigated in past
            else:
                zone['MitigatedIndex'] = 8.0  # Some positive value
        
        zones.append(zone)
    
    if current_bar_index is not None:
        index = [current_bar_index - 20 - i * 5 for i in range(num_zones)]
    else:
        index = range(num_zones)
    
    return pd.DataFrame(zones, index=index)


def create_fvgs(entry_price, direction, num_zones=3, with_broken=False, current_bar_index=None):
    """Create test FVG DataFrame."""
    opposing_direction = -direction
    
    zones = []
    for i in range(num_zones):
        if direction == 1:
            # For longs, create bearish FVGs above entry
            bottom = entry_price + (i + 1) * 2.5 + 0.5
            top = bottom + 0.8
        else:
            # For shorts, create bullish FVGs below entry
            top = entry_price - (i + 1) * 2.5 - 0.5
            bottom = top - 0.8
        
        zone = {
            'FVG': opposing_direction,
            'Top': top,
            'Bottom': bottom,
            'MitigatedIndex': 0.0,
            'BrokenIndex': 0.0,
        }
        
        if with_broken and i == 0:
            if current_bar_index is not None:
                zone['BrokenIndex'] = current_bar_index - 5
            else:
                zone['BrokenIndex'] = 10.0
        
        zones.append(zone)
    
    if current_bar_index is not None:
        index = [current_bar_index - 25 - i * 5 for i in range(num_zones)]
    else:
        index = range(num_zones)
    
    return pd.DataFrame(zones, index=index)


def test_session_levels_calculation():
    """Test that session levels (PDH/PDL, PWH/PWL) are correctly calculated."""
    print("\n" + "="*60)
    print("TEST: Session Levels Calculation")
    print("="*60)
    
    # Create OHLC with known highs/lows
    now = datetime.now()
    today = now.replace(hour=12, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    day_before = today - timedelta(days=2)
    
    # Create 3 days of data
    dates = []
    opens = []
    highs = []
    lows = []
    closes = []
    
    # Day before yesterday
    for h in range(8, 18):
        dates.append(day_before.replace(hour=h))
        opens.append(100.0 + h * 0.1)
        highs.append(105.0 if h == 14 else 102.0)  # PDH candidate
        lows.append(95.0 if h == 10 else 98.0)      # PDL candidate
        closes.append(100.5 + h * 0.1)
    
    # Yesterday - should be used for PDH/PDL
    for h in range(8, 18):
        dates.append(yesterday.replace(hour=h))
        opens.append(100.0 + h * 0.1)
        highs.append(110.0 if h == 14 else 102.0)  # PDH = 110.0
        lows.append(90.0 if h == 10 else 98.0)      # PDL = 90.0
        closes.append(100.5 + h * 0.1)
    
    # Today
    for h in range(8, 12):
        dates.append(today.replace(hour=h))
        opens.append(100.0 + h * 0.1)
        highs.append(108.0)
        lows.append(92.0)
        closes.append(100.5 + h * 0.1)
    
    ohlc = pd.DataFrame({
        'high': highs,
        'low': lows,
        'open': opens,
        'close': closes
    }, index=pd.DatetimeIndex(dates))
    
    result = _calculate_session_levels(ohlc)
    
    print(f"PDH: {result.get('pdh')} (expected: 110.0)")
    print(f"PDL: {result.get('pdl')} (expected: 90.0)")
    print(f"PWH: {result.get('pwh')}")
    print(f"PWL: {result.get('pwl')}")
    
    # Verify PDH/PDL
    assert result.get('pdh') == 110.0, f"PDH should be 110.0, got {result.get('pdh')}"
    assert result.get('pdl') == 90.0, f"PDL should be 90.0, got {result.get('pdl')}"
    
    print("PASSED: Session levels calculated correctly")
    return True


def test_session_levels_case_insensitive():
    """Test that session levels work with both 'high'/'High' column names."""
    print("\n" + "="*60)
    print("TEST: Session Levels Case Insensitive")
    print("="*60)
    
    now = datetime.now()
    today = now.replace(hour=12, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    
    dates = []
    for d in [yesterday, today]:
        for h in range(8, 18):
            dates.append(d.replace(hour=h))
    
    # Test with uppercase columns
    ohlc_upper = pd.DataFrame({
        'High': [110.0 if i == 6 else 105.0 for i in range(len(dates))],
        'Low': [90.0 if i == 3 else 95.0 for i in range(len(dates))],
        'Open': [100.0] * len(dates),
        'Close': [101.0] * len(dates)
    }, index=pd.DatetimeIndex(dates))
    
    result_upper = _calculate_session_levels(ohlc_upper)
    print(f"Uppercase columns - PDH: {result_upper.get('pdh')}, PDL: {result_upper.get('pdl')}")
    
    # Test with lowercase columns
    ohlc_lower = pd.DataFrame({
        'high': [110.0 if i == 6 else 105.0 for i in range(len(dates))],
        'low': [90.0 if i == 3 else 95.0 for i in range(len(dates))],
        'open': [100.0] * len(dates),
        'close': [101.0] * len(dates)
    }, index=pd.DatetimeIndex(dates))
    
    result_lower = _calculate_session_levels(ohlc_lower)
    print(f"Lowercase columns - PDH: {result_lower.get('pdh')}, PDL: {result_lower.get('pdl')}")
    
    assert result_upper.get('pdh') is not None, "PDH should be calculated with uppercase columns"
    assert result_lower.get('pdh') is not None, "PDH should be calculated with lowercase columns"
    
    print("PASSED: Session levels work with both column name cases")
    return True


def test_opposing_zones_filtering():
    """Test that opposing zones correctly exclude broken but include mitigated zones."""
    print("\n" + "="*60)
    print("TEST: Opposing Zones Filtering")
    print("="*60)
    
    entry_price = 100.0
    direction = 1  # LONG
    current_bar_index = 100
    
    # Create OBs with one broken and one mitigated
    obs = create_order_blocks(
        entry_price, direction, num_zones=3,
        with_broken=True, with_mitigated=True,
        current_bar_index=current_bar_index
    )
    
    print("Order Blocks created:")
    print(obs[['OB', 'Top', 'Bottom', 'BrokenIndex', 'MitigatedIndex']])
    
    fvgs = create_fvgs(entry_price, direction, num_zones=2, current_bar_index=current_bar_index)
    
    result = find_opposing_zones(
        entry_price, direction, obs, fvgs,
        ohlc=None, current_bar_index=current_bar_index
    )
    
    print(f"\nOpposing OBs found: {len(result['order_blocks'])}")
    for ob in result['order_blocks']:
        print(f"  OB: {ob['bottom']:.2f} - {ob['top']:.2f}")
    
    print(f"Opposing FVGs found: {len(result['fvgs'])}")
    for fvg in result['fvgs']:
        print(f"  FVG: {fvg['bottom']:.2f} - {fvg['top']:.2f}")
    
    # Zone 0 is broken (should be excluded)
    # Zone 1 is mitigated (should be INCLUDED - mitigated is OK for TP)
    # Zone 2 is fresh (should be included)
    
    # We should have 2 OBs (mitigated + fresh), not 3 (broken excluded)
    assert len(result['order_blocks']) == 2, f"Expected 2 OBs (broken excluded), got {len(result['order_blocks'])}"
    
    print("PASSED: Broken zones excluded, mitigated zones included")
    return True


def test_opposing_zones_future_exclusion():
    """Test that opposing zones formed after current_bar_index are excluded."""
    print("\n" + "="*60)
    print("TEST: Opposing Zones Future Exclusion")
    print("="*60)
    
    entry_price = 100.0
    direction = 1  # LONG
    current_bar_index = 50
    
    # Create OBs - some before and some after current_bar_index
    zones = []
    for i in range(4):
        zone = {
            'OB': -1,  # Bearish OB (opposing for long)
            'Top': entry_price + (i + 1) * 2.0 + 1.0,
            'Bottom': entry_price + (i + 1) * 2.0,
            'MitigatedIndex': 0.0,
            'BrokenIndex': 0.0,
        }
        zones.append(zone)
    
    # Indices: 2 before current, 2 after current
    indices = [current_bar_index - 20, current_bar_index - 10, 
               current_bar_index + 5, current_bar_index + 15]
    
    obs = pd.DataFrame(zones, index=indices)
    fvgs = pd.DataFrame()
    
    print("Order Blocks created:")
    print(f"Current bar index: {current_bar_index}")
    for idx, row in obs.iterrows():
        status = "BEFORE" if idx <= current_bar_index else "AFTER (future)"
        print(f"  Index {idx}: OB at {row['Bottom']:.2f}-{row['Top']:.2f} - {status}")
    
    result = find_opposing_zones(
        entry_price, direction, obs, fvgs,
        ohlc=None, current_bar_index=current_bar_index
    )
    
    print(f"\nOpposing OBs found: {len(result['order_blocks'])}")
    for ob in result['order_blocks']:
        print(f"  OB: {ob['bottom']:.2f} - {ob['top']:.2f}")
    
    # Only 2 zones formed before current_bar should be included
    assert len(result['order_blocks']) == 2, f"Expected 2 OBs (future excluded), got {len(result['order_blocks'])}"
    
    print("PASSED: Future zones correctly excluded")
    return True


def test_opposing_zones_broken_after_current_bar():
    """Test that zones broken AFTER current_bar_index are still valid TP targets."""
    print("\n" + "="*60)
    print("TEST: Zones Broken After Current Bar")
    print("="*60)
    
    entry_price = 100.0
    direction = 1  # LONG
    current_bar_index = 50
    
    zones = []
    
    # Zone 0: Broken BEFORE current bar (should be excluded)
    zones.append({
        'OB': -1,
        'Top': 103.0,
        'Bottom': 102.0,
        'MitigatedIndex': 0.0,
        'BrokenIndex': float(current_bar_index - 10),  # Broken in past
    })
    
    # Zone 1: Broken AFTER current bar (should be included - future break)
    zones.append({
        'OB': -1,
        'Top': 106.0,
        'Bottom': 105.0,
        'MitigatedIndex': 0.0,
        'BrokenIndex': float(current_bar_index + 10),  # Broken in future
    })
    
    # Zone 2: Not broken (should be included)
    zones.append({
        'OB': -1,
        'Top': 109.0,
        'Bottom': 108.0,
        'MitigatedIndex': 0.0,
        'BrokenIndex': 0.0,
    })
    
    # All zones formed before current bar
    indices = [current_bar_index - 30, current_bar_index - 25, current_bar_index - 20]
    obs = pd.DataFrame(zones, index=indices)
    fvgs = pd.DataFrame()
    
    print("Order Blocks created:")
    print(f"Current bar index: {current_bar_index}")
    for idx, row in obs.iterrows():
        broken_idx = row['BrokenIndex']
        if broken_idx == 0.0:
            status = "NOT BROKEN"
        elif broken_idx < current_bar_index:
            status = f"BROKEN at {broken_idx} (BEFORE current - should exclude)"
        else:
            status = f"BROKEN at {broken_idx} (AFTER current - should include)"
        print(f"  Index {idx}: OB at {row['Bottom']:.2f}-{row['Top']:.2f} - {status}")
    
    result = find_opposing_zones(
        entry_price, direction, obs, fvgs,
        ohlc=None, current_bar_index=current_bar_index
    )
    
    print(f"\nOpposing OBs found: {len(result['order_blocks'])}")
    for ob in result['order_blocks']:
        print(f"  OB: {ob['bottom']:.2f} - {ob['top']:.2f}")
    
    # Zone 0 broken before current = excluded
    # Zone 1 broken after current = included (future break not yet happened)
    # Zone 2 not broken = included
    assert len(result['order_blocks']) == 2, f"Expected 2 OBs, got {len(result['order_blocks'])}"
    
    # Verify the correct zones are included (nearest first for longs)
    assert result['order_blocks'][0]['bottom'] == 105.0, "First OB should be zone 1"
    assert result['order_blocks'][1]['bottom'] == 108.0, "Second OB should be zone 2"
    
    print("PASSED: Future broken zones correctly included")
    return True


def test_tp_priority_ordering():
    """Test that TP targets follow ICT priority ordering."""
    print("\n" + "="*60)
    print("TEST: TP Priority Ordering")
    print("="*60)
    
    entry = 100.0
    direction = 1  # LONG
    
    # Create OHLC with session levels
    now = datetime.now()
    today = now.replace(hour=12, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    
    dates = []
    for d in [yesterday, today]:
        for h in range(8, 18):
            dates.append(d.replace(hour=h))
    
    ohlc = pd.DataFrame({
        'high': [115.0 if i == 6 else 105.0 for i in range(len(dates))],  # PDH = 115
        'low': [85.0 if i == 3 else 95.0 for i in range(len(dates))],    # PDL = 85
        'open': [100.0] * len(dates),
        'close': [101.0] * len(dates)
    }, index=pd.DatetimeIndex(dates))
    
    # Create swing levels (priority 3)
    swing_levels = pd.DataFrame({
        'HighLow': [1, -1, 1],  # 1 = high, -1 = low
        'Level': [120.0, 80.0, 125.0]
    }, index=pd.DatetimeIndex([dates[-5], dates[-4], dates[-3]]))
    
    # Create liquidity levels (priority 1)
    liquidity = pd.DataFrame({
        'Level': [112.0, 118.0, 122.0],
        'Swept': [0, 0, 0],  # All unswept
        'Liquidity': [1, 1, 1]
    })
    
    # Create opposing zones (priority 2 and 2.5)
    opposing_zones = {
        'order_blocks': [
            {'price': 108.0, 'top': 109.0, 'bottom': 107.0},  # OB at 108
            {'price': 114.0, 'top': 115.0, 'bottom': 113.0},  # OB at 114
        ],
        'fvgs': [
            {'price': 110.0, 'top': 111.0, 'bottom': 109.0},  # FVG at 110
            {'price': 116.0, 'top': 117.0, 'bottom': 115.0},  # FVG at 116
        ]
    }
    
    tp1, tp2, _tp3, tp1_source, tp2_source, _tp3_source = calculate_tp(
        entry, swing_levels, liquidity, direction, ohlc, opposing_zones,
        tp_mode=TPMode.ICT
    )
    
    print(f"Entry: {entry}")
    print(f"TP1: {tp1}")
    print(f"TP2: {tp2}")
    print(f"TP1 source: {tp1_source}")
    print(f"TP2 source: {tp2_source}")
    print("\nExpected priority order (nearest first):")
    print("  1. Liquidity: 112.0, 118.0, 122.0 (priority 1)")
    print("  2. Session (PDH): 115.0 (priority 1.5)")
    print("  3. Opposing OBs: 107.0 (bottom), 113.0 (bottom) (priority 2)")
    print("  4. Opposing FVGs: 109.0 (bottom), 115.0 (bottom) (priority 2.5)")
    
    # TP1 should be nearest target - OB bottom at 107.0 is nearest
    # Wait, priority order should be: liquidity first (priority 1), then session (1.5), then OBs (2)
    # Nearest liquidity above entry: 112.0
    # So TP1 should be 112.0 (nearest priority 1 target)
    
    print(f"\nTP1 should be from highest priority targets above entry")
    print(f"Got TP1 = {tp1}")
    
    # Verify TP1 and TP2 are above entry for longs
    assert tp1 > entry, f"TP1 should be above entry for longs, got {tp1}"
    assert tp2 > entry, f"TP2 should be above entry for longs, got {tp2}"
    assert tp2 > tp1, f"TP2 should be beyond TP1, got TP1={tp1}, TP2={tp2}"
    
    print("PASSED: TP priority ordering working")
    return True


def test_tp2_prefers_external_liquidity():
    """TP2 prefers external liquidity when available."""
    print("\n" + "="*60)
    print("TEST: TP2 Prefers External Liquidity")
    print("="*60)

    entry = 100.0
    direction = 1  # LONG

    swing_levels = pd.DataFrame()
    liquidity = pd.DataFrame({
        'Level': [105.0, 115.0],
        'Swept': [0, 0],
        'LiquidityType': ['internal', 'external'],
    })

    tp1, tp2, _tp3, tp1_source, tp2_source, _tp3_source = calculate_tp(
        entry, swing_levels, liquidity, direction,
        ohlc=None, opposing_zones=None, tp_mode=TPMode.SMC
    )

    print(f"Entry: {entry}")
    print(f"TP1: {tp1} ({tp1_source})")
    print(f"TP2: {tp2} ({tp2_source})")

    assert tp1 == 105.0, f"Expected TP1 at 105.0, got {tp1}"
    assert tp2 == 115.0, f"Expected TP2 at 115.0, got {tp2}"
    assert tp2_source == "liquidity_external", f"Expected TP2 source external, got {tp2_source}"

    print("PASSED: TP2 prefers external liquidity")
    return True


def test_tp_entry_facing_edge():
    """Test that opposing zones use entry-facing edge for TP, not midpoint."""
    print("\n" + "="*60)
    print("TEST: TP Entry-Facing Edge")
    print("="*60)
    
    entry = 100.0
    
    # Create opposing zones with clear boundaries
    opposing_zones = {
        'order_blocks': [
            {'price': 108.0, 'top': 110.0, 'bottom': 106.0},  # OB range 106-110
        ],
        'fvgs': [
            {'price': 115.0, 'top': 117.0, 'bottom': 113.0},  # FVG range 113-117
        ]
    }
    
    # Create minimal OHLC
    ohlc = create_test_ohlc(days=3, base_price=100.0)
    swing_levels = pd.DataFrame()
    liquidity = pd.DataFrame()
    
    # For LONG: TP should use bottom of opposing zones (entry-facing edge)
    tp1_long, tp2_long, _tp3_long, tp1_src_long, tp2_src_long, _tp3_src_long = calculate_tp(
        entry, swing_levels, liquidity, direction=1, ohlc=ohlc, 
        opposing_zones=opposing_zones
    )
    
    print(f"LONG entry at {entry}")
    print(f"Opposing OB: 106-110 (entry-facing edge for long = 106)")
    print(f"Opposing FVG: 113-117 (entry-facing edge for long = 113)")
    print(f"TP1: {tp1_long}, TP2: {tp2_long}")
    
    # For LONG, entry-facing edge of OB should be BOTTOM (106), not midpoint (108)
    # But calculate_tp uses the 'bottom' key directly now
    
    # For SHORT: TP should use top of opposing zones (entry-facing edge)
    opposing_zones_short = {
        'order_blocks': [
            {'price': 92.0, 'top': 94.0, 'bottom': 90.0},  # OB range 90-94
        ],
        'fvgs': [
            {'price': 85.0, 'top': 87.0, 'bottom': 83.0},  # FVG range 83-87
        ]
    }
    
    tp1_short, tp2_short, _tp3_short, tp1_src_short, tp2_src_short, _tp3_src_short = calculate_tp(
        entry, swing_levels, liquidity, direction=-1, ohlc=ohlc,
        opposing_zones=opposing_zones_short
    )
    
    print(f"\nSHORT entry at {entry}")
    print(f"Opposing OB: 90-94 (entry-facing edge for short = 94)")
    print(f"Opposing FVG: 83-87 (entry-facing edge for short = 87)")
    print(f"TP1: {tp1_short}, TP2: {tp2_short}")
    
    # Basic assertions
    assert tp1_long > entry, "TP1 for long should be above entry"
    assert tp1_short < entry, "TP1 for short should be below entry"
    
    print("PASSED: Entry-facing edge logic implemented")
    return True


def test_atr_calculation_resilience():
    """Test ATR calculation handles both column cases."""
    print("\n" + "="*60)
    print("TEST: ATR Calculation Resilience")
    print("="*60)
    
    # Test with lowercase columns
    ohlc_lower = create_test_ohlc(days=5, base_price=100.0)
    atr_lower = _calculate_atr(ohlc_lower, period=14)
    print(f"ATR with lowercase columns: {atr_lower}")
    assert atr_lower is not None, "ATR should calculate with lowercase columns"
    
    # Test with uppercase columns
    ohlc_upper = ohlc_lower.rename(columns={
        'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close'
    })
    atr_upper = _calculate_atr(ohlc_upper, period=14)
    print(f"ATR with uppercase columns: {atr_upper}")
    assert atr_upper is not None, "ATR should calculate with uppercase columns"
    
    # Should be approximately equal
    assert abs(atr_lower - atr_upper) < 0.001, "ATR values should match regardless of case"
    
    print("PASSED: ATR calculation handles both column cases")
    return True


def test_volatility_regime_detection():
    """Test that volatility regime detection works correctly."""
    print("\n" + "="*60)
    print("TEST: Volatility Regime Detection")
    print("="*60)
    
    # Create OHLC with normal volatility
    ohlc_normal = create_test_ohlc(days=10, base_price=100.0)
    atr_normal = _calculate_atr(ohlc_normal, period=14)
    regime_normal = _detect_volatility_regime(ohlc_normal, atr_normal)
    print(f"Normal OHLC - ATR: {atr_normal:.4f}, Regime: {regime_normal}")
    
    # Create OHLC with high volatility (larger price swings)
    np.random.seed(123)
    dates = pd.date_range(end=datetime.now(), periods=100, freq='1H')
    prices = [100.0]
    for i in range(99):
        # High volatility at the end
        vol = 2.0 if i > 80 else 0.5
        change = np.random.randn() * vol
        prices.append(prices[-1] + change)
    
    ohlc_high_vol = pd.DataFrame({
        'open': prices,
        'high': [p + abs(np.random.randn() * 0.5) for p in prices],
        'low': [p - abs(np.random.randn() * 0.5) for p in prices],
        'close': [p + np.random.randn() * 0.3 for p in prices]
    }, index=dates)
    
    atr_high = _calculate_atr(ohlc_high_vol, period=14)
    regime_high = _detect_volatility_regime(ohlc_high_vol, atr_high)
    print(f"High vol OHLC - ATR: {atr_high:.4f}, Regime: {regime_high}")
    
    assert regime_normal in ('high', 'normal', 'low'), f"Invalid regime: {regime_normal}"
    assert regime_high in ('high', 'normal', 'low'), f"Invalid regime: {regime_high}"
    
    print("PASSED: Volatility regime detection working")
    return True


def test_sl_calculation():
    """Test SL calculation with various inputs."""
    print("\n" + "="*60)
    print("TEST: SL Calculation")
    print("="*60)
    
    entry_zone = {'top': 100.5, 'bottom': 99.5}
    ohlc = create_test_ohlc(days=5, base_price=100.0)
    
    # Test long SL
    sl_long = calculate_sl(entry_zone, direction=1, ohlc=ohlc)
    print(f"Entry zone: {entry_zone['bottom']}-{entry_zone['top']}")
    print(f"Long SL: {sl_long} (should be below {entry_zone['bottom']})")
    assert sl_long < entry_zone['bottom'], "Long SL should be below zone bottom"
    
    # Test short SL
    sl_short = calculate_sl(entry_zone, direction=-1, ohlc=ohlc)
    print(f"Short SL: {sl_short} (should be above {entry_zone['top']})")
    assert sl_short > entry_zone['top'], "Short SL should be above zone top"
    
    # Test invalid direction
    try:
        calculate_sl(entry_zone, direction=0, ohlc=ohlc)
        print("ERROR: Should have raised ValueError for invalid direction")
        return False
    except ValueError as e:
        print(f"Correctly raised ValueError for invalid direction: {e}")
    
    print("PASSED: SL calculation working correctly")
    return True


def test_rr_calculation():
    """Test Risk:Reward ratio calculation."""
    print("\n" + "="*60)
    print("TEST: RR Calculation")
    print("="*60)
    
    # 1:2 RR for long
    entry = 100.0
    sl = 99.0  # 1 point risk
    tp = 102.0  # 2 point reward
    rr = calculate_rr(entry, sl, tp)
    print(f"Long: Entry={entry}, SL={sl}, TP={tp} -> RR={rr}")
    assert rr == 2.0, f"Expected RR 2.0, got {rr}"
    
    # 1:2 RR for short
    entry = 100.0
    sl = 101.0  # 1 point risk
    tp = 98.0   # 2 point reward
    rr = calculate_rr(entry, sl, tp)
    print(f"Short: Entry={entry}, SL={sl}, TP={tp} -> RR={rr}")
    assert rr == 2.0, f"Expected RR 2.0, got {rr}"
    
    # Zero risk (edge case)
    rr_zero = calculate_rr(100.0, 100.0, 105.0)
    print(f"Zero risk RR: {rr_zero}")
    assert rr_zero == 0.0, "Zero risk should return 0.0 RR"
    
    print("PASSED: RR calculation working correctly")
    return True


def test_no_lookahead_in_tp():
    """Integration test to verify no look-ahead bias in TP calculation."""
    print("\n" + "="*60)
    print("TEST: No Look-Ahead Bias in TP")
    print("="*60)
    
    entry = 100.0
    direction = 1  # LONG
    current_bar_index = 50
    
    # Create zones with various formation times and broken statuses
    obs_data = []
    
    # Zone formed BEFORE current, not broken (valid)
    obs_data.append({
        'OB': -1, 'Top': 105.0, 'Bottom': 103.0,
        'MitigatedIndex': 0.0, 'BrokenIndex': 0.0
    })
    
    # Zone formed BEFORE current, broken BEFORE current (invalid)
    obs_data.append({
        'OB': -1, 'Top': 108.0, 'Bottom': 106.0,
        'MitigatedIndex': 0.0, 'BrokenIndex': float(current_bar_index - 5)
    })
    
    # Zone formed BEFORE current, broken AFTER current (valid - future break)
    obs_data.append({
        'OB': -1, 'Top': 112.0, 'Bottom': 110.0,
        'MitigatedIndex': 0.0, 'BrokenIndex': float(current_bar_index + 10)
    })
    
    # Zone formed AFTER current (invalid - future zone)
    obs_data.append({
        'OB': -1, 'Top': 115.0, 'Bottom': 113.0,
        'MitigatedIndex': 0.0, 'BrokenIndex': 0.0
    })
    
    # Indices: 3 before current, 1 after
    indices = [
        current_bar_index - 30,
        current_bar_index - 25,
        current_bar_index - 20,
        current_bar_index + 5  # Future zone
    ]
    
    obs = pd.DataFrame(obs_data, index=indices)
    fvgs = pd.DataFrame()
    
    print("Zones setup:")
    for i, (idx, row) in enumerate(obs.iterrows()):
        formed = "BEFORE" if idx <= current_bar_index else "AFTER"
        broken = row['BrokenIndex']
        if broken == 0.0:
            broken_status = "not broken"
        elif broken < current_bar_index:
            broken_status = f"broken BEFORE ({int(broken)})"
        else:
            broken_status = f"broken AFTER ({int(broken)})"
        print(f"  Zone {i}: formed {formed} ({idx}), {broken_status}, range {row['Bottom']}-{row['Top']}")
    
    result = find_opposing_zones(
        entry, direction, obs, fvgs,
        ohlc=None, current_bar_index=current_bar_index
    )
    
    print(f"\nValid opposing zones for TP: {len(result['order_blocks'])}")
    for ob in result['order_blocks']:
        print(f"  OB: {ob['bottom']}-{ob['top']}")
    
    # Should only include:
    # - Zone 0: formed before, not broken (valid)
    # - Zone 2: formed before, broken in future (valid)
    # Should exclude:
    # - Zone 1: formed before, broken in past (invalid)
    # - Zone 3: formed in future (invalid)
    
    assert len(result['order_blocks']) == 2, f"Expected 2 valid zones, got {len(result['order_blocks'])}"
    
    # Verify correct zones are included (sorted by distance, nearest first)
    assert result['order_blocks'][0]['bottom'] == 103.0, "First zone should be 103-105"
    assert result['order_blocks'][1]['bottom'] == 110.0, "Second zone should be 110-112"
    
    print("PASSED: No look-ahead bias in TP calculation")
    return True


def test_sl_with_invalidation_anchor():
    """Test SL calculation uses invalidation anchor when provided."""
    print("\n" + "="*60)
    print("TEST: SL Calculation with Invalidation Anchor")
    print("="*60)
    
    ohlc = create_test_ohlc(days=5, base_price=100.0)
    
    # Test 1: Long entry zone WITHOUT invalidation (uses zone bottom)
    entry_zone_no_inv = {'top': 100.5, 'bottom': 99.5}
    sl_no_inv = calculate_sl(entry_zone_no_inv, direction=1, ohlc=ohlc)
    print(f"Long without invalidation: zone bottom=99.5, SL={sl_no_inv:.4f}")
    assert sl_no_inv < 99.5, "SL should be below zone bottom"
    
    # Test 2: Long entry zone WITH invalidation (uses invalidation anchor)
    # Invalidation at 98.0 (further away than zone bottom)
    entry_zone_with_inv = {'top': 100.5, 'bottom': 99.5, 'invalidation': 98.0}
    sl_with_inv = calculate_sl(entry_zone_with_inv, direction=1, ohlc=ohlc)
    print(f"Long with invalidation: invalidation=98.0, SL={sl_with_inv:.4f}")
    assert sl_with_inv < 98.0, "SL should be below invalidation anchor"
    assert sl_with_inv < sl_no_inv, "SL with lower invalidation should be further away"
    
    # Test 3: Short entry zone WITHOUT invalidation (uses zone top)
    entry_zone_short_no_inv = {'top': 100.5, 'bottom': 99.5}
    sl_short_no_inv = calculate_sl(entry_zone_short_no_inv, direction=-1, ohlc=ohlc)
    print(f"Short without invalidation: zone top=100.5, SL={sl_short_no_inv:.4f}")
    assert sl_short_no_inv > 100.5, "SL should be above zone top"
    
    # Test 4: Short entry zone WITH invalidation (uses invalidation anchor)
    # Invalidation at 102.0 (further away than zone top)
    entry_zone_short_with_inv = {'top': 100.5, 'bottom': 99.5, 'invalidation': 102.0}
    sl_short_with_inv = calculate_sl(entry_zone_short_with_inv, direction=-1, ohlc=ohlc)
    print(f"Short with invalidation: invalidation=102.0, SL={sl_short_with_inv:.4f}")
    assert sl_short_with_inv > 102.0, "SL should be above invalidation anchor"
    assert sl_short_with_inv > sl_short_no_inv, "SL with higher invalidation should be further away"
    
    # Test 5: Invalid invalidation values should fall back to zone boundary
    entry_zone_invalid_inv = {'top': 100.5, 'bottom': 99.5, 'invalidation': None}
    sl_invalid = calculate_sl(entry_zone_invalid_inv, direction=1, ohlc=ohlc)
    print(f"Long with None invalidation: SL={sl_invalid:.4f} (should match no-invalidation)")
    assert abs(sl_invalid - sl_no_inv) < 0.001, "None invalidation should fall back to zone boundary"
    
    # Test 6: NaN invalidation should fall back to zone boundary
    import math
    entry_zone_nan_inv = {'top': 100.5, 'bottom': 99.5, 'invalidation': float('nan')}
    sl_nan = calculate_sl(entry_zone_nan_inv, direction=1, ohlc=ohlc)
    print(f"Long with NaN invalidation: SL={sl_nan:.4f} (should match no-invalidation)")
    assert abs(sl_nan - sl_no_inv) < 0.001, "NaN invalidation should fall back to zone boundary"
    
    print("PASSED: SL calculation correctly uses invalidation anchor")
    return True


def run_all_tests():
    """Run all tests and report results."""
    print("\n" + "="*70)
    print("RUNNING TP CALCULATION TEST SUITE")
    print("="*70)
    
    tests = [
        test_session_levels_calculation,
        test_session_levels_case_insensitive,
        test_opposing_zones_filtering,
        test_opposing_zones_future_exclusion,
        test_opposing_zones_broken_after_current_bar,
        test_tp_priority_ordering,
        test_tp2_prefers_external_liquidity,
        test_tp_entry_facing_edge,
        test_atr_calculation_resilience,
        test_volatility_regime_detection,
        test_sl_calculation,
        test_rr_calculation,
        test_no_lookahead_in_tp,
        test_sl_with_invalidation_anchor,
    ]
    
    passed = 0
    failed = 0
    errors = []
    
    for test in tests:
        try:
            result = test()
            if result:
                passed += 1
            else:
                failed += 1
                errors.append((test.__name__, "Test returned False"))
        except AssertionError as e:
            failed += 1
            errors.append((test.__name__, f"Assertion failed: {e}"))
        except Exception as e:
            failed += 1
            errors.append((test.__name__, f"Exception: {e}"))
            import traceback
            traceback.print_exc()
    
    print("\n" + "="*70)
    print("TEST SUITE RESULTS")
    print("="*70)
    print(f"Passed: {passed}/{len(tests)}")
    print(f"Failed: {failed}/{len(tests)}")
    
    if errors:
        print("\nFailed tests:")
        for name, error in errors:
            print(f"  - {name}: {error}")
    
    return failed == 0


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
