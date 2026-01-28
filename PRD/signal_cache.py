import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Tuple, Generator, Optional

from config import get_cache_tolerance

logger = logging.getLogger(__name__)

# Allow database path to be configured via environment variable
SIGNAL_CACHE_DB_PATH = os.getenv("SIGNAL_CACHE_DB_PATH", "signal_cache.db")

_cache_initialized = False
_cache_init_lock = threading.Lock()

# Track last cleanup time to avoid excessive COUNT queries
_last_inline_cleanup = None
_CLEANUP_INTERVAL_SECONDS = 60  # Only check cache size once per minute


def _ensure_cache_dir() -> None:
    """Ensure the directory for the cache database path exists."""
    cache_dir = os.path.dirname(SIGNAL_CACHE_DB_PATH)
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)


def _ensure_initialized() -> None:
    """Ensure the database is initialized. Thread-safe, called once per process."""
    global _cache_initialized

    # Fast path: already initialized
    if _cache_initialized:
        return

    with _cache_init_lock:
        # Double-check after acquiring lock
        if _cache_initialized:
            return

        _ensure_cache_dir()
        conn = sqlite3.connect(SIGNAL_CACHE_DB_PATH, timeout=5.0)
        try:
            cursor = conn.cursor()
            # Enable WAL mode for better concurrent access performance
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS signal_cache (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    direction INTEGER NOT NULL,
                    entry_top REAL NOT NULL,
                    entry_bottom REAL NOT NULL,
                    timestamp TEXT NOT NULL
                )
            ''')
            # Add index for faster duplicate checks
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_cache_symbol_direction_timestamp
                ON signal_cache(symbol, direction, timestamp)
            ''')
            # Add index on timestamp alone for cleanup queries that filter by time
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_cache_timestamp
                ON signal_cache(timestamp)
            ''')
            conn.commit()
            _cache_initialized = True
        finally:
            conn.close()
        
        # Run startup cleanup after initialization (outside transaction)
        # This ensures stale entries from previous crashes are cleaned up
        try:
            _startup_cleanup()
        except Exception as e:
            # Non-fatal: log but don't prevent app startup
            logger.warning(f"Startup cache cleanup failed: {e}")


@contextmanager
def _get_connection() -> Generator[sqlite3.Connection, None, None]:
    """Context manager for database connections to ensure proper cleanup."""
    _ensure_initialized()
    _ensure_cache_dir()
    conn = sqlite3.connect(SIGNAL_CACHE_DB_PATH, timeout=5.0)
    try:
        yield conn
    finally:
        conn.close()


def is_duplicate(symbol: str, direction: int, entry_zone: Tuple[float, float]) -> bool:
    """Check if a similar signal was already generated recently."""
    # Use UTC for consistent timezone handling
    now = datetime.now(timezone.utc)
    cutoff_time = now - timedelta(hours=4)
    cutoff_str = cutoff_time.isoformat()

    entry_top, entry_bottom = entry_zone
    # Use instrument-specific tolerance for comparing entry zones
    # This avoids the problem where percentage-based tolerance is too wide for indices
    entry_mid = (entry_top + entry_bottom) / 2
    tolerance = get_cache_tolerance(symbol, entry_mid)

    with _get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT id FROM signal_cache
            WHERE symbol = ?
            AND direction = ?
            AND timestamp > ?
            AND ABS(entry_top - ?) < ?
            AND ABS(entry_bottom - ?) < ?
            LIMIT 1
        ''', (symbol, direction, cutoff_str, entry_top, tolerance, entry_bottom, tolerance))
        result = cursor.fetchone()

    return result is not None


