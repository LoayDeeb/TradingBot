# Implementation Plan: Pure SMC Signal Generator

## Overview

This plan transforms the hybrid ICT/SMC system into a **pure SMC A+ setup model** while keeping ICT concepts optional/configurable. The goal is to enforce the mandatory SMC sequence: **Liquidity Sweep → Displacement → BOS/CHoCH → Entry Zone**.

---

## Phase 1: Configuration Updates (config.py)

### 1.1 Add Pure SMC Configuration Constants

**File:** `config.py`

```python
# ============================================================================
# Pure SMC A+ Model Configuration
# ============================================================================
# These settings enforce strict SMC methodology without ICT concepts.
# Enable SMC_PURE_MODE to activate all pure SMC gates.

SMC_PURE_MODE = False  # Master switch - when True, enforces all SMC gates

# --- Mandatory Gates (when SMC_PURE_MODE=True) ---
SMC_REQUIRE_LIQUIDITY_SWEEP = True   # Gate 1: Must have liquidity swept before entry
SMC_REQUIRE_DISPLACEMENT = True      # Gate 2: Must have strong displacement
SMC_MIN_DISPLACEMENT_SCORE = 0.6     # Minimum displacement strength (0.0-1.0)

# --- Zone Strictness for Pure SMC ---
SMC_PURE_ZONE_BUFFER_FACTOR = 0.20   # Tighter zone proximity (vs 0.50 default)
SMC_PURE_MIN_BUFFER_PERCENT = 0.002  # Tighter minimum buffer (vs 0.005 default)
SMC_PURE_MAX_TOUCHES = 2             # Maximum zone touches (vs 6 default)
SMC_PURE_FVG_PARTIAL_FILL = 0.50     # Stricter partial fill (vs 0.75 default)
SMC_PURE_FVG_MAX_FILL = 0.75         # Stricter max fill (vs 0.90 default)

# --- OB+FVG Confluence (A++ Setup) ---
SMC_REQUIRE_OB_FVG_CONFLUENCE = False  # When True, only accept A++ setups
SMC_OB_FVG_OVERLAP_THRESHOLD = 0.30    # 30% overlap required for confluence
```

### 1.2 Update Default TP Mode

```python
# Change from ICT to SMC for pure methodology
DEFAULT_TP_MODE = TPMode.SMC
```

### 1.3 Add Helper Functions

```python
def get_smc_zone_buffer() -> float:
    """Get zone buffer factor based on mode."""
    if SMC_PURE_MODE:
        return SMC_PURE_ZONE_BUFFER_FACTOR
    return SMC_ZONE_BUFFER_FACTOR

def get_smc_max_touches() -> int:
    """Get max touches based on mode."""
    if SMC_PURE_MODE:
        return SMC_PURE_MAX_TOUCHES
    return 6  # Default permissive value
```

---

## Phase 2: Mandatory Liquidity Sweep Gate

### 2.1 Create Liquidity Sweep Detector (smc_detector.py)

**Add new function:**

```python
def check_liquidity_swept(
    liquidity_df: pd.DataFrame,
    trade_direction: int,
    structure_bar_index,
    ohlc: pd.DataFrame,
    recency_window: int = 20
) -> Tuple[bool, Optional[Dict]]:
    """
    Check if liquidity was swept before structure break (SMC mandatory gate).
    
    Pure SMC A+ Model Requirement:
    Price MUST sweep liquidity (take out stops) BEFORE the structure break.
    This is the "inducement" that sets up the reversal.
    
    Sequence: Liquidity Sweep → Displacement → BOS/CHoCH → Entry
    
    Args:
        liquidity_df: DataFrame from smc.liquidity() with 'Liquidity' and 'Swept' columns
        trade_direction: 1 for long (need swept low), -1 for short (need swept high)
        structure_bar_index: Index of the BOS/CHoCH event
        ohlc: OHLC data for price reference
        recency_window: How many bars before structure to look for sweep
    
    Returns:
        Tuple of (has_sweep, details_dict)
        details_dict contains:
        - 'sweep_index': Bar index where sweep occurred
        - 'sweep_level': Price level that was swept
        - 'sweep_type': 'swing_low' or 'swing_high'
    """
```

