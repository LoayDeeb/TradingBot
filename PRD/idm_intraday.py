"""
IDM Intraday Module (standalone signal generator).

This module builds a daily map (PDH/PDL + Asia AH/AL), waits for a sweep
of those levels, confirms displacement + LTF structure shift, and then
selects an OB/FVG entry zone for a TradeIntent-style output.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, date
from typing import List, Optional, Dict, Tuple
import logging

import pandas as pd

from config import MARKET_SESSIONS, DISPLACEMENT, IDM
from mtf_analyzer import MTFAnalysis
from order_block_detector import detect_order_blocks, find_extreme_ob
from fvg_detector import get_valid_fvgs
from risk_management import _calculate_atr

logger = logging.getLogger(__name__)


@dataclass
class DailyMap:
    trading_date: date
    pdh: float
    pdl: float
    ah: float
    al: float
    asia_range: float
    atr: float
    skip_idm: bool = False
    skip_reason: Optional[str] = None
    allow_asia_sweeps: bool = True


@dataclass
class SweepContext:
    sweep_side: str  # "buy_side" or "sell_side"
    level_type: str  # "ah" | "al" | "pdh" | "pdl"
    level_price: float
    sweep_price: float
    sweep_time: datetime
    sweep_index: int
    reclaim: bool


@dataclass
class EntryZone:
    zone_type: str  # "order_block" | "fvg"
    top: float
    bottom: float
    entry_price: float
    formed_index: int
    invalidation: float
    zone_id: Optional[str] = None


@dataclass
class Target:
    price: float
    size_pct: float
    source: str


@dataclass
class IDMIntent:
    module: str
    direction: str  # "LONG" or "SHORT"
    entry_type: str  # "limit" or "market"
    entry_price: float
    entry_zone: Tuple[float, float]
    stop_loss: float
    targets: List[Target]
    confidence: float
    metadata: Dict[str, object] = field(default_factory=dict)


def generate_idm_intraday_intent_with_reason(
    symbol: str,
    mtf_analysis: MTFAnalysis,
    require_reclaim: bool = False,
    max_minutes_after_sweep: int = 120,
) -> Tuple[Optional[IDMIntent], str]:
    ltf = mtf_analysis.ltf.ohlc
    if ltf is None or ltf.empty:
        return None, "no_ltf_ohlc"

    daily_map = _compute_daily_map(ltf)
    if daily_map is None:
        return None, "no_daily_map"
    if daily_map.skip_idm:
        return None, f"skip_daily_map:{daily_map.skip_reason or 'unknown'}"

    sweep = _detect_sweep(ltf, daily_map, require_reclaim=require_reclaim)
    if sweep is None:
        return None, "no_sweep"

    trade_direction = -1 if sweep.sweep_side == "buy_side" else 1

    structure_idx = _find_structure_shift(
        mtf_analysis.ltf.bos_choch,
        ltf,
        sweep.sweep_time,
        trade_direction,
        max_minutes=max_minutes_after_sweep,
    )
    if structure_idx is None:
        return None, "no_structure_shift"

    displacement_idx = _find_displacement(
        ltf,
        sweep.sweep_price,
        sweep.sweep_index,
        trade_direction,
        daily_map.atr,
    )
    if displacement_idx is None:
        return None, "no_displacement"

    zone = _select_entry_zone(
        ltf,
        mtf_analysis.ltf.swing_hl,
        mtf_analysis.ltf.order_blocks,
        mtf_analysis.ltf.fvg,
        displacement_idx,
        trade_direction,
    )
    if zone is None:
        return None, "no_entry_zone"

    atr = daily_map.atr
    buffer = atr * 0.1 if atr > 0 else 0.0
    if trade_direction == 1:
        stop_loss = min(zone.invalidation, sweep.sweep_price) - buffer
    else:
        stop_loss = max(zone.invalidation, sweep.sweep_price) + buffer

    targets: List[Target] = []
    if trade_direction == 1:
        if daily_map.ah > zone.entry_price:
            targets.append(Target(price=daily_map.ah, size_pct=0.5, source="asia_high"))
        if daily_map.pdh > zone.entry_price:
            targets.append(Target(price=daily_map.pdh, size_pct=0.5, source="pdh"))
    else:
        if daily_map.al < zone.entry_price:
            targets.append(Target(price=daily_map.al, size_pct=0.5, source="asia_low"))
        if daily_map.pdl < zone.entry_price:
            targets.append(Target(price=daily_map.pdl, size_pct=0.5, source="pdl"))

    if not targets:
        return None, "no_targets"

    confidence = 0.7 if sweep.reclaim else 0.6
    confidence = min(1.0, max(0.1, confidence))

    metadata = {
        "symbol": symbol,
        "trade_direction": trade_direction,
        "sweep_level": sweep.level_type,
        "sweep_time": sweep.sweep_time.isoformat(),
        "structure_index": structure_idx,
        "displacement_index": displacement_idx,
        "entry_zone_type": zone.zone_type,
        "entry_zone_index": zone.formed_index,
        "entry_zone_top": zone.top,
        "entry_zone_bottom": zone.bottom,
        "daily_map": {
            "pdh": daily_map.pdh,
            "pdl": daily_map.pdl,
            "ah": daily_map.ah,
            "al": daily_map.al,
            "asia_range": daily_map.asia_range,
        },
    }

    return IDMIntent(
        module="idm_intraday",
        direction="LONG" if trade_direction == 1 else "SHORT",
        entry_type="limit",
        entry_price=zone.entry_price,
        entry_zone=(zone.top, zone.bottom),
        stop_loss=stop_loss,
        targets=targets,
        confidence=confidence,
        metadata=metadata,
    ), "ok"


def _get_price_columns(ohlc: pd.DataFrame) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    high_col = "high" if "high" in ohlc.columns else ("High" if "High" in ohlc.columns else None)
    low_col = "low" if "low" in ohlc.columns else ("Low" if "Low" in ohlc.columns else None)
    close_col = "close" if "close" in ohlc.columns else ("Close" if "Close" in ohlc.columns else None)
    return high_col, low_col, close_col


def _as_utc_times(ohlc: pd.DataFrame) -> pd.Series:
    if "time" not in ohlc.columns:
        return pd.Series(dtype="datetime64[ns, UTC]")
    times = pd.to_datetime(ohlc["time"], utc=True, errors="coerce")
    return times


def _day_mask(times: pd.Series, day: date) -> pd.Series:
    if times.empty:
        return pd.Series([False] * 0)
    return times.dt.date == day


def _session_mask(times: pd.Series, day: date, start_hour: int, end_hour: int) -> pd.Series:
    if times.empty:
        return pd.Series([False] * 0)
    same_day = times.dt.date == day
    hours = times.dt.hour
    return same_day & (hours >= start_hour) & (hours < end_hour)


def _compute_daily_map(
    ohlc: pd.DataFrame,
    max_asia_range_atr: float = 1.5,
    atr_period: int = 14,
) -> Optional[DailyMap]:
    if ohlc is None or ohlc.empty:
        return None

    high_col, low_col, _ = _get_price_columns(ohlc)
    if high_col is None or low_col is None:
        return None

    times = _as_utc_times(ohlc)
    if times.isna().all():
        return None

    last_time = times.iloc[-1]
    if pd.isna(last_time):
        return None

    trade_day = last_time.date()
    available_days = sorted(set(times.dropna().dt.date.tolist()))
    prev_day = None
    for day in reversed(available_days):
        if day < trade_day:
            prev_day = day
            break

    if prev_day is None:
        return DailyMap(
            trading_date=trade_day,
            pdh=0.0,
            pdl=0.0,
            ah=0.0,
            al=0.0,
            asia_range=0.0,
            atr=0.0,
            skip_idm=True,
            skip_reason="no_previous_day",
        )

    prev_mask = _day_mask(times, prev_day)
    if not prev_mask.any():
        return DailyMap(
            trading_date=trade_day,
            pdh=0.0,
            pdl=0.0,
            ah=0.0,
            al=0.0,
            asia_range=0.0,
            atr=0.0,
            skip_idm=True,
            skip_reason="no_previous_day",
        )

    pdh = float(ohlc.loc[prev_mask, high_col].max())
    pdl = float(ohlc.loc[prev_mask, low_col].min())

    asia = MARKET_SESSIONS.get("asian", {"start": 0, "end": 8})
    asia_mask = _session_mask(times, trade_day, asia["start"], asia["end"])
    if not asia_mask.any():
        return DailyMap(
            trading_date=trade_day,
            pdh=pdh,
            pdl=pdl,
            ah=0.0,
            al=0.0,
            asia_range=0.0,
            atr=0.0,
            skip_idm=True,
            skip_reason="no_asia_session",
        )

    ah = float(ohlc.loc[asia_mask, high_col].max())
    al = float(ohlc.loc[asia_mask, low_col].min())
    asia_range = abs(ah - al)

    atr = _calculate_atr(ohlc, period=atr_period)
    skip_idm = False
    skip_reason = None
    allow_asia_sweeps = True
    if atr > 0 and asia_range > (atr * max_asia_range_atr):
        # Soft gate: disable Asia sweeps but keep PDH/PDL sweeps
        allow_asia_sweeps = False
        skip_reason = "asia_range_too_large"

    _log_daily_map(
        trade_day=trade_day,
        pdh=pdh,
        pdl=pdl,
        ah=ah,
        al=al,
        asia_range=asia_range,
        atr=atr,
        cap=max_asia_range_atr,
        asia_start=asia["start"],
        asia_end=asia["end"],
        atr_period=atr_period,
        allow_asia_sweeps=allow_asia_sweeps,
        skip_idm=skip_idm,
        skip_reason=skip_reason,
    )

    return DailyMap(
        trading_date=trade_day,
        pdh=pdh,
        pdl=pdl,
        ah=ah,
        al=al,
        asia_range=asia_range,
        atr=atr,
        skip_idm=skip_idm,
        skip_reason=skip_reason,
        allow_asia_sweeps=allow_asia_sweeps,
    )


def _detect_sweep(
    ohlc: pd.DataFrame,
    daily_map: DailyMap,
    require_reclaim: bool = True,
) -> Optional[SweepContext]:
    if daily_map.skip_idm:
        return None

    high_col, low_col, close_col = _get_price_columns(ohlc)
    if high_col is None or low_col is None or close_col is None:
        return None

    times = _as_utc_times(ohlc)
    if times.isna().all():
        return None

    london = MARKET_SESSIONS.get("london", {"start": 7, "end": 16})
    ny = MARKET_SESSIONS.get("new_york", {"start": 12, "end": 21})
    sweep_start = london["start"]
    sweep_end = ny.get("end", 21)

    window_mask = _session_mask(times, daily_map.trading_date, sweep_start, sweep_end)
    if not window_mask.any():
        return None

    atr = daily_map.atr
    tolerance = atr * IDM.sweep_tolerance_atr if atr > 0 else 0.0

    levels = []
    if daily_map.allow_asia_sweeps:
        levels.extend([
            ("ah", daily_map.ah, "buy_side"),
            ("al", daily_map.al, "sell_side"),
        ])
    levels.extend([
        ("pdh", daily_map.pdh, "buy_side"),
        ("pdl", daily_map.pdl, "sell_side"),
    ])

    swept_sides = set()
    sweep_context: Optional[SweepContext] = None

    for idx, row in ohlc.loc[window_mask].iterrows():
        bar_high = row.get(high_col)
        bar_low = row.get(low_col)
        bar_close = row.get(close_col)
        if pd.isna(bar_high) or pd.isna(bar_low) or pd.isna(bar_close):
            continue

        for level_type, level_price, side in levels:
            if level_price <= 0:
                continue
            if side == "buy_side":
                if bar_high >= level_price + tolerance:
                    reclaim = bar_close <= level_price
                    swept_sides.add("buy_side")
                    if not require_reclaim or reclaim:
                        sweep_context = SweepContext(
                            sweep_side=side,
                            level_type=level_type,
                            level_price=level_price,
                            sweep_price=float(bar_high),
                            sweep_time=times.loc[idx].to_pydatetime(),
                            sweep_index=int(idx) if isinstance(idx, int) else int(ohlc.index.get_loc(idx)),
                            reclaim=reclaim,
                        )
                        break
            else:
                if bar_low <= level_price - tolerance:
                    reclaim = bar_close >= level_price
                    swept_sides.add("sell_side")
                    if not require_reclaim or reclaim:
                        sweep_context = SweepContext(
                            sweep_side=side,
                            level_type=level_type,
                            level_price=level_price,
                            sweep_price=float(bar_low),
                            sweep_time=times.loc[idx].to_pydatetime(),
                            sweep_index=int(idx) if isinstance(idx, int) else int(ohlc.index.get_loc(idx)),
                            reclaim=reclaim,
                        )
                        break

        if sweep_context is not None:
            break

    if "buy_side" in swept_sides and "sell_side" in swept_sides:
        return None

    return sweep_context


def _log_daily_map(
    *,
    trade_day: date,
    pdh: float,
    pdl: float,
    ah: float,
    al: float,
    asia_range: float,
    atr: float,
    cap: float,
    asia_start: int,
    asia_end: int,
    atr_period: int,
    allow_asia_sweeps: bool,
    skip_idm: bool,
    skip_reason: Optional[str],
) -> None:
    seen = getattr(_log_daily_map, "_seen_days", set())
    if trade_day in seen:
        return
    seen.add(trade_day)
    _log_daily_map._seen_days = seen

    ratio = (asia_range / atr) if atr > 0 else 0.0
    logger.info(
        "[IDM DailyMap] date=%s pdh=%.5f pdl=%.5f ah=%.5f al=%.5f "
        "asia_range=%.5f atr=%.5f ratio=%.2f cap=%.2f "
        "asia_window=%02d-%02d atr_period=%d allow_asia_sweeps=%s "
        "skip_idm=%s reason=%s",
        trade_day,
        pdh,
        pdl,
        ah,
        al,
        asia_range,
        atr,
        ratio,
        cap,
        asia_start,
        asia_end,
        atr_period,
        str(allow_asia_sweeps),
        str(skip_idm),
        skip_reason or "none",
    )


def _find_structure_shift(
    bos_choch: pd.DataFrame,
    ohlc: pd.DataFrame,
    sweep_time: datetime,
    trade_direction: int,
    max_minutes: int = 120,
) -> Optional[int]:
    if bos_choch is None or bos_choch.empty:
        return None
    if trade_direction not in (1, -1):
        return None

    times = _as_utc_times(ohlc)
    if times.isna().all():
        return None

    latest_time = sweep_time + timedelta(minutes=max_minutes)

    for idx in bos_choch.index:
        if idx not in ohlc.index:
            continue
        bar_time = times.loc[idx]
        if pd.isna(bar_time):
            continue
        if bar_time <= sweep_time or bar_time > latest_time:
            continue

        row = bos_choch.loc[idx]
        for col in ("CHOCH", "CHoCH", "BOS"):
            if col not in row:
                continue
            val = row.get(col, 0)
            if pd.notna(val) and int(val) == trade_direction:
                return int(idx) if isinstance(idx, int) else int(ohlc.index.get_loc(idx))

    return None


def _find_displacement(
    ohlc: pd.DataFrame,
    sweep_price: float,
    sweep_index: int,
    trade_direction: int,
    atr: float,
    max_bars: int = 10,
) -> Optional[int]:
    if atr <= 0:
        return None
    if trade_direction not in (1, -1):
        return None

    _, _, close_col = _get_price_columns(ohlc)
    if close_col is None:
        return None

    min_move = atr * DISPLACEMENT.min_atr_multiple
    last_idx = min(len(ohlc) - 1, sweep_index + max_bars)

    for idx in range(sweep_index + 1, last_idx + 1):
        if idx not in ohlc.index:
            continue
        bar_close = ohlc.loc[idx, close_col]
        if pd.isna(bar_close):
            continue
        move = float(bar_close) - sweep_price
        if trade_direction == 1 and move >= min_move:
            return idx
        if trade_direction == -1 and -move >= min_move:
            return idx

    return None


def _select_entry_zone(
    ohlc: pd.DataFrame,
    swing_hl: pd.DataFrame,
    order_blocks_df: pd.DataFrame,
    fvg_df: pd.DataFrame,
    displacement_index: int,
    trade_direction: int,
) -> Optional[EntryZone]:
    if ohlc is None or ohlc.empty:
        return None

    obs = detect_order_blocks(
        ohlc,
        swing_hl,
        trade_direction,
        displacement_start_idx=displacement_index,
        order_blocks_df=order_blocks_df,
    )
    selected_ob = find_extreme_ob(obs, ohlc, displacement_index) if obs else None
    if selected_ob is None and obs:
        obs.sort(key=lambda item: int(item.index) if isinstance(item.index, int) else 0)
        selected_ob = obs[-1]

    selected_fvg = None
    fvgs = get_valid_fvgs(
        ohlc,
        trade_direction,
        fvg_df=fvg_df,
    )
    if fvgs:
        for fvg in fvgs:
            if isinstance(fvg.index, int) and fvg.index >= displacement_index:
                selected_fvg = fvg
        if selected_fvg is None:
            selected_fvg = fvgs[-1]

    if selected_ob is not None:
        entry_price = selected_ob.midpoint
        invalidation = selected_ob.bottom if trade_direction == 1 else selected_ob.top
        return EntryZone(
            zone_type="order_block",
            top=selected_ob.top,
            bottom=selected_ob.bottom,
            entry_price=entry_price,
            formed_index=int(selected_ob.index) if isinstance(selected_ob.index, int) else displacement_index,
            invalidation=float(invalidation),
            zone_id=None,
        )

    if selected_fvg is not None:
        entry_price = selected_fvg.ce_level
        invalidation = selected_fvg.bottom if trade_direction == 1 else selected_fvg.top
        return EntryZone(
            zone_type="fvg",
            top=selected_fvg.top,
            bottom=selected_fvg.bottom,
            entry_price=entry_price,
            formed_index=int(selected_fvg.index) if isinstance(selected_fvg.index, int) else displacement_index,
            invalidation=float(invalidation),
            zone_id=None,
        )

    return None


def generate_idm_intraday_intent(
    symbol: str,
    mtf_analysis: MTFAnalysis,
    require_reclaim: bool = False,
    max_minutes_after_sweep: int = 120,
) -> Optional[IDMIntent]:
    intent, _reason = generate_idm_intraday_intent_with_reason(
        symbol,
        mtf_analysis,
        require_reclaim=require_reclaim,
        max_minutes_after_sweep=max_minutes_after_sweep,
    )
    return intent
