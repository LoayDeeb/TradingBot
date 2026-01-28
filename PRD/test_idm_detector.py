"""Tests for IDM (Inducement) detector."""

import pytest
import pandas as pd
import numpy as np

from idm_detector import (
    detect_idm,
    check_idm_swept,
    get_active_idm,
    score_idm_confluence,
    IDMType,
    IDMLevel,
    _find_structure_events,
    _classify_idm,
)


def _create_ohlc(prices: list, base_price: float = 100.0) -> pd.DataFrame:
    """Create OHLC DataFrame from a list of (open, high, low, close) tuples."""
    data = []
    for i, (o, h, l, c) in enumerate(prices):
        data.append({
            'open': base_price + o,
            'high': base_price + h,
            'low': base_price + l,
            'close': base_price + c,
            'volume': 1000,
        })
    return pd.DataFrame(data)


def _create_swing_hl(swings: dict) -> pd.DataFrame:
    """Create swing high/low DataFrame from {index: direction} dict."""
    data = {'HighLow': [0] * (max(swings.keys()) + 1 if swings else 0)}
    df = pd.DataFrame(data)
    for idx, direction in swings.items():
        df.loc[idx, 'HighLow'] = direction
    return df


def _create_bos_choch(events: list) -> pd.DataFrame:
    """Create BOS/CHoCH DataFrame from list of (index, 'BOS'|'CHoCH', direction)."""
    max_idx = max(e[0] for e in events) + 1 if events else 0
    data = {'BOS': [0] * max_idx, 'CHOCH': [0] * max_idx}
    df = pd.DataFrame(data)
    for idx, event_type, direction in events:
        # Normalize CHoCH to CHOCH for consistency with detector
        col = 'CHOCH' if event_type == 'CHoCH' else event_type
        df.loc[idx, col] = direction
    return df


class TestIDMClassification:
    """Tests for IDM type classification."""

    def test_major_idm_classification(self):
        """IDM >= 0.8 ATR should be classified as MAJOR."""
        atr = 1.0
        swing_size = 1.0  # 1.0 ATR = MAJOR
        result = _classify_idm(swing_size, atr)
        assert result == IDMType.MAJOR

    def test_minor_idm_classification(self):
        """IDM >= 0.5 ATR and < 0.8 ATR should be MINOR."""
        atr = 1.0
        swing_size = 0.6  # 0.6 ATR = MINOR
        result = _classify_idm(swing_size, atr)
        assert result == IDMType.MINOR

    def test_weak_idm_classification(self):
        """IDM < 0.5 ATR should be WEAK."""
        atr = 1.0
        swing_size = 0.3  # 0.3 ATR = WEAK
        result = _classify_idm(swing_size, atr)
        assert result == IDMType.WEAK

    def test_zero_atr_defaults_to_minor(self):
        """Zero ATR should default to MINOR classification."""
        result = _classify_idm(1.0, 0.0)
        assert result == IDMType.MINOR


class TestStructureEventExtraction:
    """Tests for extracting structure events from BOS/CHoCH DataFrame."""

    def test_extract_bos_events(self):
        """Should extract BOS events correctly."""
        bos_choch = _create_bos_choch([
            (5, 'BOS', 1),
            (10, 'BOS', 1),
        ])
        events = _find_structure_events(bos_choch)
        assert len(events) == 2
        assert events[0] == (5, 'BOS', 1)
        assert events[1] == (10, 'BOS', 1)

    def test_extract_choch_events(self):
        """Should extract CHoCH events correctly."""
        bos_choch = _create_bos_choch([
            (5, 'CHoCH', -1),
        ])
        events = _find_structure_events(bos_choch)
        assert len(events) == 1
        assert events[0] == (5, 'CHoCH', -1)

    def test_events_sorted_by_index(self):
        """Events should be sorted by bar index."""
        bos_choch = _create_bos_choch([
            (10, 'BOS', 1),
            (5, 'CHoCH', 1),
        ])
        events = _find_structure_events(bos_choch)
        assert events[0][0] < events[1][0]

    def test_empty_dataframe_returns_empty_list(self):
        """Empty DataFrame should return empty list."""
        events = _find_structure_events(pd.DataFrame())
        assert events == []


