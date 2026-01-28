import sqlite3
import json
import logging
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import List, Generator, Optional, Dict, Any
from models import Signal, SignalOutcome

logger = logging.getLogger(__name__)

# SQLite retry configuration for handling "database is locked" errors
MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 0.5


# Allow database path to be configured via environment variable
DB_PATH = os.getenv("SIGNALS_DB_PATH", "signals.db")
_db_initialized = False
_db_init_lock = threading.Lock()


def _ensure_signal_column(conn: sqlite3.Connection, column_name: str) -> None:
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(signals)")
    existing = {row[1] for row in cursor.fetchall()}
    if column_name not in existing:
        alter_queries = {
            "trade_style": "ALTER TABLE signals ADD COLUMN trade_style TEXT DEFAULT 'unknown'",
            # Outcome tracking columns
            "outcome": "ALTER TABLE signals ADD COLUMN outcome TEXT DEFAULT 'pending'",
            "outcome_pnl": "ALTER TABLE signals ADD COLUMN outcome_pnl REAL",
            "outcome_rr_achieved": "ALTER TABLE signals ADD COLUMN outcome_rr_achieved REAL",
            "outcome_details": "ALTER TABLE signals ADD COLUMN outcome_details TEXT",
            "closed_at": "ALTER TABLE signals ADD COLUMN closed_at TEXT",
            # MT5 linking
            "mt5_ticket": "ALTER TABLE signals ADD COLUMN mt5_ticket INTEGER",
            "mt5_entry_price": "ALTER TABLE signals ADD COLUMN mt5_entry_price REAL",
            "mt5_exit_price": "ALTER TABLE signals ADD COLUMN mt5_exit_price REAL",
            # Feature snapshot
            "feature_snapshot": "ALTER TABLE signals ADD COLUMN feature_snapshot TEXT",
            # Entry price
            "entry_price": "ALTER TABLE signals ADD COLUMN entry_price REAL",
            # ML scoring
            "ml_score": "ALTER TABLE signals ADD COLUMN ml_score REAL",
        }
        query = alter_queries.get(column_name)
        if query:
            cursor.execute(query)


def _ensure_db_dir() -> None:
    """Ensure the directory for the database path exists."""
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)


@contextmanager
def _get_connection() -> Generator[sqlite3.Connection, None, None]:
    """Context manager for database connections to ensure proper cleanup."""
    _ensure_db_dir()
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def _init_database() -> None:
    """Initialize the database schema if not already done. Thread-safe."""
    global _db_initialized

    # Fast path: already initialized
    if _db_initialized:
        return

    with _db_init_lock:
        # Double-check after acquiring lock
        if _db_initialized:
            return

        with _get_connection() as conn:
            cursor = conn.cursor()
            # Enable WAL mode for better concurrent access performance
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    signal_type TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    entry_zone_top REAL NOT NULL,
                    entry_zone_bottom REAL NOT NULL,
                    stop_loss REAL NOT NULL,
                    tp1 REAL NOT NULL,
                    tp2 REAL NOT NULL,
                    risk_reward REAL NOT NULL,
                    position_size REAL NOT NULL,
                    confluence_score INTEGER NOT NULL,
                    confluence_factors TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    trade_style TEXT DEFAULT 'unknown'
                )
            """)
            _ensure_signal_column(conn, "trade_style")
            # Outcome tracking columns
            _ensure_signal_column(conn, "outcome")
            _ensure_signal_column(conn, "outcome_pnl")
            _ensure_signal_column(conn, "outcome_rr_achieved")
            _ensure_signal_column(conn, "outcome_details")
            _ensure_signal_column(conn, "closed_at")
            _ensure_signal_column(conn, "mt5_ticket")
            _ensure_signal_column(conn, "mt5_entry_price")
            _ensure_signal_column(conn, "mt5_exit_price")
            _ensure_signal_column(conn, "feature_snapshot")
            _ensure_signal_column(conn, "entry_price")
            _ensure_signal_column(conn, "ml_score")
            # Add index for faster queries by symbol and timestamp
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_signals_symbol_timestamp
                ON signals(symbol, timestamp)
            """)
            # Add index for outcome queries
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_signals_outcome
                ON signals(outcome)
            """)
            # Analytics aggregation tables
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS signal_analytics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    period_start TEXT NOT NULL,
                    period_end TEXT NOT NULL,
                    symbol TEXT,
                    strategy TEXT,
                    total_signals INTEGER NOT NULL,
                    wins INTEGER NOT NULL,
                    losses INTEGER NOT NULL,
                    breakeven INTEGER NOT NULL,
                    win_rate REAL NOT NULL,
                    avg_rr REAL NOT NULL,
                    expectancy REAL NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS feature_performance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    feature_name TEXT NOT NULL,
                    bucket_name TEXT NOT NULL,
                    sample_size INTEGER NOT NULL,
                    win_rate REAL NOT NULL,
                    lift REAL NOT NULL,
                    period_start TEXT NOT NULL,
                    period_end TEXT NOT NULL,
                    symbol TEXT
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS gate_performance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gate_name TEXT NOT NULL,
                    pass_count INTEGER NOT NULL,
                    fail_count INTEGER NOT NULL,
                    pass_win_rate REAL NOT NULL,
                    fail_win_rate REAL NOT NULL,
                    lift REAL NOT NULL,
                    period_start TEXT NOT NULL,
                    period_end TEXT NOT NULL,
                    symbol TEXT
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS confluence_performance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    factor_name TEXT NOT NULL,
                    presence_count INTEGER NOT NULL,
                    absence_count INTEGER NOT NULL,
                    presence_win_rate REAL NOT NULL,
                    absence_win_rate REAL NOT NULL,
                    lift REAL NOT NULL,
                    period_start TEXT NOT NULL,
                    period_end TEXT NOT NULL,
                    symbol TEXT
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_signal_analytics_period
                ON signal_analytics(period_start, period_end)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_feature_performance_feature
                ON feature_performance(feature_name, period_start, period_end)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_gate_performance_gate
                ON gate_performance(gate_name, period_start, period_end)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_confluence_performance_factor
                ON confluence_performance(factor_name, period_start, period_end)
            """)
            conn.commit()
            _db_initialized = True


