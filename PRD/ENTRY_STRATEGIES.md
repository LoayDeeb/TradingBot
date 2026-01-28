# Entry Zone Strategy A/B Testing System

This document explains the multi-strategy entry zone system for comparing different approaches to finding optimal entry zones.

## Overview

The system runs **6 different entry strategies** in parallel and scores each one. Every signal now includes:
1. The **best entry zone** (highest quality score)
2. A **comparison message** showing how all strategies scored
3. A **recommendation** based on strategy consensus

## Strategies

### 1. CLASSIC (Current Implementation)
- Balanced weights across all factors
- Weights: Freshness 40%, Displacement 20%, OTE 20%, MTF 10%, Session 10%
- No minimum thresholds

### 2. OTE_STRICT [ICT]
- Heavy emphasis on Optimal Trade Entry alignment (62-79% Fibonacci)
- **Rejects zones** with OTE alignment < 60%
- Weights: OTE 50%, Freshness 20%, Displacement 20%, MTF 5%, Session 5%
- ⚠️ ICT concept - not pure SMC

### 3. DISPLACEMENT
- Focuses on the strength of the impulse move that created the zone
- **Rejects zones** with displacement score < 40%
- Weights: Displacement 50%, Freshness 15%, OTE 15%, MTF 10%, Session 10%

### 4. MTF_CONFLUENCE
- Requires multi-timeframe zone alignment
- **Rejects zones** without HTF confluence (< 50%)
- Weights: MTF 45%, Freshness 15%, Displacement 15%, OTE 15%, Session 10%

### 5. SESSION_AWARE [ICT]
- Weights heavily toward kill zones and high-probability sessions
- **Rejects entries** during low-probability sessions (< 50% score)
- Weights: Session 40%, Freshness 20%, Displacement 15%, OTE 15%, MTF 10%
- ⚠️ ICT concept (kill zones) - not pure SMC

### 6. LIQUIDITY_SMC [Pure SMC A+ Model]
- **Pure Smart Money Concepts** without ICT contamination
- Follows the A+ Entry Model sequence:
  1. **Liquidity Sweep** (Inducement) - Stops taken first
  2. **Displacement** - Strong impulse creates FVG
  3. **Retrace to POI** - Fresh OB or FVG, preferably both
  4. **Structure Confirmation** - BOS/CHoCH in trade direction

**Gates (must ALL pass):**
- `structure_confirmed` = True (BOS or CHoCH detected)
- `displacement_present` = True (impulse move detected)
- `zone_unmitigated` = True (zone not yet tested)
- `touches <= 2` (stricter freshness)

**Weights:**
| Factor | Weight | Description |
|--------|--------|-------------|
| Liquidity Swept | 0.25 | Opposite-side stops taken before entry |
| OB+FVG Confluence | 0.25 | Order Block overlaps FVG = A+ setup |
| Freshness | 0.20 | 0-2 touches preferred |
| Displacement | 0.15 | ATR multiple of impulse move |
| HTF Alignment | 0.15 | Higher timeframe zone confluence |

**NOT used (ICT concepts):**
- ❌ OTE (62-79% Fibonacci) - ICT specific
- ❌ Kill Zones / Session scoring - ICT specific

## Quality Scores

Each zone is scored on multiple dimensions (0.0 to 1.0):

### Common Scores (all strategies)
| Score | Description |
|-------|-------------|
| **Freshness** | 0 touches = 1.0, 6+ touches = 0.0 |
| **Displacement** | Based on ATR multiples and body/wick ratio |
| **MTF Confluence** | Whether LTF zone aligns with HTF zones |

### ICT-Specific Scores (OTE_STRICT, SESSION_AWARE)
| Score | Description |
|-------|-------------|
| **OTE Alignment** | How well zone overlaps with 62-79% Fibonacci |
| **Session** | Kill zone = 1.0, London/NY = 0.75, Asian = 0.5 |

### Pure SMC Scores (LIQUIDITY_SMC only)
| Score | Description |
|-------|-------------|
| **Liquidity Swept** | 1.0 if stops taken with proper sequence, 0.5 if uncertain, 0.0 if not swept |
| **OB+FVG Confluence** | 1.0 if OB overlaps FVG (A+), 0.5 if standalone OB/FVG |

