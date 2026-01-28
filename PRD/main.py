import os
import signal
import logging
import asyncio
import concurrent.futures
import threading
from typing import Optional
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()
from telegram_bot import TelegramBot
from scheduler import SignalScheduler
from signal_orchestrator import generate_signals
from config import TradingMode, validate_config
from database import save_signal
from signal_cache import check_and_cache_signal
from chart_generator import generate_chart
from data_fetcher import (
    shutdown_mt5_pool,
    ensure_mt5_initialized,
    get_mt5_version,
    get_mt5_account_info
)

# Environment variable to enable multi-strategy A/B testing mode
ENABLE_STRATEGY_COMPARISON = os.getenv('ENABLE_STRATEGY_COMPARISON', 'true').lower() == 'true'
ENABLE_IDM_INTRADAY = os.getenv('ENABLE_IDM_INTRADAY', 'false').lower() == 'true'

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.DEBUG,
    force=True  # Override any previous basicConfig from imported modules
)
logger = logging.getLogger(__name__)


def _get_float_env(name: str, default: float) -> float:
    """Parse a float env var safely, falling back to a default on invalid input."""
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        return float(raw_value)
    except (TypeError, ValueError):
        logger.warning(f"Invalid {name} env value '{raw_value}', using default {default}")
        return default


# Default trading parameters - configurable via environment or user preferences
# WARNING: Using default balance for position sizing may result in incorrect lot sizes
# Always configure per-user preferences or set DEFAULT_ACCOUNT_BALANCE in environment
DEFAULT_ACCOUNT_BALANCE = _get_float_env('DEFAULT_ACCOUNT_BALANCE', 10000.0)
DEFAULT_RISK_PERCENT = _get_float_env('DEFAULT_RISK_PERCENT', 1.0)