def save_signal(signal: Signal) -> int:
    """
    Save a signal to the database with retry logic for handling lock contention.
    
    Retries up to MAX_RETRIES times with exponential backoff if the database
    is locked due to concurrent access.
    
    Returns:
        The database ID of the saved signal.
    """
    _init_database()

    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            with _get_connection() as conn:
                cursor = conn.cursor()
                
                # Serialize feature snapshot if present
                feature_snapshot_json = None
                if signal.feature_snapshot:
                    try:
                        feature_snapshot_json = json.dumps(signal.feature_snapshot, default=str)
                    except (TypeError, ValueError) as e:
                        logger.warning(f"Failed to serialize feature_snapshot: {e}")
                
                # Serialize outcome details if present
                outcome_details_json = None
                if signal.outcome_details:
                    try:
                        outcome_details_json = json.dumps(signal.outcome_details, default=str)
                    except (TypeError, ValueError):
                        outcome_details_json = None
                
                cursor.execute("""
                    INSERT INTO signals (
                        signal_type, symbol, entry_zone_top, entry_zone_bottom,
                        stop_loss, tp1, tp2, risk_reward, position_size,
                        confluence_score, confluence_factors, timestamp, trade_style,
                        outcome, outcome_pnl, outcome_rr_achieved, outcome_details,
                        closed_at, mt5_ticket, mt5_entry_price, mt5_exit_price,
                        feature_snapshot, entry_price, ml_score
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    signal.signal_type,
                    signal.symbol,
                    signal.entry_zone[0],
                    signal.entry_zone[1],
                    signal.stop_loss,
                    signal.tp1,
                    signal.tp2,
                    signal.risk_reward,
                    signal.position_size,
                    signal.confluence_score,
                    json.dumps(signal.confluence_factors),
                    signal.timestamp.isoformat(),
                    getattr(signal, "trade_style", "unknown"),
                    signal.outcome.value if signal.outcome else "pending",
                    signal.outcome_pnl,
                    signal.outcome_rr_achieved,
                    outcome_details_json,
                    signal.closed_at.isoformat() if signal.closed_at else None,
                    signal.mt5_ticket,
                    signal.mt5_entry_price,
                    signal.mt5_exit_price,
                    feature_snapshot_json,
                    signal.entry_price,
                    signal.ml_score,
                ))
                conn.commit()
                db_id = cursor.lastrowid
                signal.db_id = db_id
                return db_id
        except sqlite3.OperationalError as e:
            last_error = e
            if "database is locked" in str(e).lower():
                if attempt < MAX_RETRIES - 1:
                    delay = RETRY_DELAY_SECONDS * (2 ** attempt)  # Exponential backoff
                    logger.warning(f"Database locked, retrying in {delay}s (attempt {attempt + 1}/{MAX_RETRIES})")
                    time.sleep(delay)
                else:
                    logger.error(f"Database still locked after {MAX_RETRIES} attempts")
                    raise
            else:
                raise
    
    # Should not reach here, but raise if we do
    if last_error:
        raise last_error
    return -1


def get_signal_history(symbol: str, days: int = 7, limit: int = 100) -> List[Signal]:
    """
    Retrieve signal history for a symbol within the specified number of days.
    
    Args:
        symbol: Trading symbol to query
        days: Number of days to look back (max 365, min 1)
        limit: Maximum number of signals to return (max 1000, min 1)
    
    Returns:
        List of Signal objects, most recent first
    """
    _init_database()

    # Validate and clamp inputs to prevent abuse
    days = max(1, min(days, 365))
    limit = max(1, min(limit, 1000))

    cutoff_date = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    with _get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM signals
            WHERE symbol = ? AND timestamp >= ?
            ORDER BY timestamp DESC
            LIMIT ?
        """, (symbol, cutoff_date, limit))
        rows = cursor.fetchall()

    signals = []
    for row in rows:
        try:
            # Parse confluence_factors JSON, with fallback for corrupted data
            try:
                confluence_factors = json.loads(row['confluence_factors'])
                if not isinstance(confluence_factors, list):
                    confluence_factors = []
            except (json.JSONDecodeError, TypeError):
                # Log the corruption but continue with empty list
                logger.warning(
                    f"Corrupted confluence_factors JSON for signal id={row['id'] if 'id' in row.keys() else 'unknown'}"
                )
                confluence_factors = []
            
            # Parse timestamp with fallback and normalize to UTC-aware datetime
            try:
                timestamp = datetime.fromisoformat(row['timestamp'])
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                # Use current time as fallback for corrupted timestamps
                timestamp = datetime.now(timezone.utc)
            
            signal = _row_to_signal(row, confluence_factors, timestamp)
            signals.append(signal)
        except (KeyError, TypeError) as e:
            # Skip malformed rows but log the error
            logger.warning(f"Skipping malformed signal row: {e}")
            continue

    return signals


