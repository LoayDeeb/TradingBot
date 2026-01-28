from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
from typing import Callable, List, Optional, Union
import logging
from config import TradingMode, PERFORMANCE_REPORT, ReportFrequency
from signal_cache import cleanup_old_signals, enforce_table_size_limit
from outcome_tracker import match_pending_signals
from performance_report import generate_weekly_report, generate_daily_report

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class SignalScheduler:
    """
    Automated signal scanning scheduler using APScheduler.
    Triggers signal generation at intervals based on trading mode.
    Supports running multiple trading modes simultaneously.
    """
    
    def __init__(self):
        self.scheduler = BackgroundScheduler()
        self.symbols: List[str] = [
            'EURUSD', 'GBPUSD', 'USDJPY',  # Forex
            'XAUUSD', 'XAGUSD',             # Metals
            'US30_SPOT', 'US100_Spot', 'US500_SPOT', 'GER30_SPOT'  # Indices (exact broker names)
        ]
        self.active_modes: List[TradingMode] = []
        self._report_callback: Optional[Callable[[str], None]] = None
    
    def start(
        self,
        scan_callback: Callable[[str, TradingMode], None],
        trading_mode: Union[TradingMode, List[TradingMode]],
        run_immediately: bool = True
    ) -> None:
        """
        Start the scheduler with the appropriate interval for the trading mode(s).
        
        Args:
            scan_callback: Function to call for each symbol (e.g., signal_engine.generate_signal)
            trading_mode: Single trading mode or list of modes to run in parallel
            run_immediately: If True, run the first scan immediately on startup
        """
        # Support both single mode and list of modes
        modes = [trading_mode] if isinstance(trading_mode, TradingMode) else trading_mode
        self.active_modes = modes
        
        for mode in modes:
            interval_minutes = self._get_scan_interval(mode)
            
            trigger = IntervalTrigger(minutes=interval_minutes)
            
            # Unique job ID per mode to allow parallel execution
            job_id = f'signal_scanner_{mode.value}'
            
            self.scheduler.add_job(
                func=self._scan_all_symbols,
                trigger=trigger,
                args=[scan_callback, mode],
                id=job_id,
                replace_existing=True,
                max_instances=1,  # Prevent overlapping scans if previous scan is still running
                coalesce=True     # If multiple runs are missed, only run once
            )
            
            logger.info(f"Added {mode.value.upper()} mode - scanning every {interval_minutes} minutes")
        
        # Add outcome tracking job (runs every 15 minutes)
        self.scheduler.add_job(
            func=self._match_outcomes,
            trigger=IntervalTrigger(minutes=15),
            id='outcome_matcher',
            replace_existing=True,
            max_instances=1,
            coalesce=True
        )
        logger.info("Added outcome matcher - running every 15 minutes")
        
        # Add performance report job (weekly or daily)
        if PERFORMANCE_REPORT.enabled and PERFORMANCE_REPORT.frequency != ReportFrequency.DISABLED:
            self._add_report_job()
            logger.info(f"Added {PERFORMANCE_REPORT.frequency.value} performance report")
        
        self.scheduler.start()
        mode_names = ', '.join([m.value.upper() for m in modes])
        logger.info(f"Scheduler started with modes: {mode_names}")
        
        if run_immediately:
            logger.info("Running initial scans for all modes...")
            for mode in modes:
                self._scan_all_symbols(scan_callback, mode)
    
    def stop(self) -> None:
        """Stop the scheduler gracefully."""
        if self.scheduler.running:
            # Use wait=False to allow immediate shutdown without waiting for jobs
            # This prevents blocking if a job is running
            try:
                self.scheduler.shutdown(wait=False)
                logger.info("Scheduler stopped")
            except Exception as e:
                logger.warning(f"Error during scheduler shutdown: {e}")
        
        # Final cleanup of old cached signals before exit
        try:
            deleted = cleanup_old_signals()
            if deleted > 0:
                logger.info(f"Cleaned up {deleted} old cached signals on shutdown")
        except Exception as e:
            logger.warning(f"Failed to cleanup cached signals on shutdown: {e}")
    
    def _get_scan_interval(self, trading_mode: TradingMode) -> int:
        """
        Get scan interval in minutes based on trading mode.
        
        - Scalping: 5 minutes
        - Intraday: 15 minutes  
        - Swing: 60 minutes
        """
        interval_map = {
            TradingMode.SCALPING: 5,
            TradingMode.INTRADAY: 15,
            TradingMode.SWING: 60
        }
        return interval_map[trading_mode]
    
    def _scan_all_symbols(
        self,
        scan_callback: Callable[[str, TradingMode], None],
        trading_mode: TradingMode
    ) -> None:
        """
        Scan all symbols and trigger the callback for each.

        Args:
            scan_callback: Function to call for each symbol
            trading_mode: Trading mode to pass to callback
        """
        # Clean up old cached signals to prevent unbounded table growth
        try:
            deleted = cleanup_old_signals()
            # Also enforce hard table size limit as safety measure
            excess_deleted = enforce_table_size_limit()
            if deleted > 0 or excess_deleted > 0:
                logger.debug(f"Signal cache cleanup: {deleted} old, {excess_deleted} excess entries removed")
        except Exception as e:
            logger.warning(f"Failed to cleanup old signals: {e}", exc_info=True)

        logger.info(f"[{trading_mode.value.upper()}] Scanning {len(self.symbols)} symbols...")
        for symbol in self.symbols:
            try:
                scan_callback(symbol, trading_mode)
            except Exception as e:
                logger.error(f"[{trading_mode.value.upper()}] Error scanning {symbol}: {e}")
                continue
    
    def _match_outcomes(self) -> None:
        """Match pending signals to MT5 trade outcomes."""
        try:
            stats = match_pending_signals()
            if stats['matched'] > 0 or stats['expired'] > 0:
                logger.info(
                    f"Outcome matching: {stats['matched']} matched, "
                    f"{stats['expired']} expired, {stats['pending']} pending"
                )
        except Exception as e:
            logger.error(f"Error in outcome matching: {e}")
    
    def set_report_callback(self, callback: Callable[[str], None]) -> None:
        """
        Set callback function for sending performance reports.
        
        Args:
            callback: Function that takes report message string
        """
        self._report_callback = callback
    
    def _add_report_job(self) -> None:
        """Add the performance report job based on configuration."""
        if PERFORMANCE_REPORT.frequency == ReportFrequency.WEEKLY:
            trigger = CronTrigger(
                day_of_week=PERFORMANCE_REPORT.day_of_week,
                hour=PERFORMANCE_REPORT.hour,
                minute=0,
            )
        elif PERFORMANCE_REPORT.frequency == ReportFrequency.DAILY:
            trigger = CronTrigger(
                hour=PERFORMANCE_REPORT.hour,
                minute=0,
            )
        else:
            return
        
        self.scheduler.add_job(
            func=self._send_performance_report,
            trigger=trigger,
            id='performance_report',
            replace_existing=True,
            max_instances=1,
            coalesce=True
        )
    
    def _send_performance_report(self) -> None:
        """Generate and send performance report."""
        try:
            if PERFORMANCE_REPORT.frequency == ReportFrequency.WEEKLY:
                report = generate_weekly_report(days=7)
            else:
                report = generate_daily_report()
            
            if self._report_callback:
                self._report_callback(report)
                logger.info("Performance report sent")
            else:
                logger.warning("No report callback set, skipping report send")
                logger.info(f"Report content:\n{report}")
        except Exception as e:
            logger.error(f"Error generating performance report: {e}")