def cache_signal(symbol: str, direction: int, entry_zone: Tuple[float, float]) -> None:
    """Cache a signal to prevent duplicate generation."""
    entry_top, entry_bottom = entry_zone
    timestamp = datetime.now(timezone.utc).isoformat()

    with _get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO signal_cache (symbol, direction, entry_top, entry_bottom, timestamp)
            VALUES (?, ?, ?, ?, ?)
        ''', (symbol, direction, entry_top, entry_bottom, timestamp))
        conn.commit()


def check_and_cache_signal(symbol: str, direction: int, entry_zone: Tuple[float, float]) -> bool:
    """
    Atomically check for duplicate and cache if not duplicate.

    This function solves the TOCTOU race condition by performing both
    check and insert within a single database transaction.

    Args:
        symbol: Trading symbol
        direction: Trade direction (1 for long, -1 for short)
        entry_zone: Tuple of (top, bottom) prices

    Returns:
        True if signal was cached (not a duplicate), False if duplicate exists
    """
    # Use UTC for consistent timezone handling
    now = datetime.now(timezone.utc)
    cutoff_time = now - timedelta(hours=4)
    cutoff_str = cutoff_time.isoformat()
    timestamp_str = now.isoformat()

    entry_top, entry_bottom = entry_zone
    # Use instrument-specific tolerance for comparing entry zones
    entry_mid = (entry_top + entry_bottom) / 2
    tolerance = get_cache_tolerance(symbol, entry_mid)

    # Use isolation_level=None for autocommit, then manually control transactions
    # This avoids conflicts between context manager and explicit transaction control
    _ensure_initialized()
    conn = sqlite3.connect(SIGNAL_CACHE_DB_PATH, timeout=5.0, isolation_level=None)
    try:
        cursor = conn.cursor()
        # BEGIN IMMEDIATE acquires a reserved lock immediately, preventing other
        # writers from starting a transaction until we commit/rollback
        cursor.execute('BEGIN IMMEDIATE')
        try:
            cursor.execute('''
                SELECT id FROM signal_cache
                WHERE symbol = ?
                AND direction = ?
                AND timestamp > ?
                AND ABS(entry_top - ?) < ?
                AND ABS(entry_bottom - ?) < ?
                LIMIT 1
            ''', (symbol, direction, cutoff_str, entry_top, tolerance, entry_bottom, tolerance))

            if cursor.fetchone() is not None:
                # Duplicate found, rollback and return False
                cursor.execute('ROLLBACK')
                return False

            # No duplicate, insert the new signal
            cursor.execute('''
                INSERT INTO signal_cache (symbol, direction, entry_top, entry_bottom, timestamp)
                VALUES (?, ?, ?, ?, ?)
            ''', (symbol, direction, entry_top, entry_bottom, timestamp_str))

            # Check if we need to run inline cleanup (throttled to once per minute)
            # This avoids COUNT query overhead on every insert
            global _last_inline_cleanup
            should_check_cleanup = (
                _last_inline_cleanup is None or
                (now - _last_inline_cleanup).total_seconds() > _CLEANUP_INTERVAL_SECONDS
            )

            if should_check_cleanup:
                # Check if we're approaching the size limit and trigger cleanup if needed
                # Perform cleanup inline to avoid opening a second connection (deadlock risk)
                cursor.execute('SELECT COUNT(*) FROM signal_cache')
                count = cursor.fetchone()[0]
                _last_inline_cleanup = now  # Update cleanup timestamp regardless of count

                if count > MAX_CACHE_SIZE * 0.9:  # At 90% of limit, cleanup within transaction
                    logger.debug(f"Cache approaching limit ({count}/{MAX_CACHE_SIZE}), cleaning up...")
                    cleanup_cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
                    cursor.execute('DELETE FROM signal_cache WHERE timestamp < ?', (cleanup_cutoff,))

                    # If still over limit after time-based cleanup, remove oldest entries
                    cursor.execute('SELECT COUNT(*) FROM signal_cache')
                    remaining = cursor.fetchone()[0]
                    if remaining > MAX_CACHE_SIZE:
                        excess = remaining - MAX_CACHE_SIZE + 100  # Leave headroom
                        cursor.execute('''
                            DELETE FROM signal_cache WHERE id IN (
                                SELECT id FROM signal_cache ORDER BY timestamp ASC LIMIT ?
                            )
                        ''', (excess,))

            cursor.execute('COMMIT')
            return True
        except Exception as e:
            try:
                cursor.execute('ROLLBACK')
            except Exception as rollback_err:
                logger.debug(f"Rollback failed (connection may already be closed): {rollback_err}")
            raise
    finally:
        conn.close()


def cleanup_old_signals() -> int:
    """Remove cached signals older than 24 hours to prevent unbounded growth."""
    cutoff_time = datetime.now(timezone.utc) - timedelta(hours=24)
    cutoff_str = cutoff_time.isoformat()

    with _get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute('DELETE FROM signal_cache WHERE timestamp < ?', (cutoff_str,))
        deleted_count = cursor.rowcount
        conn.commit()

    return deleted_count


# Maximum number of records in cache table as a hard safety limit
MAX_CACHE_SIZE = 10000


def enforce_table_size_limit() -> int:
    """
    Hard limit on table size to prevent unbounded growth if cleanup fails.
    Removes oldest records to bring table back under limit.
    
    Returns:
        Number of records deleted
    """
    with _get_connection() as conn:
        cursor = conn.cursor()
        
        # Count current records
        cursor.execute('SELECT COUNT(*) FROM signal_cache')
        count = cursor.fetchone()[0]
        
        if count <= MAX_CACHE_SIZE:
            return 0
        
        # Delete oldest records to bring under limit
        excess = count - MAX_CACHE_SIZE + 100  # Leave some headroom
        cursor.execute('''
            DELETE FROM signal_cache WHERE id IN (
                SELECT id FROM signal_cache ORDER BY timestamp ASC LIMIT ?
            )
        ''', (excess,))
        deleted_count = cursor.rowcount
        conn.commit()
        
    return deleted_count


def _startup_cleanup() -> None:
    """
    Run cleanup tasks on application startup.

    This ensures stale entries from previous crashes are cleaned up
    before the scheduler starts running regular cleanup.
    """
    deleted_old = cleanup_old_signals()
    deleted_excess = enforce_table_size_limit()
    
    if deleted_old > 0 or deleted_excess > 0:
        logger.info(
            f"Startup cache cleanup: removed {deleted_old} old signals, "
            f"{deleted_excess} excess entries"
        )