def _row_to_signal(row: sqlite3.Row, confluence_factors: List[str], timestamp: datetime) -> Signal:
    """Convert a database row to a Signal object with all fields."""
    keys = row.keys()
    
    # Parse feature_snapshot JSON
    feature_snapshot = None
    if 'feature_snapshot' in keys and row['feature_snapshot']:
        try:
            feature_snapshot = json.loads(row['feature_snapshot'])
        except (json.JSONDecodeError, TypeError):
            pass
    
    # Parse outcome_details JSON
    outcome_details = {}
    if 'outcome_details' in keys and row['outcome_details']:
        try:
            outcome_details = json.loads(row['outcome_details'])
        except (json.JSONDecodeError, TypeError):
            pass
    
    # Parse outcome enum
    outcome = None
    if 'outcome' in keys and row['outcome']:
        try:
            outcome = SignalOutcome(row['outcome'])
        except ValueError:
            pass
    
    # Parse closed_at datetime
    closed_at = None
    if 'closed_at' in keys and row['closed_at']:
        try:
            closed_at = datetime.fromisoformat(row['closed_at'])
            if closed_at.tzinfo is None:
                closed_at = closed_at.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            pass
    
    return Signal(
        signal_type=row['signal_type'],
        symbol=row['symbol'],
        entry_zone=(row['entry_zone_top'], row['entry_zone_bottom']),
        stop_loss=row['stop_loss'],
        tp1=row['tp1'],
        tp2=row['tp2'],
        risk_reward=row['risk_reward'],
        position_size=row['position_size'],
        confluence_score=row['confluence_score'],
        confluence_factors=confluence_factors,
        timestamp=timestamp,
        trade_style=row['trade_style'] if 'trade_style' in keys else "unknown",
        db_id=row['id'] if 'id' in keys else None,
        outcome=outcome,
        outcome_pnl=row['outcome_pnl'] if 'outcome_pnl' in keys else None,
        outcome_rr_achieved=row['outcome_rr_achieved'] if 'outcome_rr_achieved' in keys else None,
        outcome_details=outcome_details,
        closed_at=closed_at,
        mt5_ticket=row['mt5_ticket'] if 'mt5_ticket' in keys else None,
        mt5_entry_price=row['mt5_entry_price'] if 'mt5_entry_price' in keys else None,
        mt5_exit_price=row['mt5_exit_price'] if 'mt5_exit_price' in keys else None,
        feature_snapshot=feature_snapshot,
        entry_price=row['entry_price'] if 'entry_price' in keys else None,
        ml_score=row['ml_score'] if 'ml_score' in keys else None,
    )