class TestIDMDetection:
    """Tests for core IDM detection logic."""

    def test_detect_idm_in_uptrend(self):
        """Should detect sell-side IDM (pullback low) in uptrend."""
        # Create uptrend with pullback - need 15+ bars for ATR calculation
        # Base bars with ~1.0 ATR (high-low range) to make swing size within limits
        base_bars = [(i * 0.1, i * 0.1 + 1.0, i * 0.1, i * 0.1 + 0.5) for i in range(15)]
        # Trend bars with pullback - swing size ~0.8 which is ~0.8 ATR
        trend_bars = [
            (1.5, 2.0, 1.4, 1.8),    # 15 - before BOS
            (1.8, 2.2, 1.7, 2.1),    # 16 - BOS (swing high at 102.2)
            (2.1, 2.1, 1.8, 1.9),    # 17 - pullback starts
            (1.9, 2.0, 1.6, 1.7),    # 18 - IDM (lowest point 101.6, swing = 0.6)
            (1.7, 2.3, 1.6, 2.2),    # 19 - reversal
            (2.2, 2.5, 2.1, 2.4),    # 20 - continuation
            (2.4, 2.8, 2.3, 2.7),    # 21 - next BOS
        ]
        ohlc = _create_ohlc(base_bars + trend_bars)
        
        swing_hl = _create_swing_hl({
            16: 1,   # Swing high at BOS
            18: -1,  # Swing low (IDM candidate)
            21: 1,   # Next swing high
        })
        
        bos_choch = _create_bos_choch([
            (16, 'BOS', 1),
            (21, 'BOS', 1),
        ])
        
        result = detect_idm(ohlc, swing_hl, bos_choch)
        
        # Should detect IDM at index 18
        assert result.loc[18, 'IDM'] == -1  # Sell-side IDM
        assert result.loc[18, 'IDMPrice'] is not None

    def test_detect_idm_in_downtrend(self):
        """Should detect buy-side IDM (pullback high) in downtrend."""
        # Create downtrend with pullback - need 15+ bars for ATR calculation
        # Base bars with ~1.0 ATR
        base_bars = [(i * 0.1, i * 0.1 + 1.0, i * 0.1, i * 0.1 + 0.5) for i in range(15)]
        # Trend bars with smaller pullback - swing ~0.6 which is ~0.6 ATR
        trend_bars = [
            (0.0, 0.3, -0.3, -0.1),    # 15 - before BOS
            (-0.1, 0.1, -0.6, -0.4),   # 16 - BOS (swing low at 99.4)
            (-0.4, -0.1, -0.5, -0.2),  # 17 - pullback starts
            (-0.2, 0.2, -0.3, 0.0),    # 18 - IDM (highest point 100.2, swing = 0.8)
            (0.0, 0.1, -0.6, -0.5),    # 19 - reversal down
            (-0.5, -0.3, -1.0, -0.8),  # 20 - continuation
            (-0.8, -0.6, -1.4, -1.2),  # 21 - next BOS
        ]
        ohlc = _create_ohlc(base_bars + trend_bars)
        
        swing_hl = _create_swing_hl({
            16: -1,  # Swing low at BOS
            18: 1,   # Swing high (IDM candidate)
            21: -1,  # Next swing low
        })
        
        bos_choch = _create_bos_choch([
            (16, 'BOS', -1),
            (21, 'BOS', -1),
        ])
        
        result = detect_idm(ohlc, swing_hl, bos_choch)
        
        # Should detect IDM at index 18
        assert result.loc[18, 'IDM'] == 1  # Buy-side IDM
        assert result.loc[18, 'IDMPrice'] is not None

    def test_detect_idm_uses_first_internal_swing(self):
        """
        SMC: Should use the FIRST internal swing after BOS/CHoCH as the trap zone.

        The first pullback is where retail traders get trapped thinking the move is over.
        This is the IDM (Inducement) that smart money sweeps before continuing.
        """
        base_bars = [(i * 0.1, i * 0.1 + 1.0, i * 0.1, i * 0.1 + 0.5) for i in range(15)]
        trend_bars = [
            (1.5, 2.0, 1.4, 1.8),    # 15
            (1.8, 2.2, 1.7, 2.1),    # 16 - BOS
            (2.1, 2.1, 1.8, 1.9),    # 17
            (1.9, 2.0, 1.6, 1.7),    # 18 - FIRST internal swing low (this is IDM!)
            (1.8, 2.0, 1.7, 1.9),    # 19
            (1.9, 2.1, 1.7, 1.9),    # 20 - second internal swing low (NOT IDM)
            (2.0, 2.4, 1.9, 2.2),    # 21
            (2.2, 2.6, 2.1, 2.5),    # 22 - next BOS
        ]
        ohlc = _create_ohlc(base_bars + trend_bars)

        swing_hl = _create_swing_hl({
            16: 1,
            18: -1,
            20: -1,
            22: 1,
        })

        bos_choch = _create_bos_choch([
            (16, 'BOS', 1),
            (22, 'BOS', 1),
        ])

        result = detect_idm(ohlc, swing_hl, bos_choch)

        # SMC: IDM is the FIRST pullback (index 18), not the last (index 20)
        assert (result['IDM'] != 0).sum() == 1
        assert result.loc[18, 'IDM'] == -1  # First pullback is the trap

    def test_no_idm_without_internal_swing(self):
        """Should not detect IDM if no internal swing between structure breaks."""
        ohlc = _create_ohlc([
            (0, 1, 0, 1),
            (1, 2, 1, 2),
            (2, 3, 2, 3),  # BOS
            (3, 4, 3, 4),
            (4, 5, 4, 5),  # Next BOS - no pullback
        ])
        
        swing_hl = _create_swing_hl({
            2: 1,
            4: 1,
        })
        
        bos_choch = _create_bos_choch([
            (2, 'BOS', 1),
            (4, 'BOS', 1),
        ])
        
        result = detect_idm(ohlc, swing_hl, bos_choch)
        
        # No internal swings between 2 and 4, so no IDM
        assert (result['IDM'] != 0).sum() == 0

    def test_empty_inputs_return_empty_result(self):
        """Empty inputs should return DataFrame with zeros."""
        ohlc = _create_ohlc([(0, 1, 0, 1)] * 10)
        
        result = detect_idm(ohlc, pd.DataFrame(), pd.DataFrame())
        
        assert 'IDM' in result.columns
        assert (result['IDM'] == 0).all()


