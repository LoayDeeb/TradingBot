"""
Debug script to investigate why all OB/FVG zones are marked as mitigated.
"""
import pandas as pd
import logging
from config import TradingMode, get_timeframes
from data_fetcher import ensure_mt5_initialized, fetch_ohlc
from smc_detector import get_swing_points, get_order_blocks, get_fvg

logging.basicConfig(level=logging.INFO, format='%(message)s')
logger = logging.getLogger(__name__)

def analyze_zones(symbol: str, mode: TradingMode):
    """Analyze OB and FVG zones for a symbol."""
    timeframes = get_timeframes(mode)
    ltf = timeframes["ltf"]
    
    print(f"\n{'='*80}")
    print(f"ANALYZING {symbol} - {mode.value.upper()} MODE - LTF: {ltf}")
    print(f"{'='*80}")
    
    # Fetch LTF data
    ohlc = fetch_ohlc(symbol, ltf, bars=500)
    if ohlc is None or ohlc.empty:
        print(f"ERROR: Could not fetch {ltf} data for {symbol}")
        return
    
    print(f"\nOHLC Data: {len(ohlc)} bars")
    print(f"Date range: {ohlc.index[0]} to {ohlc.index[-1]}")
    current_price = ohlc['close'].iloc[-1]
    print(f"Current price: {current_price:.2f}")
    
    # Get swing points
    swing_hl = get_swing_points(ohlc, swing_length=3)
    print(f"\nSwing points detected: {len(swing_hl)}")
    
    # Get Order Blocks
    obs = get_order_blocks(ohlc, swing_hl)
    print(f"\n{'='*40}")
    print("ORDER BLOCKS ANALYSIS")
    print(f"{'='*40}")
    
    if obs.empty:
        print("No Order Blocks detected!")
    else:
        print(f"Total OBs: {len(obs)}")
        print(f"Columns: {list(obs.columns)}")
        
        # Filter to non-zero OBs
        if 'OB' in obs.columns:
            valid_obs = obs[obs['OB'] != 0].copy()
            print(f"Valid OBs (non-zero): {len(valid_obs)}")
            
            if not valid_obs.empty:
                # Check MitigatedIndex values
                print(f"\n--- MitigatedIndex Analysis ---")
                if 'MitigatedIndex' in valid_obs.columns:
                    mit_values = valid_obs['MitigatedIndex'].dropna()
                    print(f"OBs with MitigatedIndex set: {len(mit_values)}")
                    
                    # Count how many are 0.0 (not mitigated) vs positive (mitigated)
                    zero_mit = (mit_values == 0.0).sum()
                    positive_mit = (mit_values > 0).sum()
                    print(f"  - MitigatedIndex = 0.0 (NOT mitigated): {zero_mit}")
                    print(f"  - MitigatedIndex > 0 (mitigated): {positive_mit}")
                    
                    if positive_mit > 0:
                        print(f"\nMitigated OB indices: {mit_values[mit_values > 0].tolist()[:10]}...")
                else:
                    print("No MitigatedIndex column!")
                
                # Show OBs with valid Top/Bottom (non-NaN)
                print(f"\n--- Order Blocks with Valid Prices ---")
                valid_price_obs = valid_obs[valid_obs['Top'].notna() & valid_obs['Bottom'].notna()]
                print(f"OBs with valid Top/Bottom: {len(valid_price_obs)} out of {len(valid_obs)}")
                
                for idx in valid_price_obs.index[-10:]:
                    row = valid_price_obs.loc[idx]
                    ob_dir = "BULLISH" if row['OB'] == 1 else "BEARISH"
                    top = row.get('Top', 'N/A')
                    bottom = row.get('Bottom', 'N/A')
                    mit_idx = row.get('MitigatedIndex', 'N/A')
                    broken_idx = row.get('BrokenIndex', 'N/A')
                    
                    # Check if price is in this OB
                    in_zone = bottom <= current_price <= top if pd.notna(top) and pd.notna(bottom) else False
                    zone_status = "*** PRICE IN ZONE ***" if in_zone else ""
                    
                    # Check if NOT mitigated (MitigatedIndex is NaN or 0)
                    is_fresh = pd.isna(mit_idx) or mit_idx == 0.0
                    fresh_status = "[FRESH]" if is_fresh else "[MIT]"
                    
                    print(f"  [{idx}] {ob_dir}: {bottom:.2f} - {top:.2f} | MitIdx={mit_idx} {fresh_status} {zone_status}")
    
    # Get FVGs
    fvgs = get_fvg(ohlc)
    print(f"\n{'='*40}")
    print("FVG ANALYSIS")
    print(f"{'='*40}")
    
    if fvgs.empty:
        print("No FVGs detected!")
    else:
        print(f"Total FVGs: {len(fvgs)}")
        print(f"Columns: {list(fvgs.columns)}")
        
        if 'FVG' in fvgs.columns:
            valid_fvgs = fvgs[fvgs['FVG'] != 0].copy()
            print(f"Valid FVGs (non-zero): {len(valid_fvgs)}")
            
            if not valid_fvgs.empty:
                # Separate by direction
                bullish_fvgs = valid_fvgs[valid_fvgs['FVG'] == 1]
                bearish_fvgs = valid_fvgs[valid_fvgs['FVG'] == -1]
                print(f"  - Bullish FVGs: {len(bullish_fvgs)}")
                print(f"  - Bearish FVGs: {len(bearish_fvgs)}")
                
                # Check MitigatedIndex
                print(f"\n--- MitigatedIndex Analysis ---")
                if 'MitigatedIndex' in valid_fvgs.columns:
                    mit_values = valid_fvgs['MitigatedIndex'].dropna()
                    print(f"FVGs with MitigatedIndex set: {len(mit_values)}")
                    
                    zero_mit = (mit_values == 0.0).sum()
                    positive_mit = (mit_values > 0).sum()
                    print(f"  - MitigatedIndex = 0.0 (NOT mitigated): {zero_mit}")
                    print(f"  - MitigatedIndex > 0 (mitigated): {positive_mit}")
                else:
                    print("No MitigatedIndex column!")
                
                # Find FVGs near current price
                print(f"\n--- FVGs Near Current Price ({current_price:.2f}) ---")
                near_count = 0
                for idx in valid_fvgs.index[-20:]:  # Check last 20
                    row = valid_fvgs.loc[idx]
                    top = row.get('Top', 0)
                    bottom = row.get('Bottom', 0)
                    
                    if pd.isna(top) or pd.isna(bottom):
                        continue
                    
                    distance = abs(current_price - (top + bottom) / 2)
                    price_range = current_price * 0.01  # 1% of price
                    
                    if distance < price_range:
                        near_count += 1
                        fvg_dir = "BULLISH" if row['FVG'] == 1 else "BEARISH"
                        mit_idx = row.get('MitigatedIndex', 'N/A')
                        in_zone = bottom <= current_price <= top
                        zone_status = "*** PRICE IN ZONE ***" if in_zone else ""
                        
                        print(f"  [{idx}] {fvg_dir}: {bottom:.2f} - {top:.2f} | MitIdx={mit_idx} | dist={distance:.2f} {zone_status}")
                
                if near_count == 0:
                    print("  No FVGs within 1% of current price!")
                    
                    # Show closest FVG
                    print(f"\n--- Closest FVGs to price ---")
                    distances = []
                    for idx in valid_fvgs.index:
                        row = valid_fvgs.loc[idx]
                        top = row.get('Top', 0)
                        bottom = row.get('Bottom', 0)
                        if pd.notna(top) and pd.notna(bottom):
                            mid = (top + bottom) / 2
                            distances.append((idx, abs(current_price - mid), row))
                    
                    distances.sort(key=lambda x: x[1])
                    for idx, dist, row in distances[:5]:
                        fvg_dir = "BULLISH" if row['FVG'] == 1 else "BEARISH"
                        mit_idx = row.get('MitigatedIndex', 'N/A')
                        print(f"  [{idx}] {fvg_dir}: {row['Bottom']:.2f} - {row['Top']:.2f} | MitIdx={mit_idx} | dist={dist:.2f}")


def main():
    if not ensure_mt5_initialized():
        print("Failed to initialize MT5")
        return
    
    symbols = ["XAUUSD", "US30_Spot"]
    
    for symbol in symbols:
        analyze_zones(symbol, TradingMode.INTRADAY)
        analyze_zones(symbol, TradingMode.SCALPING)


if __name__ == "__main__":
    main()