def update_signal_outcome(
    signal_id: int,
    outcome: SignalOutcome,
    outcome_pnl: Optional[float] = None,
    outcome_rr_achieved: Optional[float] = None,
    outcome_details: Optional[Dict[str, Any]] = None,
    closed_at: Optional[datetime] = None,
    mt5_ticket: Optional[int] = None,
    mt5_entry_price: Optional[float] = None,
    mt5_exit_price: Optional[float] = None,
) -> bool:
    """
    Update a signal's outcome after trade closes.
    
    Args:
        signal_id: Database ID of the signal
        outcome: The trade outcome classification
        outcome_pnl: Realized P&L
        outcome_rr_achieved: Actual R:R achieved
        outcome_details: Additional details about the outcome
        closed_at: When the trade was closed
        mt5_ticket: MT5 position ticket
        mt5_entry_price: Actual entry price from MT5
        mt5_exit_price: Actual exit price from MT5
    
    Returns:
        True if update succeeded, False otherwise
    """
    _init_database()
    
    try:
        with _get_connection() as conn:
            cursor = conn.cursor()
            
            outcome_details_json = None
            if outcome_details:
                try:
                    outcome_details_json = json.dumps(outcome_details, default=str)
                except (TypeError, ValueError):
                    pass
            
            cursor.execute("""
                UPDATE signals SET
                    outcome = ?,
                    outcome_pnl = ?,
                    outcome_rr_achieved = ?,
                    outcome_details = ?,
                    closed_at = ?,
                    mt5_ticket = ?,
                    mt5_entry_price = ?,
                    mt5_exit_price = ?
                WHERE id = ?
            """, (
                outcome.value,
                outcome_pnl,
                outcome_rr_achieved,
                outcome_details_json,
                closed_at.isoformat() if closed_at else None,
                mt5_ticket,
                mt5_entry_price,
                mt5_exit_price,
                signal_id,
            ))
            conn.commit()
            return cursor.rowcount > 0
    except sqlite3.Error as e:
        logger.error(f"Failed to update signal outcome: {e}")
        return False