class TestIDMSweepDetection:
    """Tests for IDM sweep detection."""

    def test_sweep_detected_when_price_breaks_level(self):
        """Should mark IDM as swept when price breaks through."""
        ohlc = _create_ohlc([
            (0, 1, 0, 1),       # 0
            (1, 2, 0.5, 1.5),   # 1
            (1.5, 2, 1, 1.2),   # 2 - IDM at low (100.5 if we set IDMPrice)
            (1.2, 1.5, 0.9, 1.4),# 3
            (1.4, 1.6, 0.3, 1.5),# 4 - sweeps below 0.5, closes above
        ])
        
        # Create IDM DataFrame manually
        idm_df = pd.DataFrame(index=ohlc.index)
        idm_df['IDM'] = 0
        idm_df['IDMPrice'] = None
        idm_df['IDMType'] = None
        idm_df['IDMSwept'] = False
        idm_df['IDMSweepBar'] = None
        idm_df['IDMStructureStart'] = None
        
        idm_df.loc[2, 'IDM'] = -1  # Sell-side IDM
        idm_df.loc[2, 'IDMPrice'] = 100.5
        idm_df.loc[2, 'IDMType'] = 'minor'
        
        result = check_idm_swept(ohlc, idm_df)
        
        assert result.loc[2, 'IDMSwept'] == True
        assert result.loc[2, 'IDMSweepBar'] == 4

    def test_no_sweep_without_reversal(self):
        """Should not mark swept if no reversal candle (config dependent)."""
        ohlc = _create_ohlc([
            (0, 1, 0, 1),
            (1, 2, 0.5, 1.5),
            (1.5, 2, 1, 1.2),   # IDM
            (1.2, 1.3, 0.3, 0.4),# Breaks below but closes below too
        ])
        
        idm_df = pd.DataFrame(index=ohlc.index)
        idm_df['IDM'] = 0
        idm_df['IDMPrice'] = None
        idm_df['IDMType'] = None
        idm_df['IDMSwept'] = False
        idm_df['IDMSweepBar'] = None
        idm_df['IDMStructureStart'] = None
        
        idm_df.loc[2, 'IDM'] = -1
        idm_df.loc[2, 'IDMPrice'] = 101.0  # Low at index 2
        idm_df.loc[2, 'IDMType'] = 'minor'
        
        result = check_idm_swept(ohlc, idm_df)
        
        # With require_reversal_candle=True, no sweep detected
        assert result.loc[2, 'IDMSwept'] == False

    def test_sweep_ignored_after_structure_end(self):
        """Should not mark sweep if it occurs after the next structure break."""
        ohlc = _create_ohlc([
            (0, 1, 0, 1),        # 0
            (1, 2, 0.8, 1.5),    # 1
            (1.5, 2, 1.0, 1.2),  # 2 - IDM
            (1.2, 1.6, 1.1, 1.4),# 3
            (1.4, 1.7, 1.2, 1.5),# 4 - structure end
            (1.5, 1.8, 0.6, 1.6),# 5 - sweep after structure end
        ])

        idm_df = pd.DataFrame(index=ohlc.index)
        idm_df['IDM'] = 0
        idm_df['IDMPrice'] = None
        idm_df['IDMType'] = None
        idm_df['IDMSwept'] = False
        idm_df['IDMSweepBar'] = None
        idm_df['IDMStructureStart'] = None
        idm_df['IDMStructureEnd'] = None

        idm_df.loc[2, 'IDM'] = -1
        idm_df.loc[2, 'IDMPrice'] = 100.9
        idm_df.loc[2, 'IDMType'] = 'minor'
        idm_df.loc[2, 'IDMStructureEnd'] = 4

        result = check_idm_swept(ohlc, idm_df)

        assert result.loc[2, 'IDMSwept'] == False