### 2.2 Integration Points

**File:** `confluence.py` - Add liquidity sweep check to `has_structure_confirmation()`

**File:** `signal_engine.py` - Add gate check before entry zone search:

```python
# After structure confirmation, before entry zone search
if require_liquidity_sweep or SMC_PURE_MODE:
    has_sweep, sweep_details = check_liquidity_swept(
        mtf_analysis.ltf.liquidity,
        trade_direction,
        structure_details['bar_index'],
        ltf_ohlc
    )
    if not has_sweep:
        logger.info(f"[{symbol}] BLOCKED: No liquidity sweep before structure break")
        return None
```

---

## Phase 3: Mandatory Displacement Gate

### 3.1 Create Displacement Detector (smc_detector.py)

**Add new function:**

```python
def detect_displacement(
    ohlc: pd.DataFrame,
    structure_bar_index,
    trade_direction: int,
    lookback: int = 5
) -> Tuple[bool, float, Optional[Dict]]:
    """
    Detect if there was strong displacement (impulsive move) at structure break.
    
    Pure SMC A+ Model Requirement:
    Displacement must create FVG (Fair Value Gap) - this is what makes 
    the move institutional. Weak moves without FVG are retail.
    
    Displacement Criteria:
    1. Large body candles (>70% body to range ratio)
    2. ATR multiple > 1.5x (move larger than normal volatility)
    3. FVG created during the move (required for A+ setup)
    4. Minimal wicks (conviction move)
    
    Args:
        ohlc: OHLC DataFrame
        structure_bar_index: Index of the BOS/CHoCH event
        trade_direction: 1 for bullish displacement, -1 for bearish
        lookback: Bars before structure to analyze
    
    Returns:
        Tuple of (has_displacement, score, details)
        - has_displacement: True if meets minimum threshold
        - score: 0.0-1.0 strength score
        - details: Dict with metrics
    """
```

### 3.2 Integration Points

**File:** `signal_engine.py` - Add displacement gate:

```python
# Check displacement after liquidity sweep
if SMC_REQUIRE_DISPLACEMENT or SMC_PURE_MODE:
    has_displacement, displacement_score, disp_details = detect_displacement(
        ltf_ohlc,
        structure_details['bar_index'],
        trade_direction
    )
    if not has_displacement or displacement_score < SMC_MIN_DISPLACEMENT_SCORE:
        logger.info(f"[{symbol}] BLOCKED: Insufficient displacement "
                   f"(score={displacement_score:.2f} < {SMC_MIN_DISPLACEMENT_SCORE})")
        return None
```

---

## Phase 4: OB+FVG Confluence Detection (A++ Setup)

### 4.1 Create Confluence Detector (entry.py)

**Add new function:**

```python
def find_ob_fvg_confluence(
    order_blocks: pd.DataFrame,
    fvgs: pd.DataFrame,
    trade_direction: int,
    current_price: float,
    overlap_threshold: float = 0.30
) -> List[Dict]:
    """
    Find Order Blocks that overlap with FVGs at the same price level.
    
    This is the A++ highest probability SMC setup:
    - Order Block = institutional footprint (where banks placed orders)
    - FVG = imbalance showing institutional aggression
    - Overlap = confluence of both = highest probability
    
    Args:
        order_blocks: DataFrame with OB columns
        fvgs: DataFrame with FVG columns
        trade_direction: 1 for bullish, -1 for bearish
        current_price: Current market price for proximity filter
        overlap_threshold: Minimum overlap percentage (0.0-1.0)
    
    Returns:
        List of confluence zones with combined metadata
    """
```

### 4.2 Prioritization in Entry Zone Selection

**File:** `entry.py` - Modify `find_entry_zone()`:

```python
def find_entry_zone(...):
    # First, check for A++ OB+FVG confluence zones
    confluence_zones = find_ob_fvg_confluence(
        order_blocks, fvgs, trade_direction, current_price
    )
    
    if confluence_zones:
        # Prioritize confluence zones (A++ setup)
        best_confluence = select_best_confluence_zone(confluence_zones, current_price)
        if best_confluence:
            return {**best_confluence, 'is_confluence': True, 'zone_grade': 'A++'}
    
    # Fallback to single OB or FVG (A+ or A setup)
    # ... existing logic ...
```

