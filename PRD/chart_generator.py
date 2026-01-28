import pandas as pd
import matplotlib
import logging

# Use a non-interactive backend for headless chart generation.
matplotlib.use("Agg")

import mplfinance as mpf
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import matplotlib.dates as mdates
from models import Signal
from datetime import datetime, timedelta, timezone
import os
import glob as glob_module
from typing import Optional, Tuple, Dict
from uuid import uuid4

logger = logging.getLogger(__name__)

# Maximum age for chart files before cleanup (in hours)
CHART_MAX_AGE_HOURS = 24

# Throttle cleanup to avoid excessive file system operations
_last_cleanup_time: float = 0.0
_CLEANUP_INTERVAL_SECONDS = 300  # Run cleanup at most every 5 minutes


def cleanup_old_charts(max_age_hours: int = CHART_MAX_AGE_HOURS, force: bool = False) -> int:
    """
    Remove chart files older than max_age_hours to prevent disk space accumulation.

    Args:
        max_age_hours: Maximum age in hours for chart files
        force: If True, run cleanup even if throttle interval hasn't passed

    Returns:
        Number of files deleted
    """
    global _last_cleanup_time
    import time
    
    current_time = time.time()
    
    # Skip cleanup if we've run it recently (unless forced)
    if not force and (current_time - _last_cleanup_time) < _CLEANUP_INTERVAL_SECONDS:
        return 0
    
    _last_cleanup_time = current_time
    
    chart_dir = 'charts'
    if not os.path.exists(chart_dir):
        return 0

    deleted_count = 0
    # Use UTC timestamps for consistent comparison across DST transitions
    # time.time() returns UTC seconds since epoch, matching os.path.getmtime()
    import time
    cutoff_timestamp = time.time() - (max_age_hours * 3600)

    # Also enforce a maximum number of chart files to prevent unbounded disk usage
    # This handles edge cases where cleanup throttling allows accumulation
    MAX_CHART_FILES = 500
    all_chart_files = glob_module.glob(os.path.join(chart_dir, '*.png'))
    
    # First pass: delete by age
    for chart_file in all_chart_files:
        try:
            file_mtime_timestamp = os.path.getmtime(chart_file)
            if file_mtime_timestamp < cutoff_timestamp:
                os.remove(chart_file)
                deleted_count += 1
        except OSError as e:
            # File may have been deleted by another process, or permission issue
            logger.debug(f"Could not delete chart file {chart_file}: {e}")

    # Second pass: if still too many files, delete oldest until under limit
    remaining_files = glob_module.glob(os.path.join(chart_dir, '*.png'))
    if len(remaining_files) > MAX_CHART_FILES:
        # Sort by modification time (oldest first)
        try:
            files_with_mtime = [(f, os.path.getmtime(f)) for f in remaining_files]
            files_with_mtime.sort(key=lambda x: x[1])
            
            excess_count = len(remaining_files) - MAX_CHART_FILES + 50  # Leave some headroom
            for chart_file, _ in files_with_mtime[:excess_count]:
                try:
                    os.remove(chart_file)
                    deleted_count += 1
                except OSError as e:
                    logger.debug(f"Could not delete excess chart file {chart_file}: {e}")
        except Exception as e:
            logger.debug(f"Error during excess chart cleanup: {e}")

    if deleted_count > 0:
        logger.debug(f"Cleaned up {deleted_count} old chart files")

    return deleted_count


