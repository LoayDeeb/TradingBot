# Implementation Plan: IDM (Inducement) Detection System

## Overview

**IDM (Inducement)** is the extreme point of the last pullback within a market structure leg that acts as a liquidity trap for retail traders. Smart money sweeps these points before continuing the trend.

### Key Concept
```
Bullish Example:
    High (BOS target)
      ↑
   ━━━━━━━━━━━━━━━━━━━━━
      ↑        ↓ IDM (minor low in pullback)
      ↑     ↗ 
      ↑  ↗   ← Sweep IDM then continue up
    Low ━━━━━━━━━━━━━━━━━
```

IDM is NOT the same as general liquidity - it's specifically the **internal swing point between structure breaks** that gets swept before continuation.

---

## Phase 1: Core IDM Detection Module

### 1.1 Create `idm_detector.py`

```python
# New file: idm_detector.py
"""
IDM (Inducement) Detector

Detects internal swing points between BOS/CHoCH events that act as
liquidity traps for retail traders before smart money continuation.
"""

import pandas as pd
import logging
from typing import Optional, List, Tuple
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)


class IDMType(Enum):
    """Classification of inducement points."""
    MAJOR = "major"      # Clear internal swing, high probability
    MINOR = "minor"      # Smaller internal swing, medium probability
    WEAK = "weak"        # Barely visible swing, low probability


@dataclass
class IDMLevel:
    """Represents a detected inducement level."""
    price: float
    direction: int           # 1 = buy-side IDM (high), -1 = sell-side IDM (low)
    bar_index: int
    idm_type: IDMType
    swept: bool = False
    sweep_bar_index: Optional[int] = None
    structure_start_idx: int = 0  # BOS/CHoCH that started this leg
    structure_end_idx: Optional[int] = None  # Next BOS/CHoCH (if exists)


def detect_idm(
    ohlc: pd.DataFrame,
    swing_hl: pd.DataFrame,
    bos_choch: pd.DataFrame,
    lookback: int = 50,
) -> pd.DataFrame:
    """
    Detect IDM (Inducement) points between structure breaks.
    
    IDM is the internal swing point within a structure leg that:
    1. Forms AFTER a BOS/CHoCH
    2. Is the extreme point of the pullback
    3. Gets swept before the next structure break
    
    Args:
        ohlc: OHLC DataFrame with standard columns
        swing_hl: Swing highs/lows from SMC library (HighLow column: 1/-1)
        bos_choch: Structure breaks from SMC library (BOS/CHoCH columns)
        lookback: Number of bars to analyze
        
    Returns:
        DataFrame with IDM detections:
        - IDM: 1 (buy-side IDM/high), -1 (sell-side IDM/low), 0 (none)
        - IDMPrice: Price level of the IDM
        - IDMType: major/minor/weak classification
        - IDMSwept: Whether the IDM has been swept
        - IDMSweepBar: Bar index where sweep occurred
    """
    pass  # Implementation in Phase 1


def check_idm_swept(
    ohlc: pd.DataFrame,
    idm_df: pd.DataFrame,
    current_bar_index: Optional[int] = None,
) -> pd.DataFrame:
    """
    Check which IDM levels have been swept by price action.
    
    An IDM is "swept" when price trades through the level but then
    reverses, indicating liquidity was taken.
    
    Args:
        ohlc: OHLC DataFrame
        idm_df: DataFrame from detect_idm()
        current_bar_index: Optional bar to limit analysis (for backtesting)
        
    Returns:
        Updated idm_df with IDMSwept and IDMSweepBar columns populated
    """
    pass  # Implementation in Phase 1


def get_active_idm(
    idm_df: pd.DataFrame,
    direction: int,
    current_price: float,
    require_unswept: bool = True,
) -> Optional[IDMLevel]:
    """
    Get the most relevant active IDM level for entry validation.
    
    For LONG entries: Look for sell-side IDM (direction=-1) that was swept
    For SHORT entries: Look for buy-side IDM (direction=1) that was swept
    
    Args:
        idm_df: DataFrame from detect_idm()
        direction: Trade direction (1=LONG, -1=SHORT)
        current_price: Current market price
        require_unswept: If False, return IDM even if not yet swept
        
    Returns:
        Most relevant IDMLevel or None
    """
    pass  # Implementation in Phase 1
```

### 1.2 Configuration (`config.py` additions)