def get_pending_signals(days: int = 2, limit: int = 500) -> List[Signal]:
    """
    Get signals with pending outcomes that need matching.
    
    Args:
        days: Number of days to look back
        limit: Maximum number of signals to return
    
    Returns:
        List of Signal objects with pending outcomes
    """
    _init_database()
    
    days = max(1, min(days, 30))
    limit = max(1, min(limit, 1000))
    cutoff_date = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    
    with _get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM signals
            WHERE outcome = 'pending' AND timestamp >= ?
            ORDER BY timestamp DESC
            LIMIT ?
        """, (cutoff_date, limit))
        rows = cursor.fetchall()
    
    signals = []
    for row in rows:
        try:
            confluence_factors = []
            try:
                confluence_factors = json.loads(row['confluence_factors'])
                if not isinstance(confluence_factors, list):
                    confluence_factors = []
            except (json.JSONDecodeError, TypeError):
                pass
            
            try:
                timestamp = datetime.fromisoformat(row['timestamp'])
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                timestamp = datetime.now(timezone.utc)
            
            signal = _row_to_signal(row, confluence_factors, timestamp)
            signals.append(signal)
        except (KeyError, TypeError) as e:
            logger.warning(f"Skipping malformed signal row: {e}")
            continue
    
    return signals


def get_signals_with_outcomes(
    days: int = 30,
    outcome_filter: Optional[List[SignalOutcome]] = None,
    symbol: Optional[str] = None,
    limit: int = 1000,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
) -> List[Signal]:
    """
    Get signals with their outcomes for analytics.
    
    Args:
        days: Number of days to look back
        outcome_filter: List of outcomes to include (None = all)
        symbol: Filter by symbol (None = all symbols)
        limit: Maximum number of signals
        start_date: Start of date range (overrides days when provided)
        end_date: End of date range (overrides days when provided)
    
    Returns:
        List of Signal objects with outcomes
    """
    _init_database()
    
    days = max(1, min(days, 365))
    limit = max(1, min(limit, 5000))
    if start_date is None and end_date is None:
        cutoff_date = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        query = "SELECT * FROM signals WHERE timestamp >= ?"
        params: List[Any] = [cutoff_date]
    else:
        query = "SELECT * FROM signals WHERE 1=1"
        params = []
        if start_date:
            if start_date.tzinfo is None:
                start_date = start_date.replace(tzinfo=timezone.utc)
            query += " AND timestamp >= ?"
            params.append(start_date.isoformat())
        if end_date:
            if end_date.tzinfo is None:
                end_date = end_date.replace(tzinfo=timezone.utc)
            query += " AND timestamp <= ?"
            params.append(end_date.isoformat())
    
    if outcome_filter:
        placeholders = ",".join("?" * len(outcome_filter))
        query += f" AND outcome IN ({placeholders})"
        params.extend([o.value for o in outcome_filter])
    
    if symbol:
        query += " AND symbol = ?"
        params.append(symbol)
    
    query += " ORDER BY timestamp DESC LIMIT ?"
    params.append(limit)
    
    with _get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(query, params)
        rows = cursor.fetchall()
    
    signals = []
    for row in rows:
        try:
            confluence_factors = []
            try:
                confluence_factors = json.loads(row['confluence_factors'])
                if not isinstance(confluence_factors, list):
                    confluence_factors = []
            except (json.JSONDecodeError, TypeError):
                pass
            
            try:
                timestamp = datetime.fromisoformat(row['timestamp'])
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                timestamp = datetime.now(timezone.utc)
            
            signal = _row_to_signal(row, confluence_factors, timestamp)
            signals.append(signal)
        except (KeyError, TypeError) as e:
            logger.warning(f"Skipping malformed signal row: {e}")
            continue
    
    return signals


def get_all_signals(
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    symbol: Optional[str] = None,
    limit: int = 5000,
) -> List[Signal]:
    """
    Get all signals within a date range for backfill.
    
    Args:
        start_date: Start of date range
        end_date: End of date range
        symbol: Filter by symbol (None = all symbols)
        limit: Maximum number of signals
    
    Returns:
        List of Signal objects
    """
    _init_database()
    
    limit = max(1, min(limit, 10000))
    
    query = "SELECT * FROM signals WHERE 1=1"
    params: List[Any] = []
    
    if start_date:
        query += " AND timestamp >= ?"
        params.append(start_date.isoformat())
    
    if end_date:
        query += " AND timestamp <= ?"
        params.append(end_date.isoformat())
    
    if symbol:
        query += " AND symbol = ?"
        params.append(symbol)
    
    query += " ORDER BY timestamp DESC LIMIT ?"
    params.append(limit)
    
    with _get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(query, params)
        rows = cursor.fetchall()
    
    signals = []
    for row in rows:
        try:
            confluence_factors = []
            try:
                confluence_factors = json.loads(row['confluence_factors'])
                if not isinstance(confluence_factors, list):
                    confluence_factors = []
            except (json.JSONDecodeError, TypeError):
                pass
            
            try:
                timestamp = datetime.fromisoformat(row['timestamp'])
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                timestamp = datetime.now(timezone.utc)
            
            signal = _row_to_signal(row, confluence_factors, timestamp)
            signals.append(signal)
        except (KeyError, TypeError) as e:
            logger.warning(f"Skipping malformed signal row backfill: {e}")
            continue
    
    return signals
