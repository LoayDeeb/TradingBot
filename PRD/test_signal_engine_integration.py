import json
import os
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

import signal_engine
from config import TradingMode
from snapshot_utils import load_mt5_snapshot
from zone_registry import ZoneRegistry


def _make_timeframe(
    ohlc: pd.DataFrame,
    swing_hl: pd.DataFrame | None = None,
    bos_choch: pd.DataFrame | None = None,
    order_blocks: pd.DataFrame | None = None,
    fvg: pd.DataFrame | None = None,
    liquidity: pd.DataFrame | None = None,
    timeframe: str = "",
    recency_window: int = 20,
) -> SimpleNamespace:
    return SimpleNamespace(
        ohlc=ohlc,
        swing_hl=swing_hl if swing_hl is not None else pd.DataFrame(),
        bos_choch=bos_choch if bos_choch is not None else pd.DataFrame(),
        order_blocks=order_blocks if order_blocks is not None else pd.DataFrame(),
        fvg=fvg if fvg is not None else pd.DataFrame(),
        liquidity=liquidity if liquidity is not None else pd.DataFrame(),
        timeframe=timeframe,
        swing_length=0,
        recency_window=recency_window,
    )


def _select_dealing_range(ohlc: pd.DataFrame, current_price: float):
    highs = ohlc["high"]
    lows = ohlc["low"]
    if highs.empty or lows.empty:
        return None

    low_idx_min = lows.idxmin()
    high_idx_max = highs.idxmax()
    candidates = [(low_idx_min, high_idx_max)]

    lows_below = lows[lows <= current_price]
    if not lows_below.empty:
        candidates.append((lows_below.idxmax(), high_idx_max))

    highs_above = highs[highs >= current_price]
    if not highs_above.empty:
        candidates.append((low_idx_min, highs_above.idxmin()))

    for low_idx, high_idx in candidates:
        range_low = float(ohlc.loc[low_idx, "low"])
        range_high = float(ohlc.loc[high_idx, "high"])
        if range_high <= range_low:
            continue
        position = (current_price - range_low) / (range_high - range_low)
        if position <= 0.30:
            return low_idx, high_idx, "discount", 1
        if position >= 0.70:
            return low_idx, high_idx, "premium", -1

    return None


def _build_swing_hl(low_idx, high_idx) -> pd.DataFrame:
    if low_idx == high_idx:
        return pd.DataFrame()
    return pd.DataFrame({"HighLow": [-1, 1]}, index=[low_idx, high_idx])