```python
@dataclass
class IDMConfig:
    """Inducement detection and gating settings."""
    enabled: bool = True
    
    # Detection settings
    min_swing_size_atr: float = 0.3     # Minimum swing size as ATR multiple
    max_swing_size_atr: float = 2.0     # Maximum (larger = external, not IDM)
    lookback_bars: int = 50
    
    # Classification thresholds
    major_atr_threshold: float = 0.8    # >= this = major IDM
    minor_atr_threshold: float = 0.5    # >= this = minor IDM
    # Below minor = weak IDM
    
    # Sweep detection
    sweep_tolerance_atr: float = 0.1    # How far past IDM counts as sweep
    require_reversal_candle: bool = True # Require rejection after sweep
    
    # Gating (signal filtering)
    require_idm_sweep: bool = False     # If True, block entries without IDM sweep
    prefer_idm_sweep: bool = True       # If True, score IDM sweep as confluence
    idm_sweep_score_bonus: float = 0.15 # Confluence score bonus for swept IDM
    
    # Which IDM types to consider
    accept_major: bool = True
    accept_minor: bool = True
    accept_weak: bool = False           # Weak IDMs are usually noise


IDM = IDMConfig()
```

---

## Phase 2: Integration with Existing Modules

### 2.1 Update `signal_engine.py`

Add IDM detection to the feature computation pipeline:

```python
# In generate_signal() or _compute_features():

# After getting structure breaks
idm_df = idm_detector.detect_idm(ohlc, swing_hl, bos_choch)
idm_df = idm_detector.check_idm_swept(ohlc, idm_df)

# Store in feature cache
feature_cache.set(symbol, timeframe, 'idm', idm_df)
```

### 2.2 Update `confluence_detector.py`

Add IDM sweep as a confluence factor:

```python
# In calculate_confluence_score():

def _score_idm_sweep(
    idm_df: pd.DataFrame,
    direction: int,
    entry_price: float,
) -> float:
    """
    Score IDM sweep confluence.
    
    Returns bonus if relevant IDM was swept before entry.
    """
    if not IDM.prefer_idm_sweep:
        return 0.0
    
    # For LONG: check if sell-side IDM was swept
    # For SHORT: check if buy-side IDM was swept
    opposite_dir = -direction
    
    relevant_idm = idm_detector.get_active_idm(
        idm_df, 
        direction=opposite_dir,
        current_price=entry_price,
        require_unswept=False  # We want swept ones
    )
    
    if relevant_idm and relevant_idm.swept:
        # Bonus based on IDM type
        type_multipliers = {
            IDMType.MAJOR: 1.0,
            IDMType.MINOR: 0.7,
            IDMType.WEAK: 0.3,
        }
        multiplier = type_multipliers.get(relevant_idm.idm_type, 0.5)
        return IDM.idm_sweep_score_bonus * multiplier
    
    return 0.0
```

### 2.3 Update `entry.py` (Optional Gate)

Add IDM sweep as an optional entry gate:

```python
# In find_entry_zone() or validate_entry():

if IDM.require_idm_sweep:
    idm_df = feature_cache.get(symbol, timeframe, 'idm')
    if idm_df is not None:
        relevant_idm = idm_detector.get_active_idm(
            idm_df,
            direction=-direction,  # Opposite side IDM
            current_price=entry_price,
        )
        if not relevant_idm or not relevant_idm.swept:
            return GateResult(
                gate_name="idm_sweep",
                passed=False,
                reason="No IDM sweep detected before entry",
            )
```

---

## Phase 3: Chart Visualization

### 3.1 Update `chart_generator.py`

Add IDM markers to signal charts:

```python
def _draw_idm_markers(
    ax,
    ohlc: pd.DataFrame,
    idm_df: pd.DataFrame,
    visible_range: Tuple[int, int],
):
    """
    Draw IDM levels on chart.
    
    - Triangle markers at IDM price levels
    - Different colors for swept vs unswept
    - Labels showing IDM type
    """
    for idx, row in idm_df.iterrows():
        if idx < visible_range[0] or idx > visible_range[1]:
            continue
        
        direction = row.get('IDM', 0)
        if direction == 0:
            continue
        
        price = row.get('IDMPrice')
        swept = row.get('IDMSwept', False)
        idm_type = row.get('IDMType', 'minor')
        
        # Color: orange for unswept, green for swept (trap sprung)
        color = '#00C853' if swept else '#FF9800'
        
        # Marker: triangle pointing to where liquidity sits
        marker = 'v' if direction == 1 else '^'
        
        ax.scatter(
            idx, price,
            marker=marker,
            s=80,
            color=color,
            edgecolors='white',
            linewidth=0.5,
            zorder=5,
        )
        
        # Label
        label = f"IDM ({idm_type[0].upper()})"
        if swept:
            label += " ✓"
        ax.annotate(
            label,
            (idx, price),
            xytext=(5, 5 if direction == 1 else -15),
            textcoords='offset points',
            fontsize=7,
            color=color,
        )
```