def generate_chart(
    ohlc: pd.DataFrame, 
    signal: Signal, 
    order_blocks: Optional[pd.DataFrame] = None,
    fvg: Optional[pd.DataFrame] = None,
    liquidity: Optional[pd.DataFrame] = None,
    bos_choch: Optional[pd.DataFrame] = None
) -> str:
    """
    Generate candlestick chart with the last 100 candles, including Order Blocks, FVG zones, 
    Entry/SL/TP levels, liquidity levels, and BOS/CHoCH labels.
    
    Args:
        ohlc: DataFrame with OHLC data (columns: open, high, low, close, volume)
        signal: Signal object containing trade setup details
        order_blocks: DataFrame with Order Block data (columns: Top, Bottom, OB)
        fvg: DataFrame with FVG data (columns: Top, Bottom, FVG, MitigatedIndex)
        liquidity: DataFrame with liquidity data (columns: Level, Swept)
        bos_choch: DataFrame with BOS/CHoCH data (columns: Level, BOS)
        
    Returns:
        Path to the generated PNG image
        
    Raises:
        ValueError: If OHLC data is None or empty
    """
    if ohlc is None or ohlc.empty:
        raise ValueError("Cannot generate chart: empty OHLC data")
    
    last_100 = ohlc.tail(100).copy()
    window_index = last_100.index
    
    # Check for and handle NaN values in critical OHLC columns
    ohlc_cols = ['open', 'high', 'low', 'close']
    for col in ohlc_cols:
        if col in last_100.columns and last_100[col].isna().any():
            # Forward fill NaN values as a best-effort fix
            last_100[col] = last_100[col].ffill()
            # If first values are NaN, back fill
            last_100[col] = last_100[col].bfill()
            logger.warning(f"OHLC data contained NaN in {col} column, filled with adjacent values")

    index_positions = {idx: pos for pos, idx in enumerate(window_index)}
    volume_enabled = True

    if 'volume' not in last_100.columns:
        if 'tick_volume' in last_100.columns:
            last_100['volume'] = last_100['tick_volume']
        elif 'real_volume' in last_100.columns:
            last_100['volume'] = last_100['real_volume']
        else:
            volume_enabled = False
    
    # Handle NaN and all-zero volume to prevent mplfinance issues
    if volume_enabled and 'volume' in last_100.columns:
        if last_100['volume'].isna().any():
            last_100['volume'] = last_100['volume'].ffill().bfill().fillna(0)
            logger.warning("Volume data contained NaN values, filled with adjacent/zero values")
        # Disable volume if all values are zero (causes mplfinance rendering issues)
        if (last_100['volume'] == 0).all():
            volume_enabled = False
            logger.debug("Volume column is all zeros, disabling volume display")
    
    # Drop redundant volume columns to avoid mplfinance confusion
    cols_to_drop = [c for c in ['tick_volume', 'real_volume'] if c in last_100.columns]
    if cols_to_drop:
        last_100 = last_100.drop(columns=cols_to_drop)
    
    index_to_x = index_positions
    x_min = 0.0
    x_max = float(len(last_100))
    bar_width = 1.0

    if 'time' in last_100.columns:
        time_values = pd.to_datetime(last_100['time'], errors='coerce')
        if time_values.isna().any():
            logger.warning("Time data contains NaNs; dropping invalid rows before plotting")
            valid_mask = time_values.notna()
            last_100 = last_100.loc[valid_mask].copy()
            time_values = time_values.loc[valid_mask]
            if last_100.empty:
                raise ValueError("Cannot generate chart: no valid time values")
            window_index = last_100.index
            index_positions = {idx: pos for pos, idx in enumerate(window_index)}

        index_to_x = {
            idx: mdates.date2num(ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else ts)
            for idx, ts in zip(window_index, time_values)
        }
        x_values = sorted(index_to_x.values())
        if len(x_values) >= 2:
            diffs = [b - a for a, b in zip(x_values, x_values[1:]) if b > a]
            if diffs:
                bar_width = min(diffs)
        if x_values:
            x_min = x_values[0]
            x_max = x_values[-1] + bar_width
        last_100.set_index('time', inplace=True)
    
    chart_dir = 'charts'
    os.makedirs(chart_dir, exist_ok=True)
    
    # Include microseconds and UUID fragment to prevent filename collisions under high throughput
    # Use UTC for consistent timestamps across time zones
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    filename = os.path.join(chart_dir, f"{signal.symbol}_{signal.signal_type}_{timestamp}_{uuid4().hex[:6]}.png")
    
    fig = None
    try:
        fig, axes = mpf.plot(
            last_100,
            type='candle',
            style='charles',
            volume=volume_enabled,
            title=f"{signal.symbol} - {signal.signal_type}",
            returnfig=True,
            figsize=(12, 8)
        )

        ax = axes[0]

        _draw_order_blocks(ax, order_blocks, last_100, index_to_x, bar_width, x_max)
        _draw_fvgs(ax, fvg, last_100, index_to_x, bar_width, x_max)
        _draw_liquidity(ax, liquidity, last_100, index_to_x)
        _draw_trade_levels(ax, signal, last_100, x_min, x_max)
        _draw_bos_choch_labels(ax, bos_choch, last_100, index_to_x)

        # Constrain x-axis to visible data range to prevent massive image dimensions
        # This is critical when using datetime indices (matplotlib date numbers)
        ax.set_xlim(x_min, x_max)

        fig.savefig(filename, dpi=100, bbox_inches='tight')

        # Periodically cleanup old charts (non-blocking, errors logged but not propagated)
        try:
            cleanup_old_charts()
        except Exception as cleanup_err:
            logger.debug(f"Non-critical: chart cleanup failed: {cleanup_err}")

        return filename
    finally:
        # Ensure matplotlib figure is always closed to prevent memory leaks
        if fig is not None:
            plt.close(fig)


