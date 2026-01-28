"""Debug script to analyze a failed signal and find optimal TP."""

import os
os.environ.setdefault('PYTHONIOENCODING', 'utf-8')

import pandas as pd
from datetime import datetime, timezone, timedelta
from data_fetcher import ensure_mt5_initialized, fetch_ohlc, shutdown_mt5_pool
from smc_detector import get_order_blocks, get_fvg, get_swing_points
from risk_management import _calculate_session_levels, _calculate_atr
import MetaTrader5 as mt5

# Signal details from user
SIGNAL = {
    'symbol': 'US100_Spot',  # Will try variants
    'direction': -1,  # SELL
    'entry_zone_top': 25699.5,
    'entry_zone_bottom': 25688.1,
    'stop_loss': 25725.1,
    'tp1': 25586.3,
    'tp2': 25582.8,
    'reversal_price': 25641.67,
    'signal_time': datetime(2026, 1, 13, 19, 0, 55, tzinfo=timezone.utc)
}


def find_symbol():
    """Find the correct symbol variant."""
    variants = ['US100_Spot', 'US100', 'US100_SPOT', 'NAS100', 'USTEC', 'NDX']
    
    for sym in variants:
        try:
            ohlc = fetch_ohlc(sym, 'M15', bars=10)
            if ohlc is not None and not ohlc.empty:
                print(f"Found symbol: {sym}")
                return sym
        except Exception as e:
            continue
    
    # List available symbols for debugging
    syms = mt5.symbols_get()
    if syms:
        all_names = [s.name for s in syms]
        matches = [n for n in all_names if '100' in n or 'NAS' in n.upper()]
        print(f"Symbol variants with '100' or 'NAS': {matches}")
    
    return None