def test_signal_engine_integration_snapshot(tmp_path, monkeypatch):
    _, frames = load_mt5_snapshot()
    ltf = frames["ltf"].copy()
    mtf = frames["mtf"].copy()
    htf = frames["htf"].copy()

    current_price = float(ltf["close"].iloc[-1])
    range_selection = _select_dealing_range(ltf, current_price)
    if range_selection is None:
        pytest.skip("Could not find a premium/discount range in snapshot data.")

    low_idx, high_idx, zone_type, trade_direction = range_selection
    ltf_swing_hl = _build_swing_hl(low_idx, high_idx)
    if ltf_swing_hl.empty:
        pytest.skip("Could not build swing points from snapshot data.")

    structure_index = ltf.index[-2] if len(ltf.index) > 2 else ltf.index[-1]
    bos_choch = pd.DataFrame(
        {"BOS": [trade_direction], "CHOCH": [0], "Level": [current_price]},
        index=[structure_index],
    )

    zone_index = ltf.index[-5] if len(ltf.index) > 5 else ltf.index[-1]
    zone_size = max(0.5, (ltf["high"].iloc[-1] - ltf["low"].iloc[-1]) * 0.2)
    order_blocks = pd.DataFrame(
        {
            "OB": [trade_direction],
            "Top": [current_price + zone_size],
            "Bottom": [current_price - zone_size],
            "MitigatedIndex": [0.0],
            "BrokenIndex": [0.0],
        },
        index=[zone_index],
    )

    fvg = pd.DataFrame(
        {
            "FVG": [0],
            "Top": [current_price],
            "Bottom": [current_price],
            "MitigatedIndex": [0.0],
            "BrokenIndex": [0.0],
        },
        index=[zone_index],
    )
    liquidity = pd.DataFrame(columns=["Liquidity", "Level", "Swept"])

    mtf_analysis = SimpleNamespace(
        htf=_make_timeframe(htf, swing_hl=pd.DataFrame(), bos_choch=bos_choch, timeframe="H4"),
        mtf=_make_timeframe(mtf, swing_hl=pd.DataFrame(), bos_choch=bos_choch, timeframe="H1"),
        ltf=_make_timeframe(
            ltf,
            swing_hl=ltf_swing_hl,
            bos_choch=bos_choch,
            order_blocks=order_blocks,
            fvg=fvg,
            liquidity=liquidity,
            timeframe="M15",
        ),
        timeframes={"htf": "H4", "mtf": "H1", "ltf": "M15"},
    )

    trace_path = tmp_path / "decision_traces.jsonl"
    monkeypatch.setenv("AUDIT_LOG_PATH", str(trace_path))
    monkeypatch.setattr(signal_engine.DISPLACEMENT, "min_score", 0.0)
    monkeypatch.setattr(signal_engine, "_ZONE_REGISTRY", ZoneRegistry())
    signal_engine._RISK_GUARD.reset()

    signal = signal_engine.generate_signal_from_analysis(
        symbol="XAUUSD",
        trading_mode=TradingMode.INTRADAY,
        account_balance=10_000.0,
        mtf_analysis=mtf_analysis,
        risk_percent=1.0,
        min_confluence=0,
        min_rr=0.0,
        pip_value=1.0,
        pip_size=0.01,
        using_default_balance=True,
        require_liquidity_sweep=False,
        require_htf_bias_alignment=False,
        skip_freshness_check=True,
        allow_trend_following=True,
        allow_extreme_zone_entries=True,
        allow_near_zone=True,
        skip_mitigation_check=True,
    )

    assert signal is not None, "Expected a signal from snapshot integration run."
    assert signal.symbol == "XAUUSD"
    assert signal.signal_type in {"BUY", "SELL"}
    assert signal.entry_price is not None
    assert signal.metadata.get("zone_type") == zone_type


def test_decision_trace_emitted_for_block(tmp_path, monkeypatch):
    trace_path = tmp_path / "decision_traces.jsonl"
    monkeypatch.setenv("AUDIT_LOG_PATH", str(trace_path))
    monkeypatch.setattr(signal_engine, "_ZONE_REGISTRY", ZoneRegistry())
    signal_engine._RISK_GUARD.reset()

    empty = pd.DataFrame()
    mtf_analysis = SimpleNamespace(
        htf=_make_timeframe(empty),
        mtf=_make_timeframe(empty),
        ltf=_make_timeframe(empty),
        timeframes={"htf": "H4", "mtf": "H1", "ltf": "M15"},
    )

    signal = signal_engine.generate_signal_from_analysis(
        symbol="XAUUSD",
        trading_mode=TradingMode.INTRADAY,
        account_balance=10_000.0,
        mtf_analysis=mtf_analysis,
        risk_percent=1.0,
        min_confluence=0,
        min_rr=0.0,
        pip_value=1.0,
        pip_size=0.01,
        using_default_balance=True,
        require_liquidity_sweep=False,
        require_htf_bias_alignment=False,
        skip_freshness_check=True,
        allow_trend_following=True,
        allow_near_zone=True,
        skip_mitigation_check=True,
    )

    assert signal is None
    assert trace_path.exists(), "Expected decision trace log to be written."

    lines = trace_path.read_text(encoding="utf-8").splitlines()
    assert lines, "Expected at least one decision trace entry."

    payload = json.loads(lines[0])

    assert payload["symbol"] == "XAUUSD"
    assert any(
        gate["name"] == "input" and gate["passed"] is False for gate in payload["gates"]
    ), "Expected an input gate block to be recorded."