class TestGetActiveIDM:
    """Tests for getting relevant active IDM for entries."""

    def test_get_idm_for_long_entry(self):
        """For LONG, should return sell-side IDM that was swept."""
        idm_df = pd.DataFrame({
            'IDM': [0, 0, -1, 0, 0],
            'IDMPrice': [None, None, 99.5, None, None],
            'IDMType': [None, None, 'major', None, None],
            'IDMSwept': [False, False, True, False, False],
            'IDMSweepBar': [None, None, 4, None, None],
            'IDMStructureStart': [None, None, 0, None, None],
        })
        
        result = get_active_idm(idm_df, direction=1, current_price=100.0)
        
        assert result is not None
        assert result.direction == -1  # Sell-side
        assert result.swept == True
        assert result.idm_type == IDMType.MAJOR

    def test_get_idm_for_short_entry(self):
        """For SHORT, should return buy-side IDM that was swept."""
        idm_df = pd.DataFrame({
            'IDM': [0, 0, 1, 0, 0],
            'IDMPrice': [None, None, 100.5, None, None],
            'IDMType': [None, None, 'minor', None, None],
            'IDMSwept': [False, False, True, False, False],
            'IDMSweepBar': [None, None, 4, None, None],
            'IDMStructureStart': [None, None, 0, None, None],
        })
        
        result = get_active_idm(idm_df, direction=-1, current_price=100.0)
        
        assert result is not None
        assert result.direction == 1  # Buy-side
        assert result.swept == True

    def test_returns_none_when_not_swept(self):
        """Should return None if IDM exists but not swept."""
        idm_df = pd.DataFrame({
            'IDM': [0, 0, -1, 0, 0],
            'IDMPrice': [None, None, 99.5, None, None],
            'IDMType': [None, None, 'major', None, None],
            'IDMSwept': [False, False, False, False, False],
            'IDMSweepBar': [None, None, None, None, None],
            'IDMStructureStart': [None, None, 0, None, None],
        })
        
        result = get_active_idm(idm_df, direction=1, current_price=100.0, require_swept=True)
        
        assert result is None

    def test_returns_most_recent_idm(self):
        """Should return the most recent IDM when multiple exist."""
        idm_df = pd.DataFrame({
            'IDM': [-1, 0, -1, 0, 0],
            'IDMPrice': [99.0, None, 99.5, None, None],
            'IDMType': ['minor', None, 'major', None, None],
            'IDMSwept': [True, False, True, False, False],
            'IDMSweepBar': [1, None, 4, None, None],
            'IDMStructureStart': [0, None, 1, None, None],
        })
        
        result = get_active_idm(idm_df, direction=1, current_price=100.0)
        
        assert result is not None
        assert result.bar_index == 2  # Most recent


