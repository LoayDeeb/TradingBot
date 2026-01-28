"""
Debug why specific OBs are being filtered out.
"""
import pandas as pd
import logging
from config import TradingMode, get_timeframes
from data_fetcher import ensure_mt5_initialized, fetch_ohlc
from smc_detector import get_swing_points, get_order_blocks, get_fvg
from entry import find_entry_zone, _is_zone_mitigated, _count_zone_touches, _price_in_zone, _price_near_zone

logging.basicConfig(level=logging.DEBUG, format='%(message)s')
logger = logging.getLogger(__name__)

def debug_ob_filter(symbol: str, mode: TradingMode):
    """Debug why OBs are being filtered."""
    timeframes = get_timeframes(mode)
    ltf = timeframes["ltf"]
    
    print(f"\n{'='*80}")
    print(f"DEBUG OB FILTERING: {symbol} - {mode.value.upper()} - LTF: {ltf}")
    print(f"{'='*80}")
    
    ohlc = fetch_ohlc(symbol, ltf, bars=500)
    if ohlc is None:
        print("Failed to fetch OHLC")
        return
    
    current_price = ohlc['close'].iloc[-1]
    current_bar_index = ohlc.index[-1]
    print(f"Current price: {current_price:.2f}")
    print(f"Current bar index: {current_bar_index} (type: {type(current_bar_index).__name__})")
    
    swing_hl = get_swing_points(ohlc, swing_length=3)
    obs = get_order_blocks(ohlc, swing_hl)
    
    if obs.empty:
        print("No OBs detected!")
        return
    
    # Filter to OBs with valid Top/Bottom
    valid_obs = obs[(obs['Top'].notna()) & (obs['Bottom'].notna())].copy()
    print(f"\nValid OBs (with prices): {len(valid_obs)}")
    
    # We want BEARISH OBs (direction -1) for SELL in premium zone
    # or BULLISH OBs (direction 1) for BUY in discount zone
    
    for idx in valid_obs.index:
        row = valid_obs.loc[idx]
        ob_dir = int(row['OB'])
        top = float(row['Top'])
        bottom = float(row['Bottom'])
        mit_idx = row.get('MitigatedIndex', None)
        
        dir_str = "BULLISH" if ob_dir == 1 else "BEARISH"
        
        print(f"\n--- OB at index {idx}: {dir_str} [{bottom:.2f} - {top:.2f}] ---")
        
        # Check 1: Mitigation
        is_mit = _is_zone_mitigated(row, current_bar_index)
        print(f"  MitigatedIndex: {mit_idx}")
        print(f"  _is_zone_mitigated(): {is_mit}")
        
        # Check 2: Touch count
        touches = _count_zone_touches(top, bottom, ohlc, idx)
        print(f"  _count_zone_touches(): {touches}")
        
        # Check 3: Price in zone
        in_zone = _price_in_zone(current_price, bottom, top)
        near_zone = _price_near_zone(current_price, bottom, top)
        distance = abs(current_price - (top + bottom) / 2)
        print(f"  Price distance: {distance:.2f}")
        print(f"  _price_in_zone(): {in_zone}")
        print(f"  _price_near_zone(): {near_zone}")
        
        # Summary
        if is_mit:
            print(f"  >>> BLOCKED: mitigated")
        elif touches > 6:
            print(f"  >>> BLOCKED: stale ({touches} touches > 4)")
        elif not near_zone:
            print(f"  >>> BLOCKED: price not near zone")
        else:
            print(f"  >>> VALID ENTRY ZONE!")


def main():
    if not ensure_mt5_initialized():
        print("Failed to init MT5")
        return
    
    debug_ob_filter("XAUUSD", TradingMode.INTRADAY)


if __name__ == "__main__":
    main()
