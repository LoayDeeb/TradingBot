"""Debug script to test the new Partial TP system."""

import os
os.environ.setdefault('PYTHONIOENCODING', 'utf-8')

from data_fetcher import ensure_mt5_initialized, shutdown_mt5_pool
from signal_engine import generate_signal
from config import TradingMode, TPMode, ENABLE_PARTIAL_TP, PARTIAL_TP1_FRACTION, PARTIAL_TP2_FRACTION

def main():
    print("=" * 70)
    print("PARTIAL TAKE PROFIT SYSTEM TEST")
    print("=" * 70)
    print(f"Partial TP Enabled: {ENABLE_PARTIAL_TP}")
    print(f"TP1 Fraction: {PARTIAL_TP1_FRACTION * 100:.0f}%")
    print(f"TP2 Fraction: {PARTIAL_TP2_FRACTION * 100:.0f}%")
    
    if not ensure_mt5_initialized():
        print("Failed to initialize MT5")
        return
    
    try:
        symbols = ["US30_Spot", "XAUUSD", "US100_Spot"]
        
        for symbol in symbols:
            print("\n" + "=" * 70)
            print(f"SYMBOL: {symbol}")
            print("=" * 70)
            
            result = generate_signal(
                symbol=symbol,
                trading_mode=TradingMode.INTRADAY,
                account_balance=10000.0,
                risk_percent=1.0,
                min_confluence=3,
                min_rr=1.0,  # Lower RR to see more signals
                tp_mode=TPMode.SMC
            )
            
            if result:
                signal, _ = result
                
                print(f"\n  Signal: {signal.signal_type}")
                print(f"  Entry Zone: {signal.entry_zone[1]:.2f} - {signal.entry_zone[0]:.2f}")
                print(f"  Stop Loss: {signal.stop_loss:.2f}")
                
                print("\n  --- PARTIAL TP DETAILS ---")
                print(f"  TP1: {signal.tp1:.2f} ({signal.tp1_source})")
                print(f"       Position: {signal.tp1_fraction * 100:.0f}% = {signal.tp1_position_size} lots")
                
                print(f"  TP2: {signal.tp2:.2f} ({signal.tp2_source})")
                print(f"       Position: {signal.tp2_fraction * 100:.0f}% = {signal.tp2_position_size} lots")
                
                print(f"\n  Move SL to BE on TP1: {signal.move_sl_to_be_on_tp1}")
                print(f"  Total Position: {signal.position_size} lots")
                print(f"  R:R (to TP1): 1:{signal.risk_reward:.2f}")
                
                # Calculate R:R to TP2 for comparison
                entry_mid = (signal.entry_zone[0] + signal.entry_zone[1]) / 2
                risk = abs(entry_mid - signal.stop_loss)
                reward_tp2 = abs(signal.tp2 - entry_mid)
                rr_tp2 = reward_tp2 / risk if risk > 0 else 0
                print(f"  R:R (to TP2): 1:{rr_tp2:.2f}")
                
                # Calculate expected R:R (weighted)
                weighted_rr = (signal.tp1_fraction * signal.risk_reward) + (signal.tp2_fraction * rr_tp2)
                print(f"  Expected R:R (weighted): 1:{weighted_rr:.2f}")
                
                print(f"\n  Confluence: {signal.confluence_score}/5")
                for factor in signal.confluence_factors[:5]:
                    print(f"    - {factor}")
            else:
                print("  No signal generated")
                
        # Show TP source explanation
        print("\n" + "=" * 70)
        print("TP SOURCE EXPLANATION")
        print("=" * 70)
        print("""
TP1 (Conservative - 60%):
  - swing_high/swing_low: Nearest swing structure
  - opposing_ob: Opposing Order Block edge
  - opposing_fvg: Opposing Fair Value Gap edge

TP2 (Aggressive - 40% runner):
  - liquidity: Unswept liquidity pool (stop clusters)
  - pdh/pdl: Previous Day High/Low
  - pwh/pwl: Previous Week High/Low
  - extension: ATR-based extension beyond TP1
  
After TP1 hit:
  - Close 60% of position at TP1
  - Move SL to breakeven (entry price)
  - Let 40% runner continue to TP2
""")
            
    finally:
        shutdown_mt5_pool()

if __name__ == "__main__":
    main()