class TestIDMConfluenceScoring:
    """Tests for IDM confluence scoring."""

    def test_score_bonus_for_swept_idm(self):
        """Should return score bonus when IDM was swept."""
        idm_df = pd.DataFrame({
            'IDM': [0, 0, -1, 0, 0],
            'IDMPrice': [None, None, 99.5, None, None],
            'IDMType': [None, None, 'major', None, None],
            'IDMSwept': [False, False, True, False, False],
            'IDMSweepBar': [None, None, 4, None, None],
            'IDMStructureStart': [None, None, 0, None, None],
        })
        
        score, idm = score_idm_confluence(idm_df, direction=1, entry_price=100.0)
        
        assert score > 0
        assert idm is not None

    def test_zero_score_without_idm(self):
        """Should return zero score if no relevant IDM."""
        idm_df = pd.DataFrame({
            'IDM': [0, 0, 0, 0, 0],
            'IDMPrice': [None, None, None, None, None],
            'IDMType': [None, None, None, None, None],
            'IDMSwept': [False, False, False, False, False],
            'IDMSweepBar': [None, None, None, None, None],
            'IDMStructureStart': [None, None, None, None, None],
        })
        
        score, idm = score_idm_confluence(idm_df, direction=1, entry_price=100.0)
        
        assert score == 0.0
        assert idm is None

    def test_major_idm_scores_higher_than_minor(self):
        """Major IDM should get higher score multiplier than minor."""
        major_df = pd.DataFrame({
            'IDM': [-1],
            'IDMPrice': [99.5],
            'IDMType': ['major'],
            'IDMSwept': [True],
            'IDMSweepBar': [1],
            'IDMStructureStart': [0],
        })
        
        minor_df = pd.DataFrame({
            'IDM': [-1],
            'IDMPrice': [99.5],
            'IDMType': ['minor'],
            'IDMSwept': [True],
            'IDMSweepBar': [1],
            'IDMStructureStart': [0],
        })
        
        major_score, _ = score_idm_confluence(major_df, direction=1, entry_price=100.0)
        minor_score, _ = score_idm_confluence(minor_df, direction=1, entry_price=100.0)
        
        assert major_score > minor_score


class TestSMCEntryZoneTiming:
    """Tests for SMC-style entry zone timing validation."""

    def test_validate_entry_zone_after_sweep(self):
        """Entry zone formed after IDM sweep should be valid."""
        from idm_detector import validate_entry_zone_timing, IDMLevel, IDMType

        idm_level = IDMLevel(
            price=99.5,
            direction=-1,
            bar_index=5,
            idm_type=IDMType.MAJOR,
            swept=True,
            sweep_bar_index=10,
            structure_start_idx=0,
            structure_end_idx=15,
            displacement_bar_index=11,
        )

        # Entry zone formed at bar 12 (after sweep at bar 10) - should be valid
        is_valid, reason = validate_entry_zone_timing(idm_level, entry_zone_bar_index=12)
        assert is_valid is True
        assert reason == "valid"

    def test_validate_entry_zone_before_sweep_invalid(self):
        """Entry zone formed before IDM sweep should be invalid."""
        from idm_detector import validate_entry_zone_timing, IDMLevel, IDMType

        idm_level = IDMLevel(
            price=99.5,
            direction=-1,
            bar_index=5,
            idm_type=IDMType.MAJOR,
            swept=True,
            sweep_bar_index=10,
            structure_start_idx=0,
            structure_end_idx=15,
            displacement_bar_index=11,
        )

        # Entry zone formed at bar 8 (before sweep at bar 10) - should be invalid
        is_valid, reason = validate_entry_zone_timing(idm_level, entry_zone_bar_index=8)
        assert is_valid is False
        assert "before_sweep" in reason

    def test_validate_no_idm_allows_entry(self):
        """When no IDM detected, entry should be allowed."""
        from idm_detector import validate_entry_zone_timing

        is_valid, reason = validate_entry_zone_timing(None, entry_zone_bar_index=5)
        assert is_valid is True
        assert reason == "no_idm_detected"

    def test_validate_idm_not_swept_blocks_entry(self):
        """When IDM exists but not swept, entry should be blocked."""
        from idm_detector import validate_entry_zone_timing, IDMLevel, IDMType

        idm_level = IDMLevel(
            price=99.5,
            direction=-1,
            bar_index=5,
            idm_type=IDMType.MAJOR,
            swept=False,  # Not swept!
            sweep_bar_index=None,
            structure_start_idx=0,
            structure_end_idx=15,
        )

        is_valid, reason = validate_entry_zone_timing(idm_level, entry_zone_bar_index=12)
        assert is_valid is False
        assert reason == "idm_not_swept"