class SMCTradingSystem:
    """
    Main application class for the SMC Trading System.
    Coordinates MT5, Telegram bot, and scheduler.
    """
    
    def __init__(self):
        self.bot: Optional[TelegramBot] = None
        self.scheduler: Optional[SignalScheduler] = None
        self._running = False
        self._shutdown_lock = threading.Lock()
        self._accepting_signals = True  # Flag to block new signal processing during shutdown
        
    def _log_future_result(self, fut: concurrent.futures.Future, symbol: str, signal_type: str):
        """Log the result of an async signal send future, handling cancellation gracefully."""
        try:
            exc = fut.exception()
        except concurrent.futures.CancelledError:
            logger.info(f"Signal send for {symbol} {signal_type} was cancelled")
            return
        if exc:
            logger.error(f"Signal send failed for {symbol} {signal_type}: {exc}", exc_info=exc)

    def initialize_mt5(self, max_retries: int = 3) -> bool:
        """Initialize MT5 connection with retry logic."""
        import time
        for attempt in range(max_retries):
            if ensure_mt5_initialized():
                version_info = get_mt5_version()
                account_info = get_mt5_account_info()
                logger.info(f"MT5 initialized successfully. Version: {version_info}")
                logger.info(f"Account info: {account_info}")
                return True
            
            logger.warning(f"MT5 initialization failed. Attempt {attempt + 1}/{max_retries}")
            if attempt < max_retries - 1:
                time.sleep(2)
        
        logger.error(f"Failed to initialize MT5 after {max_retries} attempts")
        return False
    
    def signal_callback(self, symbol: str, trading_mode: TradingMode):
        """
        Callback function called by scheduler for each symbol scan.
        Generates signal and sends to Telegram if valid.
        """
        # Skip signal processing if shutdown has been initiated
        # This prevents race conditions where MT5 is shut down mid-callback
        if not self._accepting_signals:
            logger.debug(f"Skipping {symbol} signal - shutdown in progress")
            return
        
        try:
            account_balance = DEFAULT_ACCOUNT_BALANCE
            risk_percent = DEFAULT_RISK_PERCENT
            using_defaults = True  # Track if we're using default values
            effective_mode = trading_mode
            try:
                chat_id = int(os.getenv('TELEGRAM_CHAT_ID', '0'))
            except ValueError:
                logger.warning("Invalid TELEGRAM_CHAT_ID environment variable, using 0")
                chat_id = 0

            if self.bot and chat_id != 0:
                prefs = self.bot.get_user_prefs(chat_id)
                try:
                    pref_balance = prefs.get('account_balance')
                    if pref_balance is not None:
                        account_balance = float(pref_balance)
                        using_defaults = False
                except (TypeError, ValueError):
                    logger.warning("Invalid account_balance in user prefs, using default")
                try:
                    pref_risk = prefs.get('risk_percent')
                    if pref_risk is not None:
                        risk_percent = float(pref_risk)
                except (TypeError, ValueError):
                    logger.warning("Invalid risk_percent in user prefs, using default")
                pref_mode = prefs.get('trading_mode')
                if pref_mode:
                    try:
                        effective_mode = TradingMode(pref_mode)
                    except ValueError:
                        pass

            # Warn if using default balance (position sizing may be incorrect)
            if using_defaults:
                logger.warning(
                    f"Using default account balance ({account_balance}) for {symbol} - "
                    "position sizing may be incorrect. Configure user preferences for accurate sizing."
                )

            result = generate_signals(
                symbol=symbol,
                trading_mode=effective_mode,
                account_balance=account_balance,
                risk_percent=risk_percent,
                using_default_balance=using_defaults,
                enable_strategy_comparison=ENABLE_STRATEGY_COMPARISON,
                enable_idm_intraday=ENABLE_IDM_INTRADAY,
                min_confluence=2,
                min_quality_score=0.4,
            )

            signal = result.signal
            mtf_analysis = result.mtf_analysis
            comparison_message = result.comparison_message
            idm_intent = result.idm_intent

            if signal is None and idm_intent is None:
                return

            if signal is None:
                # IDM-only intent path
                if not ENABLE_IDM_INTRADAY:
                    return
            elif mtf_analysis is None:
                return

            if signal is not None:
                if signal.signal_type == "BUY":
                    direction = 1
                elif signal.signal_type == "SELL":
                    direction = -1
                else:
                    logger.warning(f"Unknown signal_type {signal.signal_type} for {symbol}, skipping")
                    return

                # Atomically check for duplicate and cache in one transaction
                # This prevents race conditions between check and insert
                if not check_and_cache_signal(symbol, direction, signal.entry_zone):
                    logger.info(f"Duplicate signal for {symbol}, skipping")
                    signal = None
                else:
                    # Save signal synchronously - we're already in a background thread
                    try:
                        save_signal(signal)
                    except Exception as db_error:
                        logger.error(f"Failed to save signal to database: {db_error}", exc_info=True)

            chart_path = None
            if signal is not None and mtf_analysis is not None:
                # Generate chart using the MTF analysis already computed
                chart_path = generate_chart(
                    mtf_analysis.ltf.ohlc,
                    signal,
                    mtf_analysis.ltf.order_blocks,
                    mtf_analysis.ltf.fvg,
                    mtf_analysis.ltf.liquidity,
                    mtf_analysis.ltf.bos_choch
                )

            if chat_id != 0 and self.bot:
                try:
                    loop = getattr(self.bot, "loop", None)
                    if loop and loop.is_running():
                        if signal is not None and chart_path:
                            # Send the main signal
                            future = asyncio.run_coroutine_threadsafe(
                                self.bot.send_signal(chat_id, signal, chart_path),
                                loop
                            )
                            future.add_done_callback(
                                lambda f: self._log_future_result(f, symbol, signal.signal_type)
                            )
                            logger.info(f"Signal generated and queued: {symbol} {signal.signal_type}")
                        
                        # Send strategy comparison message for A/B testing analysis
                        if ENABLE_STRATEGY_COMPARISON and comparison_message:
                            comparison_future = asyncio.run_coroutine_threadsafe(
                                self.bot.send_strategy_comparison(chat_id, comparison_message),
                                loop
                            )
                            comparison_future.add_done_callback(
                                lambda f: logger.debug(f"Strategy comparison sent for {symbol}")
                            )

                        if ENABLE_IDM_INTRADAY and idm_intent is not None:
                            intent_direction = 1 if idm_intent.direction == "LONG" else -1
                            if check_and_cache_signal(symbol, intent_direction, idm_intent.entry_zone):
                                idm_future = asyncio.run_coroutine_threadsafe(
                                    self.bot.send_idm_intent(chat_id, idm_intent),
                                    loop
                                )
                                idm_future.add_done_callback(
                                    lambda f: logger.debug(f"IDM intent sent for {symbol}")
                                )
                            else:
                                logger.info(f"Duplicate IDM intent for {symbol}, skipping")
                    else:
                        logger.warning(
                            f"Telegram loop not ready or not running; skipping send_signal for {symbol}"
                        )
                except Exception as send_error:
                    logger.error(f"Failed to send signal to Telegram: {send_error}")

        except Exception as e:
            logger.error(f"Error in signal callback for {symbol}: {e}", exc_info=True)
    
    def setup_signal_handlers(self):
        """Setup signal handlers for graceful shutdown."""
        import sys

        def signal_handler(signum, frame):
            logger.info(f"Received signal {signum}, initiating shutdown...")
            self.shutdown()

        signal.signal(signal.SIGINT, signal_handler)
        # SIGTERM is not available on Windows
        if sys.platform != 'win32':
            signal.signal(signal.SIGTERM, signal_handler)
    
    def start(self):
        """Start the SMC Trading System."""
        logger.info("Starting SMC Trading System...")
        
        if not self.initialize_mt5():
            logger.error("Failed to initialize MT5. Exiting.")
            return
        
        try:
            self.bot = TelegramBot()
            logger.info("Telegram bot initialized")
        except Exception as e:
            logger.error(f"Failed to initialize Telegram bot: {e}")
            shutdown_mt5_pool()
            return
        
        # Start Telegram bot in background thread so we can wait for it to be ready
        bot_thread = threading.Thread(target=self.bot.run, daemon=True)
        bot_thread.start()
        
        # Wait for Telegram event loop to be ready before starting scheduler
        logger.info("Waiting for Telegram bot to be ready...")
        if not self.bot.wait_until_ready(timeout=30.0):
            logger.error("Telegram bot failed to start within 30 seconds. Exiting.")
            shutdown_mt5_pool()
            return
        
        self.scheduler = SignalScheduler()
        report_chat_id = 0
        try:
            report_chat_id = int(os.getenv('TELEGRAM_CHAT_ID', '0'))
        except ValueError:
            logger.warning("Invalid TELEGRAM_CHAT_ID environment variable, report sending disabled")

        if report_chat_id != 0 and self.bot:
            def report_callback(report_text: str) -> None:
                loop = getattr(self.bot, "loop", None)
                if loop and loop.is_running():
                    future = asyncio.run_coroutine_threadsafe(
                        self.bot.send_report(report_chat_id, report_text),
                        loop
                    )
                    future.add_done_callback(
                        lambda fut: logger.debug("Performance report send complete")
                    )
                else:
                    logger.warning("Telegram loop not ready; skipping performance report send")

            self.scheduler.set_report_callback(report_callback)
        else:
            logger.info("Performance report callback not configured (missing chat id)")
        # Run both INTRADAY and SCALPING modes in parallel
        # INTRADAY: H4/H1/M15 timeframes, scans every 15 minutes
        # SCALPING: H1/M15/M5 timeframes, scans every 5 minutes
        trading_modes = [TradingMode.INTRADAY, TradingMode.SCALPING]
        
        self.scheduler.start(
            scan_callback=self.signal_callback,
            trading_mode=trading_modes,
            run_immediately=True  # Run first scan immediately for testing
        )
        logger.info(f"Scheduler started with modes: {[m.value for m in trading_modes]}")
        
        self.setup_signal_handlers()
        self._running = True
        
        logger.info("SMC Trading System is running. Press Ctrl+C to stop.")
        
        try:
            # Block main thread until bot thread exits (on shutdown)
            bot_thread.join()
        except KeyboardInterrupt:
            logger.info("Keyboard interrupt received")
            self.shutdown()
    
    def shutdown(self):
        """Gracefully shutdown all components."""
        with self._shutdown_lock:
            if not self._running:
                return
            self._running = False
            # Stop accepting new signals before stopping scheduler
            # This prevents race conditions with in-flight callbacks
            self._accepting_signals = False
        
        logger.info("Shutting down SMC Trading System...")
        
        if self.scheduler:
            self.scheduler.stop()
            logger.info("Scheduler stopped")
        
        if self.bot:
            self.bot.stop()
            logger.info("Telegram bot stopped")
        
        shutdown_mt5_pool()
        logger.info("MT5 connection closed")
        
        logger.info("Shutdown complete")


def main():
    """Main entry point for the SMC Trading System."""
    issues = validate_config()
    if issues:
        for issue in issues:
            logger.warning(f"Config validation: {issue}")
    system = SMCTradingSystem()
    system.start()


if __name__ == "__main__":
    main()