---

## Phase 5: Stop Loss Enhancement

### 5.1 Swept Liquidity Reference for SL

**File:** `risk_management.py` - Modify `calculate_sl()`:

```python
def calculate_sl(
    entry_zone: dict,
    direction: int,
    ohlc: Optional[pd.DataFrame] = None,
    volatility_adaptive: bool = True,
    swept_liquidity_level: Optional[float] = None  # NEW PARAMETER
) -> float:
    """
    Pure SMC SL Placement:
    1. Primary: Beyond the swept liquidity level (invalidation)
    2. Secondary: Beyond the entry zone with ATR buffer
    3. Tertiary: Zone-based buffer (fallback)
    
    When swept_liquidity_level is provided (pure SMC mode),
    SL is placed beyond that level + small buffer.
    """
    if swept_liquidity_level is not None:
        # Pure SMC: SL beyond the swept liquidity level
        buffer = _calculate_atr_buffer(ohlc) or (swept_liquidity_level * 0.002)
        if direction == 1:  # Long
            return swept_liquidity_level - buffer
        else:  # Short
            return swept_liquidity_level + buffer
    
    # ... existing ATR-based logic ...
```

---

## Phase 6: Signal Engine Integration

### 6.1 Update generate_signal_from_analysis()

**File:** `signal_engine.py`

```python
def generate_signal_from_analysis(
    ...
    smc_pure_mode: bool = False,  # NEW PARAMETER
    ...
) -> Optional[Signal]:
    """
    Signal Generation with Pure SMC Gates:
    
    When smc_pure_mode=True OR config.SMC_PURE_MODE=True:
    
    Gate 1: HTF Trend Identification (existing)
    Gate 2: Liquidity Sweep (MANDATORY) - NEW
    Gate 3: Displacement (MANDATORY) - NEW  
    Gate 4: BOS/CHoCH Confirmation (existing)
    Gate 5: Entry Zone (OB/FVG, prefer A++ confluence)
    Gate 6: Risk/Reward Validation (existing)
    
    Flow:
    1. Check structure confirmation → get structure_details
    2. Check liquidity sweep → must occur BEFORE structure break
    3. Check displacement → must have strong impulsive move
    4. Find entry zone → prioritize OB+FVG confluence
    5. Calculate SL → reference swept liquidity level
    6. Calculate TP → use TPMode.SMC
    7. Validate R:R
    """
```

### 6.2 Add Pure SMC Strategy Option

**File:** `entry_strategies.py` - Enhance `LIQUIDITY_SMC` strategy:

```python
elif strategy == EntryStrategy.LIQUIDITY_SMC:
    # PURE SMC A+ MODEL
    # All gates are MANDATORY (not just weighted)
    
    # Gate 1: Structure Confirmation (already passed to reach here)
    if not structure_confirmed:
        continue
    
    # Gate 2: Displacement (MANDATORY)
    if not displacement_present:
        continue
    if displacement_score < SMC_MIN_DISPLACEMENT_SCORE:
        continue
    
    # Gate 3: Liquidity Swept (MANDATORY for pure SMC)
    if SMC_REQUIRE_LIQUIDITY_SWEEP:
        if not liquidity_swept:
            continue
    
    # Gate 4: Zone Freshness (max 2 touches for pure SMC)
    if zone['touches'] > SMC_PURE_MAX_TOUCHES:
        continue
    
    # A++ Bonus: OB+FVG Confluence
    ob_fvg_confluence_score = _check_ob_fvg_confluence(...)
    
    # Quality scoring (pure SMC weights)
    weights = {
        'liquidity_swept': 0.25,      # Must have sweep
        'ob_fvg_confluence': 0.25,    # A++ setup bonus
        'freshness': 0.20,            # Zone quality
        'displacement': 0.15,         # Move strength
        'htf_alignment': 0.15,        # Trend direction
        # NO OTE, NO session/kill zone (ICT concepts)
    }
```