class TestGetMinimumEntryBar:
    """Tests for get_minimum_entry_bar function."""

    def test_returns_sweep_bar_when_no_displacement(self):
        """Should return sweep bar index when no displacement detected."""
        from idm_detector import get_minimum_entry_bar, IDMLevel, IDMType

        idm_level = IDMLevel(
            price=99.5,
            direction=-1,
            bar_index=5,
            idm_type=IDMType.MAJOR,
            swept=True,
            sweep_bar_index=10,
            structure_start_idx=0,
            structure_end_idx=15,
            displacement_bar_index=None,  # No displacement
        )

        min_bar = get_minimum_entry_bar(idm_level)
        assert min_bar == 10  # Sweep bar

    def test_returns_displacement_bar_when_present(self):
        """Should return displacement bar index when displacement detected."""
        from idm_detector import get_minimum_entry_bar, IDMLevel, IDMType

        idm_level = IDMLevel(
            price=99.5,
            direction=-1,
            bar_index=5,
            idm_type=IDMType.MAJOR,
            swept=True,
            sweep_bar_index=10,
            structure_start_idx=0,
            structure_end_idx=15,
            displacement_bar_index=12,  # Displacement detected
        )

        min_bar = get_minimum_entry_bar(idm_level)
        assert min_bar == 12  # Displacement bar (stricter)

    def test_returns_none_when_no_idm(self):
        """Should return None when no IDM provided."""
        from idm_detector import get_minimum_entry_bar

        min_bar = get_minimum_entry_bar(None)
        assert min_bar is None

    def test_returns_none_when_not_swept(self):
        """Should return None when IDM not swept."""
        from idm_detector import get_minimum_entry_bar, IDMLevel, IDMType

        idm_level = IDMLevel(
            price=99.5,
            direction=-1,
            bar_index=5,
            idm_type=IDMType.MAJOR,
            swept=False,  # Not swept
            sweep_bar_index=None,
            structure_start_idx=0,
            structure_end_idx=15,
        )

        min_bar = get_minimum_entry_bar(idm_level)
        assert min_bar is None


class TestDisplacementDetection:
    """Tests for displacement detection after IDM sweep."""

    def test_displacement_detected_after_sweep(self):
        """Should detect displacement candle after IDM sweep."""
        # Create OHLC with enough bars for ATR calculation and clear displacement
        # Need 15+ bars for ATR, then our setup bars
        # Use consistent ~1.0 ATR range for base bars
        base_bars = [(i * 0.1, i * 0.1 + 1.0, i * 0.1, i * 0.1 + 0.5) for i in range(15)]

        # Now add bars for the IDM setup with clear displacement
        # IDM at bar 17 (100.5), sweep at bar 19 (breaks below), displacement at bar 20
        setup_bars = [
            (1.5, 2.0, 1.4, 1.8),     # 15
            (1.8, 2.2, 1.5, 2.0),     # 16
            (2.0, 2.1, 0.5, 0.8),     # 17 - IDM (swing low at 100.5)
            (0.8, 1.2, 0.6, 1.0),     # 18
            (1.0, 1.2, 0.3, 1.1),     # 19 - sweep (goes below 100.5, closes above)
            (1.1, 3.5, 1.0, 3.2),     # 20 - DISPLACEMENT! Strong bullish move >1 ATR
        ]
        ohlc = _create_ohlc(base_bars + setup_bars)

        idm_df = pd.DataFrame(index=ohlc.index)
        idm_df['IDM'] = 0
        idm_df['IDMPrice'] = None
        idm_df['IDMType'] = None
        idm_df['IDMSwept'] = False
        idm_df['IDMSweepBar'] = None
        idm_df['IDMStructureStart'] = None
        idm_df['IDMStructureEnd'] = None
        idm_df['IDMDisplacementBar'] = None

        idm_df.loc[17, 'IDM'] = -1  # Sell-side IDM
        idm_df.loc[17, 'IDMPrice'] = 100.5  # Low price of bar 17
        idm_df.loc[17, 'IDMType'] = 'major'
        idm_df.loc[17, 'IDMStructureEnd'] = 25  # Allow sweep detection

        result = check_idm_swept(ohlc, idm_df)

        # Should detect sweep and displacement
        assert result.loc[17, 'IDMSwept'] == True
        assert result.loc[17, 'IDMSweepBar'] == 19
        # Displacement at bar 20 (strong move away from IDM, close at 103.2 vs IDM at 100.5)
        # Move size = 103.2 - 100.5 = 2.7, which is > 1.0 ATR
        assert result.loc[17, 'IDMDisplacementBar'] == 20


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