---

## Phase 4: Audit & Learning Integration

### 4.1 Update `feature_snapshot.py`

Capture IDM state in signal snapshots:

```python
# In capture_signal_features():

idm_features = {
    'idm_detected': False,
    'idm_swept': False,
    'idm_type': None,
    'idm_price': None,
    'idm_distance_atr': None,
    'bars_since_idm_sweep': None,
}

if idm_df is not None and not idm_df.empty:
    relevant_idm = idm_detector.get_active_idm(
        idm_df, -direction, current_price
    )
    if relevant_idm:
        idm_features['idm_detected'] = True
        idm_features['idm_swept'] = relevant_idm.swept
        idm_features['idm_type'] = relevant_idm.idm_type.value
        idm_features['idm_price'] = relevant_idm.price
        # ... etc

features['idm'] = idm_features
```

### 4.2 Update `signal_audit.py`

Add IDM gate to decision traces:

```python
# Add to gate results list:
GateResult(
    gate_name="idm_confluence",
    passed=True,  # or False if required and missing
    score=idm_score,
    details={
        'idm_type': idm_type,
        'swept': swept,
        'sweep_bar_index': sweep_idx,
    }
)
```

---

## Phase 5: Testing

### 5.1 Create `test_idm_detector.py`

```python
import pytest
import pandas as pd
from idm_detector import detect_idm, check_idm_swept, get_active_idm, IDMType


class TestIDMDetection:
    """Tests for IDM detection logic."""
    
    def test_detect_idm_in_uptrend(self):
        """Should detect sell-side IDM (pullback low) in uptrend."""
        pass
    
    def test_detect_idm_in_downtrend(self):
        """Should detect buy-side IDM (pullback high) in downtrend."""
        pass
    
    def test_idm_between_structure_breaks(self):
        """IDM must be between BOS/CHoCH events."""
        pass
    
    def test_idm_sweep_detection(self):
        """Should mark IDM as swept when price trades through."""
        pass
    
    def test_idm_classification(self):
        """Should classify IDM as major/minor/weak based on size."""
        pass
    
    def test_no_idm_in_ranging_market(self):
        """Should not detect false IDM in sideways price action."""
        pass
```

---

## File Changes Summary

| File | Change Type | Description |
|------|-------------|-------------|
| `idm_detector.py` | **NEW** | Core IDM detection module |
| `config.py` | MODIFY | Add `IDMConfig` dataclass |
| `signal_engine.py` | MODIFY | Integrate IDM into feature pipeline |
| `confluence_detector.py` | MODIFY | Add IDM sweep scoring |
| `entry.py` | MODIFY | Optional IDM gate |
| `chart_generator.py` | MODIFY | Draw IDM markers |
| `feature_snapshot.py` | MODIFY | Capture IDM in snapshots |
| `signal_audit.py` | MODIFY | Add IDM gate to traces |
| `test_idm_detector.py` | **NEW** | Unit tests |
| `AGENTS.md` | MODIFY | Add IDM patterns |

---

## Implementation Order

1. **Phase 1**: Core detection (`idm_detector.py` + `config.py`) - 2-3 hours
2. **Phase 2**: Integration with signal engine - 1-2 hours
3. **Phase 3**: Chart visualization - 1 hour
4. **Phase 4**: Audit/learning integration - 1 hour
5. **Phase 5**: Testing - 1-2 hours

**Total estimated time: 6-10 hours**

---

## Key Design Decisions

1. **IDM vs Liquidity**: IDM is a SUBSET of liquidity - specifically internal swings between structure breaks. General liquidity pools (from `liquidity_detector.py`) remain separate.

2. **Default Gate Behavior**: `require_idm_sweep=False` by default to avoid blocking valid signals. Use `prefer_idm_sweep=True` to score it as confluence.

3. **IDM Classification**: Major/Minor/Weak based on ATR multiple helps filter noise while keeping high-probability setups.

4. **Backtest Compatibility**: All functions accept `current_bar_index` parameter to avoid look-ahead bias.

---

## AGENTS.md Updates

Add to AGENTS.md when complete:

```markdown
- IDM (Inducement) is the internal swing point between structure breaks that gets swept before continuation
- IDM detection requires both swing_hl and bos_choch DataFrames from SMC library
- For LONG entries, look for sell-side IDM sweep; for SHORT, look for buy-side IDM sweep
- IDM sweep is optional confluence by default (require_idm_sweep=False, prefer_idm_sweep=True)
- IDM classification: major (>=0.8 ATR), minor (>=0.5 ATR), weak (<0.5 ATR)
```