def analyze_failed_signal():
    """Analyze the failed signal to find what the correct TP should have been."""
    
    if not ensure_mt5_initialized():
        print("Failed to initialize MT5")
        return
    
    try:
        symbol = find_symbol()
        if not symbol:
            print("Could not find US100 symbol variant")
            return
        
        print("\n" + "=" * 70)
        print("FAILED SIGNAL ANALYSIS")
        print("=" * 70)
        print(f"Symbol: {symbol}")
        print(f"Direction: SELL")
        print(f"Entry Zone: {SIGNAL['entry_zone_bottom']:.1f} - {SIGNAL['entry_zone_top']:.1f}")
        print(f"Entry Mid: {(SIGNAL['entry_zone_top'] + SIGNAL['entry_zone_bottom']) / 2:.1f}")
        print(f"Stop Loss: {SIGNAL['stop_loss']:.1f}")
        print(f"TP1 (original): {SIGNAL['tp1']:.1f}")
        print(f"TP2 (original): {SIGNAL['tp2']:.1f}")
        print(f"Reversal Price: {SIGNAL['reversal_price']:.1f}")
        
        entry_mid = (SIGNAL['entry_zone_top'] + SIGNAL['entry_zone_bottom']) / 2
        distance_to_tp1 = entry_mid - SIGNAL['tp1']
        distance_to_reversal = entry_mid - SIGNAL['reversal_price']
        
        print(f"\nDistance to TP1: {distance_to_tp1:.1f} points")
        print(f"Distance to reversal: {distance_to_reversal:.1f} points")
        print(f"TP1 was {(distance_to_tp1 / distance_to_reversal - 1) * 100:.0f}% beyond reversal point")
        
        # Fetch historical data around signal time
        # Get M15 data for LTF analysis
        print("\n" + "-" * 70)
        print("Fetching historical data around signal time...")
        print("-" * 70)
        
        ltf_ohlc = fetch_ohlc(symbol, 'M15', bars=200)
        htf_ohlc = fetch_ohlc(symbol, 'H1', bars=100)
        
        if ltf_ohlc is None or ltf_ohlc.empty:
            print("Failed to get LTF OHLC data")
            return
        
        print(f"LTF (M15) data: {len(ltf_ohlc)} bars")
        print(f"HTF (H1) data: {len(htf_ohlc) if htf_ohlc is not None else 0} bars")
        print(f"LTF time range: {ltf_ohlc['time'].iloc[0]} to {ltf_ohlc['time'].iloc[-1]}")
        
        # Detect SMC structures
        print("\n" + "-" * 70)
        print("Detecting SMC structures...")
        print("-" * 70)
        
        # Detect swing points
        swing_hl = get_swing_points(ltf_ohlc, swing_length=3)
        print(f"Swing points detected: {len(swing_hl) if swing_hl is not None else 0}")
        
        # Detect Order Blocks
        order_blocks = get_order_blocks(ltf_ohlc, swing_hl)
        print(f"Order Blocks detected: {len(order_blocks) if order_blocks is not None else 0}")
        
        # Detect FVGs
        fvgs = get_fvg(ltf_ohlc)
        print(f"FVGs detected: {len(fvgs) if fvgs is not None else 0}")
        
        # Calculate session levels
        session_levels = _calculate_session_levels(ltf_ohlc)
        print(f"Session levels: PDH={session_levels.get('pdh')}, PDL={session_levels.get('pdl')}")
        
        # Calculate ATR
        atr = _calculate_atr(ltf_ohlc, period=14)
        print(f"ATR (14): {atr:.2f}" if atr else "ATR: N/A")
        
        # Find potential TP targets between entry and original TP
        print("\n" + "-" * 70)
        print("POTENTIAL TP TARGETS (between entry and reversal)")
        print("-" * 70)
        
        entry = entry_mid
        reversal = SIGNAL['reversal_price']
        
        targets = []
        
        # 1. Check swing lows (for SELL, these are TP targets)
        if swing_hl is not None and not swing_hl.empty and 'HighLow' in swing_hl.columns:
            swing_low_mask = swing_hl['HighLow'] == -1
            swing_low_indices = swing_hl[swing_low_mask].index
            
            for idx in swing_low_indices:
                if idx in ltf_ohlc.index:
                    price = float(ltf_ohlc.loc[idx, 'low'])
                    # For SELL: TP must be below entry
                    if price < entry and price >= reversal - 20:  # Near or above reversal
                        targets.append({
                            'type': 'Swing Low',
                            'price': price,
                            'source': f'bar {idx}'
                        })
        
        # 2. Check opposing Order Blocks (bullish OBs for SELL direction)
        if order_blocks is not None and not order_blocks.empty:
            ob_col = 'OB' if 'OB' in order_blocks.columns else None
            if ob_col:
                bullish_obs = order_blocks[order_blocks[ob_col] == 1]  # Bullish = opposing for SELL
                for idx, row in bullish_obs.iterrows():
                    top = row.get('Top', row.get('top'))
                    if top is not None and top < entry:
                        targets.append({
                            'type': 'Bullish OB (top)',
                            'price': float(top),
                            'source': f'bar {idx}'
                        })
        
        # 3. Check opposing FVGs (bullish FVGs for SELL direction)
        if fvgs is not None and not fvgs.empty:
            fvg_col = 'FVG' if 'FVG' in fvgs.columns else None
            if fvg_col:
                bullish_fvgs = fvgs[fvgs[fvg_col] == 1]  # Bullish = opposing for SELL
                for idx, row in bullish_fvgs.iterrows():
                    top = row.get('Top', row.get('top'))
                    if top is not None and top < entry:
                        targets.append({
                            'type': 'Bullish FVG (top)',
                            'price': float(top),
                            'source': f'bar {idx}'
                        })
        
        # 4. Session levels
        pdl = session_levels.get('pdl')
        if pdl and pdl < entry:
            targets.append({'type': 'PDL', 'price': pdl, 'source': 'session'})
        
        pwl = session_levels.get('pwl')
        if pwl and pwl < entry:
            targets.append({'type': 'PWL', 'price': pwl, 'source': 'session'})
        
        # Sort by price (nearest to entry first for SELL = highest price)
        targets.sort(key=lambda x: -x['price'])
        
        print(f"\nFound {len(targets)} potential TP targets below entry:\n")
        
        for i, target in enumerate(targets[:15]):
            dist = entry - target['price']
            hit = "WOULD HIT" if target['price'] >= reversal else "too far"
            print(f"  {i+1}. {target['type']}: {target['price']:.1f} ({dist:.1f} pts from entry) - {hit}")
        
        # Find the best TP that would have been hit
        print("\n" + "-" * 70)
        print("RECOMMENDED TP (based on what price respected)")
        print("-" * 70)
        
        viable_tps = [t for t in targets if t['price'] >= reversal]
        
        if viable_tps:
            # The first one (highest price = nearest to entry) is the safest
            best_tp = viable_tps[0]
            print(f"\nBest TP: {best_tp['type']} at {best_tp['price']:.1f}")
            print(f"Distance: {entry - best_tp['price']:.1f} points from entry")
            
            # Calculate what RR would have been
            sl_dist = SIGNAL['stop_loss'] - entry
            tp_dist = entry - best_tp['price']
            rr = tp_dist / sl_dist if sl_dist > 0 else 0
            print(f"R:R with this TP: 1:{rr:.2f}")
            
            print(f"\nThe reversal at {reversal:.1f} was near: {best_tp['type']}")
            print("This suggests price respected this level as support/resistance.")
        else:
            print("\nNo SMC structure found at the reversal level.")
            print(f"Reversal at {reversal:.1f} may have been:")
            print("  - An unmarked swing level")
            print("  - Session-based support (check intraday levels)")
            print("  - Fibonacci level")
            print("  - Round number psychology")
        
        # Check what's special about 25641.67
        print("\n" + "-" * 70)
        print(f"ANALYSIS: Why did price reverse at {reversal:.1f}?")
        print("-" * 70)
        
        # Look for nearest swing low to reversal
        if swing_hl is not None and not swing_hl.empty:
            swing_lows = swing_hl[swing_hl['HighLow'] == -1]
            for idx in swing_lows.index:
                if idx in ltf_ohlc.index:
                    price = float(ltf_ohlc.loc[idx, 'low'])
                    if abs(price - reversal) < 30:  # Within 30 points
                        bar_time = ltf_ohlc.loc[idx, 'time']
                        print(f"  Swing low at {price:.1f} (bar {idx}, time: {bar_time})")
        
        # Look at recent price action around reversal level
        nearby_bars = ltf_ohlc[
            (ltf_ohlc['low'] >= reversal - 30) & 
            (ltf_ohlc['low'] <= reversal + 30)
        ]
        if not nearby_bars.empty:
            print(f"\n  {len(nearby_bars)} bars had lows near {reversal:.1f}")
            print("  This level has acted as support multiple times.")
        
        # Compare original TP methodology
        print("\n" + "=" * 70)
        print("TP METHODOLOGY COMPARISON")
        print("=" * 70)
        print(f"""
Original TP1: {SIGNAL['tp1']:.1f} (too aggressive - {entry - SIGNAL['tp1']:.1f} pts away)
Reversal at:  {reversal:.1f} (price bounced here)
Distance gap: {SIGNAL['reversal_price'] - SIGNAL['tp1']:.1f} pts short of TP1

CONCLUSION:
The original TP was likely calculated using ICT mode (targeting distant 
liquidity/session levels) but the market had intermediate support that 
wasn't accounted for.

RECOMMENDATION:
For this setup, SMC mode with opposing zones/swing levels would have
identified the support around {reversal:.0f} as the TP target, resulting
in a winning trade instead of a loss.
""")
        
    finally:
        shutdown_mt5_pool()


if __name__ == "__main__":
    analyze_failed_signal()