def _resolve_index_position(idx, ohlc: pd.DataFrame, index_positions: Optional[dict]) -> Optional[float]:
    """Resolve a DataFrame index to a plotted x-position for the current window."""
    if idx in ohlc.index:
        if isinstance(idx, (pd.Timestamp, datetime)):
            try:
                return float(mdates.date2num(idx.to_pydatetime() if hasattr(idx, "to_pydatetime") else idx))
            except Exception:
                return float(ohlc.index.get_loc(idx))
        return float(ohlc.index.get_loc(idx))
    if index_positions and idx in index_positions:
        return float(index_positions[idx])
    return None


def _get_end_index(row: pd.Series, columns: Tuple[str, ...]) -> Optional[int]:
    """Extract a usable end index from a row, if any of the columns are present."""
    for column in columns:
        if column in row.index and pd.notna(row[column]):
            try:
                return int(row[column])
            except (TypeError, ValueError):
                continue
    return None


def _resolve_zone_span(
    start_idx,
    end_idx,
    ohlc: pd.DataFrame,
    index_positions: Optional[Dict],
    bar_width: float,
    x_max: float
) -> Optional[Tuple[float, float]]:
    """Resolve start/end indices to a drawable span within the current window."""
    if bar_width <= 0:
        return None

    start_x = _resolve_index_position(start_idx, ohlc, index_positions)
    if start_x is None:
        return None

    end_x = None
    if end_idx is not None:
        end_x = _resolve_index_position(end_idx, ohlc, index_positions)

    if end_x is None or end_x <= start_x:
        end_x = start_x + bar_width

    width = end_x - start_x
    if width <= 0:
        width = bar_width

    max_width = x_max - start_x
    if max_width <= 0:
        return None

    width = min(width, max_width)

    return start_x, width


def _draw_order_blocks(
    ax,
    order_blocks: Optional[pd.DataFrame],
    ohlc: pd.DataFrame,
    index_positions: Optional[dict] = None,
    bar_width: float = 1.0,
    x_max: float = 0.0
):
    """Draw Order Blocks as filled rectangles on the chart."""
    if order_blocks is None or order_blocks.empty:
        return
    
    if 'Top' not in order_blocks.columns or 'Bottom' not in order_blocks.columns:
        return
    
    if 'OB' not in order_blocks.columns:
        return
    
    for idx, row in order_blocks.iterrows():
        if pd.isna(row['Top']) or pd.isna(row['Bottom']) or pd.isna(row['OB']):
            continue

        top = float(row['Top'])
        bottom = float(row['Bottom'])
        if top <= bottom:
            continue
        direction = int(row['OB'])

        # Skip if direction is 0 (no valid order block)
        if direction == 0:
            continue

        color = 'blue' if direction == 1 else 'red'
        
        end_idx = _get_end_index(row, ("MitigatedIndex", "BrokenIndex", "End"))
        span = _resolve_zone_span(idx, end_idx, ohlc, index_positions, bar_width, x_max)
        if span is None:
            continue

        x_pos, width = span

        rect = patches.Rectangle(
            (x_pos, bottom),
            width,
            top - bottom,
            linewidth=1,
            edgecolor=color,
            facecolor=color,
            alpha=0.2
        )
        ax.add_patch(rect)


def _draw_fvgs(
    ax,
    fvg: Optional[pd.DataFrame],
    ohlc: pd.DataFrame,
    index_positions: Optional[dict] = None,
    bar_width: float = 1.0,
    x_max: float = 0.0
):
    """Draw Fair Value Gaps as semi-transparent zones on the chart."""
    if fvg is None or fvg.empty:
        return
    
    if 'Top' not in fvg.columns or 'Bottom' not in fvg.columns:
        return
    
    if 'FVG' not in fvg.columns:
        return
    
    for idx, row in fvg.iterrows():
        if pd.isna(row['Top']) or pd.isna(row['Bottom']) or pd.isna(row['FVG']):
            continue

        top = float(row['Top'])
        bottom = float(row['Bottom'])
        if top <= bottom:
            continue
        direction = int(row['FVG'])

        # Skip if direction is 0 (no valid FVG)
        if direction == 0:
            continue

        color = 'green' if direction == 1 else 'orange'
        
        end_idx = _get_end_index(row, ("MitigatedIndex", "BrokenIndex", "End"))
        span = _resolve_zone_span(idx, end_idx, ohlc, index_positions, bar_width, x_max)
        if span is None:
            continue

        x_pos, width = span

        rect = patches.Rectangle(
            (x_pos, bottom),
            width,
            top - bottom,
            linewidth=1,
            edgecolor=color,
            facecolor=color,
            alpha=0.15
        )
        ax.add_patch(rect)