## Telegram Message Format

Each signal now includes a strategy comparison:

```
📊 Entry Strategy Comparison - XAUUSD

🥇 LIQUIDITY_SMC
   Quality: 0.88
   Zone: 2650.50 - 2655.00
   Source: order_block
   Scores:
     Liq Swept: 1.00 | OB+FVG: 1.00
     Fresh: 1.00 | Disp: 0.65
     HTF: 0.70

📍 OTE_STRICT
   Quality: 0.82
   Zone: 2650.50 - 2655.00
   Source: order_block
   Scores:
     Fresh: 1.00 | Disp: 0.65
     OTE: 0.95 | MTF: 0.70
     Session: 0.85

📍 CLASSIC
   Quality: 0.75
   Zone: 2648.00 - 2652.00
   Source: fvg
   Scores:
     Fresh: 0.80 | Disp: 0.70
     OTE: 0.60 | MTF: 0.65
     Session: 0.85

---
Legend: Track which strategy's signals hit TP vs SL
Use #strategy_winner <STRATEGY> to log successful trades

📈 Recommendation: Good consensus (4/6 strategies) - MODERATE CONFIDENCE
```

## How to Use for A/B Testing

1. **Enable the feature** (enabled by default):
   ```
   ENABLE_STRATEGY_COMPARISON=true
   ```

2. **Track outcomes**: When a trade hits TP or SL, note which strategy was used

3. **Compare over time**: After several days, analyze which strategies produce:
   - Highest win rate
   - Best R:R outcomes
   - Most consistent results

4. **Adjust weights**: Based on your analysis, you can modify the weights in `entry_strategies.py`

## Configuration

Add to your `.env` file:

```
# Enable multi-strategy A/B testing (default: true)
ENABLE_STRATEGY_COMPARISON=true
```

Set to `false` to disable comparison messages and use the standard signal generation.

## Implementation Details

### Files Modified
- `entry_strategies.py` - New file with strategy definitions and scoring
- `signal_engine.py` - Added `generate_signal_with_strategy_comparison()`
- `telegram_bot.py` - Added `send_strategy_comparison()` method
- `main.py` - Integration with existing signal flow

### Key Functions

```python
# Get scored zones for all strategies
strategy_results = find_entry_zone_multi_strategy(
    current_price, order_blocks, fvgs, zone_type,
    swing_high, swing_low, trade_direction, ohlc,
    strategies=[EntryStrategy.CLASSIC, EntryStrategy.OTE_STRICT, ...]
)

# Get the best entry across all strategies
best_strategy, best_zone = get_best_entry_by_strategy(strategy_results, min_quality_score=0.5)

# Format comparison for Telegram
message = format_strategy_comparison_message(strategy_results, symbol, decimals)

# Get recommendation based on consensus
recommendation = get_strategy_recommendation(strategy_results)
```

## Customizing Strategies

To add a new strategy, edit `entry_strategies.py`:

1. Add to the `EntryStrategy` enum
2. Add weight configuration in `find_entry_zone_multi_strategy()`
3. Define any rejection thresholds for the strategy

Example adding a "VOLUME" strategy:
```python
class EntryStrategy(Enum):
    # ... existing strategies
    VOLUME = "volume"

# In find_entry_zone_multi_strategy():
elif strategy == EntryStrategy.VOLUME:
    if volume_score < 0.5:  # Reject low volume
        continue
    weights = {
        'freshness': 0.2, 'displacement': 0.15,
        'ote': 0.15, 'mtf': 0.1, 'session': 0.1,
        'volume': 0.3  # Custom weight for volume
    }
```

## Future Improvements

1. **Volume analysis**: Add volume to displacement scoring (requires tick data)
2. **Market context**: Trending vs ranging detection for adaptive weights
3. **Time of day refinement**: More granular kill zone scoring
4. **Historical backtesting**: Run strategies on historical data to compare
5. **Auto-optimization**: ML-based weight optimization over time