---

## Phase 7: Files to Modify

| File | Changes |
|------|---------|
| `config.py` | Add SMC_PURE_MODE and related constants |
| `smc_detector.py` | Add `check_liquidity_swept()`, `detect_displacement()` |
| `entry.py` | Add `find_ob_fvg_confluence()`, update `find_entry_zone()` |
| `risk_management.py` | Add `swept_liquidity_level` param to `calculate_sl()` |
| `confluence.py` | Add sweep/displacement details to `has_structure_confirmation()` |
| `signal_engine.py` | Add mandatory gates, pass sweep details for SL |
| `entry_strategies.py` | Strengthen `LIQUIDITY_SMC` with mandatory gates |

---

## Phase 8: Testing Plan

### 8.1 Unit Tests

```python
# test_pure_smc.py

def test_liquidity_sweep_gate():
    """Verify signals are blocked without liquidity sweep."""
    
def test_displacement_gate():
    """Verify signals are blocked without sufficient displacement."""
    
def test_ob_fvg_confluence_detection():
    """Verify A++ zones are detected when OB overlaps FVG."""
    
def test_sl_references_swept_level():
    """Verify SL is placed beyond swept liquidity level."""
    
def test_pure_smc_mode_enforces_all_gates():
    """Verify SMC_PURE_MODE=True enforces all mandatory gates."""
```

### 8.2 Backtest Comparison

```python
# Run backtest with:
# 1. SMC_PURE_MODE=False (current hybrid behavior)
# 2. SMC_PURE_MODE=True (pure SMC)
# Compare: win rate, R:R achieved, signal frequency
```

---

## Phase 9: Implementation Order

1. **Week 1: Configuration & Detection**
   - [ ] Add config constants (Phase 1)
   - [ ] Implement `check_liquidity_swept()` (Phase 2.1)
   - [ ] Implement `detect_displacement()` (Phase 3.1)

2. **Week 2: Entry Zone Enhancement**
   - [ ] Implement `find_ob_fvg_confluence()` (Phase 4.1)
   - [ ] Update `find_entry_zone()` prioritization (Phase 4.2)
   - [ ] Update SL calculation (Phase 5.1)

3. **Week 3: Signal Engine Integration**
   - [ ] Integrate gates in `generate_signal_from_analysis()` (Phase 6.1)
   - [ ] Enhance `LIQUIDITY_SMC` strategy (Phase 6.2)
   - [ ] Update all callers to pass new parameters

4. **Week 4: Testing & Validation**
   - [ ] Write unit tests (Phase 8.1)
   - [ ] Run backtest comparison (Phase 8.2)
   - [ ] Tune thresholds based on results

---

## Summary: Pure SMC A+ Sequence

```
┌─────────────────────────────────────────────────────────────────┐
│                    PURE SMC A+ SETUP MODEL                     │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  1. HTF TREND        → HH/HL (bullish) or LH/LL (bearish)      │
│         ↓                                                       │
│  2. LIQUIDITY SWEEP  → Price sweeps swing high/low [MANDATORY] │
│         ↓                                                       │
│  3. DISPLACEMENT     → Strong impulsive move + FVG [MANDATORY] │
│         ↓                                                       │
│  4. BOS/CHoCH        → Structure breaks in trade direction     │
│         ↓                                                       │
│  5. ENTRY ZONE       → OB or FVG (A++ if both overlap)         │
│         ↓                                                       │
│  6. ENTRY TRIGGER    → Price retraces to zone                  │
│         ↓                                                       │
│  7. SL PLACEMENT     → Beyond swept liquidity level            │
│         ↓                                                       │
│  8. TP TARGETING     → Opposing zones/swings (TPMode.SMC)      │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

---

## Notes

- **Backward Compatibility**: When `SMC_PURE_MODE=False`, system behaves as current hybrid
- **Gradual Rollout**: Can enable individual gates without full pure mode
- **ICT Concepts Preserved**: OTE, Kill Zones, etc. remain available when needed
- **A++ Priority**: OB+FVG confluence zones are always prioritized regardless of mode