def _draw_liquidity(
    ax,
    liquidity: Optional[pd.DataFrame],
    ohlc: pd.DataFrame,
    index_positions: Optional[dict] = None
):
    """Draw liquidity levels as horizontal lines on the chart."""
    if liquidity is None or liquidity.empty:
        return
    
    if 'Level' not in liquidity.columns:
        return
    
    for idx, row in liquidity.iterrows():
        if pd.isna(row['Level']):
            continue
        
        # Only draw liquidity levels that originated within the visible window
        if idx not in ohlc.index and (not index_positions or idx not in index_positions):
            continue
        
        level = float(row['Level'])
        
        swept = False
        if 'Swept' in liquidity.columns and not pd.isna(row['Swept']):
            swept = bool(row['Swept'])
        
        color = 'gray' if swept else 'purple'
        linestyle = '--' if swept else '-'
        
        ax.axhline(y=level, color=color, linestyle=linestyle, linewidth=1, alpha=0.6)


def _draw_trade_levels(ax, signal: Signal, ohlc: pd.DataFrame, x_min: float, x_max: float):
    """Draw Entry, SL, TP1, TP2 levels as labeled horizontal lines."""
    x_pos = x_min + (x_max - x_min) * 0.02

    entry_price = (signal.entry_zone[0] + signal.entry_zone[1]) / 2
    
    ax.axhline(y=entry_price, color='blue', linestyle='-', linewidth=2, label='Entry', alpha=0.8)
    ax.text(x_pos, entry_price, 'Entry', color='blue', fontsize=10, 
            bbox=dict(facecolor='white', alpha=0.7, edgecolor='blue'))
    
    ax.axhline(y=signal.stop_loss, color='red', linestyle='-', linewidth=2, label='SL', alpha=0.8)
    ax.text(x_pos, signal.stop_loss, 'SL', color='red', fontsize=10,
            bbox=dict(facecolor='white', alpha=0.7, edgecolor='red'))
    
    ax.axhline(y=signal.tp1, color='green', linestyle='-', linewidth=2, label='TP1', alpha=0.8)
    ax.text(x_pos, signal.tp1, 'TP1', color='green', fontsize=10,
            bbox=dict(facecolor='white', alpha=0.7, edgecolor='green'))
    
    ax.axhline(y=signal.tp2, color='darkgreen', linestyle='-', linewidth=2, label='TP2', alpha=0.8)
    ax.text(x_pos, signal.tp2, 'TP2', color='darkgreen', fontsize=10,
            bbox=dict(facecolor='white', alpha=0.7, edgecolor='darkgreen'))


def _draw_bos_choch_labels(
    ax,
    bos_choch: Optional[pd.DataFrame],
    ohlc: pd.DataFrame,
    index_positions: Optional[dict] = None
):
    """Draw BOS/CHoCH labels at structure break points on the chart."""
    if bos_choch is None or bos_choch.empty:
        return

    if 'Level' not in bos_choch.columns:
        return

    for idx, row in bos_choch.iterrows():
        if pd.isna(row['Level']):
            continue

        level = float(row['Level'])
        label = None
        color = None

        # Check for BOS (Break of Structure)
        if 'BOS' in bos_choch.columns and not pd.isna(row['BOS']):
            direction = int(row['BOS'])
            if direction == 1:
                label = 'BOS+'
                color = 'green'
            elif direction == -1:
                label = 'BOS-'
                color = 'red'

        # Check for CHoCH (Change of Character) - this may override BOS if both present
        # Note: row is a pandas Series, use bracket notation not .get()
        if 'CHOCH' in bos_choch.columns and not pd.isna(row['CHOCH']):
            direction = int(row['CHOCH'])
            if direction == 1:
                label = 'CHoCH+'
                color = 'blue'
            elif direction == -1:
                label = 'CHoCH-'
                color = 'orange'

        if label is None:
            continue

        x_pos = _resolve_index_position(idx, ohlc, index_positions)
        if x_pos is None:
            continue

        ax.text(x_pos, level, label, color=color, fontsize=9, fontweight='bold',
                bbox=dict(facecolor='white', alpha=0.8, edgecolor=color))
