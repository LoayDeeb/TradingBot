import os
import json
import logging
import sqlite3
import asyncio
import tempfile
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Optional
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from models import Signal, SignalOutcome
from instrument_registry import get_instrument_meta
from database import get_signal_history
from outcome_tracker import get_outcome_summary
from feature_analyzer import get_analytics_summary, export_for_ai_analysis

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Allow database path to be configured via environment variable
USER_PREFS_DB = os.getenv("USER_PREFS_DB_PATH", "user_prefs.db")


class TelegramBot:
    def __init__(self):
        import threading
        token = os.getenv('TELEGRAM_BOT_TOKEN')
        if not token:
            raise ValueError("TELEGRAM_BOT_TOKEN environment variable not set")
        self.application = Application.builder().token(token).post_init(self._post_init).build()
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self._ready_event = threading.Event()  # Signals when event loop is ready
        self._init_user_prefs_db()
        self._register_handlers()
    
    def wait_until_ready(self, timeout: float = 30.0) -> bool:
        """Block until the Telegram event loop is ready. Returns True if ready, False on timeout."""
        return self._ready_event.wait(timeout=timeout)

    def _ensure_user_prefs_dir(self) -> None:
        """Ensure the directory for the user preferences DB exists."""
        prefs_dir = os.path.dirname(USER_PREFS_DB)
        if prefs_dir:
            os.makedirs(prefs_dir, exist_ok=True)

    async def _post_init(self, application: Application) -> None:
        """Capture the running event loop for thread-safe scheduling."""
        self.loop = asyncio.get_running_loop()
        self._ready_event.set()  # Signal that the loop is ready
        logger.info("Telegram event loop ready")

    def _init_user_prefs_db(self):
        self._ensure_user_prefs_dir()
        with sqlite3.connect(USER_PREFS_DB, timeout=5.0) as conn:
            cursor = conn.cursor()
            # Enable WAL mode for better concurrent access performance
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS user_preferences (
                    chat_id INTEGER PRIMARY KEY,
                    trading_mode TEXT DEFAULT 'intraday',
                    risk_percent REAL DEFAULT 1.0,
                    account_balance REAL DEFAULT 10000.0
                )
            """)
            conn.commit()

    def _get_user_prefs(self, chat_id: int) -> dict:
        self._ensure_user_prefs_dir()
        with sqlite3.connect(USER_PREFS_DB, timeout=5.0) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM user_preferences WHERE chat_id = ?", (chat_id,))
            row = cursor.fetchone()

        if row:
            return {
                "trading_mode": row["trading_mode"],
                "risk_percent": row["risk_percent"],
                "account_balance": row["account_balance"]
            }
        return {
            "trading_mode": "intraday",
            "risk_percent": 1.0,
            "account_balance": 10000.0
        }

    def get_user_prefs(self, chat_id: int) -> dict:
        return self._get_user_prefs(chat_id)

    def _set_user_pref(self, chat_id: int, key: str, value) -> None:
        """
        Update a user preference in the database.
        
        Uses explicit query mapping to avoid any dynamic SQL construction,
        providing defense-in-depth against SQL injection.
        """
        # Pre-built queries for each valid key - no dynamic SQL construction
        QUERIES = {
            "trading_mode": """
                INSERT INTO user_preferences (chat_id, trading_mode)
                VALUES (?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET trading_mode = ?
            """,
            "risk_percent": """
                INSERT INTO user_preferences (chat_id, risk_percent)
                VALUES (?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET risk_percent = ?
            """,
            "account_balance": """
                INSERT INTO user_preferences (chat_id, account_balance)
                VALUES (?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET account_balance = ?
            """,
        }

        query = QUERIES.get(key)
        if query is None:
            raise ValueError(f"Invalid preference key: {key}")

        self._ensure_user_prefs_dir()
        with sqlite3.connect(USER_PREFS_DB, timeout=5.0) as conn:
            cursor = conn.cursor()
            cursor.execute(query, (chat_id, value, value))
            conn.commit()

    def _register_handlers(self):
        self.application.add_handler(CommandHandler("start", self.start_command))
        self.application.add_handler(CommandHandler("status", self.status_command))
        self.application.add_handler(CommandHandler("setmode", self.setmode_command))
        self.application.add_handler(CommandHandler("setrisk", self.setrisk_command))
        self.application.add_handler(CommandHandler("balance", self.balance_command))
        self.application.add_handler(CommandHandler("history", self.history_command))
        # Analytics commands
        self.application.add_handler(CommandHandler("stats", self.stats_command))
        self.application.add_handler(CommandHandler("performance", self.performance_command))
        self.application.add_handler(CommandHandler("recommendations", self.recommendations_command))
        self.application.add_handler(CommandHandler("export", self.export_command))

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat = update.effective_chat
        logger.info(
            "Telegram /start received from chat_id=%s chat_type=%s chat_title=%s",
            chat.id,
            chat.type,
            getattr(chat, "title", None),
        )
        welcome_message = (
            "Welcome to SMC Trading Signals Bot!\n\n"
            "I will send you trading signals based on Smart Money Concepts.\n\n"
            "Available commands:\n"
            "/start - Show this welcome message\n"
            "/status - Check bot status\n"
            "/setmode <mode> - Set trading mode (swing/intraday/scalping)\n"
            "/setrisk <percent> - Set risk percent (0.5-2.0)\n"
            "/balance <amount> - Set account balance\n"
            "/history - Show last 5 signals\n\n"
            "Analytics commands:\n"
            "/stats [days] - Show performance stats (default 7 days)\n"
            "/performance <SYMBOL> - Show symbol performance\n"
            "/recommendations - Show improvement recommendations\n\n"
            "/export [days] [symbol] [ai|ai-jsonl] [outcomes] - Export AI dataset\n\n"
            "Get ready for premium trading signals!"
        )
        await update.message.reply_text(welcome_message)

    async def status_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        status_message = (
            "Bot is running\n"
            "Connected to Telegram API\n"
            "Signal engine ready\n\n"
            "All systems operational!"
        )
        await update.message.reply_text(status_message)

    async def setmode_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id

        if not context.args or len(context.args) == 0:
            await update.message.reply_text(
                "Please specify a trading mode.\n\n"
                "Usage: /setmode <mode>\n"
                "Available modes: swing, intraday, scalping"
            )
            return

        mode = context.args[0].lower()
        valid_modes = ["swing", "intraday", "scalping"]

        if mode not in valid_modes:
            await update.message.reply_text(
                f"Invalid mode: {mode}\n\n"
                f"Available modes: {', '.join(valid_modes)}"
            )
            return

        await asyncio.to_thread(self._set_user_pref, chat_id, "trading_mode", mode)
        await update.message.reply_text(f"Trading mode set to: {mode}")

    async def setrisk_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id

        if not context.args or len(context.args) == 0:
            await update.message.reply_text(
                "Please specify a risk percentage.\n\n"
                "Usage: /setrisk <percent>\n"
                "Range: 0.5 - 2.0"
            )
            return

        try:
            risk_percent = float(context.args[0])
        except ValueError:
            await update.message.reply_text("Invalid number format. Please provide a decimal number.")
            return

        if risk_percent < 0.5 or risk_percent > 2.0:
            await update.message.reply_text(
                "Risk percent must be between 0.5 and 2.0\n\n"
                "Example: /setrisk 1.0 (for 1% risk)"
            )
            return

        await asyncio.to_thread(self._set_user_pref, chat_id, "risk_percent", risk_percent)
        await update.message.reply_text(f"Risk percent set to: {risk_percent}%")

    async def balance_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = update.effective_chat.id

        if not context.args or len(context.args) == 0:
            prefs = await asyncio.to_thread(self._get_user_prefs, chat_id)
            await update.message.reply_text(
                f"Current account balance: ${prefs['account_balance']:.2f}\n\n"
                "To update: /balance <amount>"
            )
            return

        try:
            balance = float(context.args[0])
        except ValueError:
            await update.message.reply_text("Invalid number format. Please provide a decimal number.")
            return

        if balance <= 0:
            await update.message.reply_text("Balance must be greater than 0")
            return

        await asyncio.to_thread(self._set_user_pref, chat_id, "account_balance", balance)
        await update.message.reply_text(f"Account balance set to: ${balance:.2f}")

    async def history_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            symbols = ["XAUUSD", "XAGUSD", "US30_SPOT", "US100_Spot", "US500_SPOT"]

            # Fetch signal history for all symbols concurrently off the event loop
            signals_per_symbol = await asyncio.gather(*[
                asyncio.to_thread(get_signal_history, symbol, 30)
                for symbol in symbols
            ], return_exceptions=True)
            all_signals = []
            for symbol, result in zip(symbols, signals_per_symbol):
                if isinstance(result, Exception):
                    logger.warning(f"History fetch failed for {symbol}: {result}")
                    continue
                all_signals.extend(result)

            all_signals.sort(key=lambda s: s.timestamp, reverse=True)
            recent_signals = all_signals[:5]

            if not recent_signals:
                await update.message.reply_text("No signal history found.")
                return

            message = "Last 5 Signals:\n\n"
            for i, signal in enumerate(recent_signals, 1):
                decimals = self._get_price_decimals(signal.symbol)
                trade_style = getattr(signal, "trade_style", "unknown")
                message += (
                    f"{i}. {signal.signal_type} {signal.symbol}\n"
                    f"   Style: {trade_style}\n"
                    f"   Entry: {signal.entry_zone[1]:.{decimals}f} - {signal.entry_zone[0]:.{decimals}f}\n"
                    f"   R:R: 1:{signal.risk_reward:.2f}\n"
                    f"   Confluence: {signal.confluence_score}/5\n"
                    f"   Time: {signal.timestamp.strftime('%Y-%m-%d %H:%M')}\n\n"
                )

            await update.message.reply_text(message)
        except Exception as e:
            logger.error(f"Error fetching signal history: {e}")
            await update.message.reply_text("Error fetching signal history")

    def run(self):
        logger.info("Starting Telegram bot...")
        # Create event loop for background thread (run_polling needs one)
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            self.application.run_polling(allowed_updates=Update.ALL_TYPES)
        finally:
            loop.close()

    def stop(self):
        """Stop the Telegram bot gracefully."""
        logger.info("Stopping Telegram bot...")
        try:
            # Guard against None loop or non-running states to prevent AttributeError
            if self.application.running and self.loop is not None and self.loop.is_running():
                future = asyncio.run_coroutine_threadsafe(self.application.stop(), self.loop)
                try:
                    future.result(timeout=5)
                except FuturesTimeoutError:
                    logger.warning("Telegram bot stop timed out")
                # Ensure shutdown completes to close resources like the job queue
                shutdown_future = asyncio.run_coroutine_threadsafe(
                    self.application.shutdown(),
                    self.loop
                )
                try:
                    shutdown_future.result(timeout=5)
                except FuturesTimeoutError:
                    logger.warning("Telegram bot shutdown timed out")
        except Exception as e:
            logger.warning(f"Error during bot stop: {e}")

    def _get_price_decimals(self, symbol: str) -> int:
        """Get appropriate decimal places for a symbol's price display."""
        meta = get_instrument_meta(symbol)
        if meta is not None:
            return meta.price_decimals
        # Indices typically show fewer decimals
        if symbol in ('US30', 'US100', 'US500', 'US30_SPOT', 'US100_Spot', 'US500_SPOT'):
            return 1
        # Metals and forex pairs typically need more precision
        return 2 if symbol in ('XAUUSD', 'XAGUSD') else 5

    async def send_strategy_comparison(self, chat_id: int, comparison_message: str):
        """Send a strategy comparison message for A/B testing analysis."""
        try:
            await self.application.bot.send_message(
                chat_id=chat_id,
                text=comparison_message
            )
            logger.info(f"Strategy comparison sent to chat {chat_id}")
        except Exception as e:
            logger.error(f"Failed to send strategy comparison: {e}")

    async def send_report(self, chat_id: int, report_text: str):
        """Send a performance report message."""
        try:
            await self.application.bot.send_message(
                chat_id=chat_id,
                text=report_text
            )
            logger.info(f"Performance report sent to chat {chat_id}")
        except Exception as e:
            logger.error(f"Failed to send performance report: {e}")

    async def send_signal(self, chat_id: int, signal: Signal, chart_path: str):
        entry_top, entry_bottom = signal.entry_zone
        decimals = self._get_price_decimals(signal.symbol)

        # Check if partial TP is enabled and position is split
        tp1_pos = getattr(signal, 'tp1_position_size', None)
        tp2_pos = getattr(signal, 'tp2_position_size', None)
        tp3_pos = getattr(signal, 'tp3_position_size', None)
        tp3_val = getattr(signal, 'tp3', 0.0)

        has_3tier_tp = (
            tp1_pos is not None and tp2_pos is not None and tp3_pos is not None and
            tp2_pos > 0 and tp3_pos > 0
        )
        has_2tier_tp = (
            tp1_pos is not None and tp2_pos is not None and
            tp2_pos > 0 and (tp3_pos is None or tp3_pos == 0)
        )

        if has_3tier_tp:
            tp1_source = getattr(signal, 'tp1_source', '') or ''
            tp2_source = getattr(signal, 'tp2_source', '') or ''
            tp3_source = getattr(signal, 'tp3_source', '') or ''
            tp1_src_display = f" ({tp1_source})" if tp1_source else ""
            tp2_src_display = f" ({tp2_source})" if tp2_source else ""
            tp3_src_display = f" ({tp3_source})" if tp3_source else ""
            trail_sl = getattr(signal, 'trail_sl_after_tp2', False)
            trade_style = getattr(signal, "trade_style", "unknown")
            message = (
                f"{signal.signal_type} SIGNAL\n\n"
                f"Symbol: {signal.symbol}\n"
                f"Style: {trade_style}\n"
                f"Entry Zone: {entry_bottom:.{decimals}f} - {entry_top:.{decimals}f}\n"
                f"Stop Loss: {signal.stop_loss:.{decimals}f}\n\n"
                f"TP1: {signal.tp1:.{decimals}f}{tp1_src_display}\n"
                f"    Close {signal.tp1_position_size:.2f} lots ({signal.tp1_fraction*100:.0f}%)\n"
                f"TP2: {signal.tp2:.{decimals}f}{tp2_src_display}\n"
                f"    Close {signal.tp2_position_size:.2f} lots ({signal.tp2_fraction*100:.0f}%)\n"
                f"TP3: {tp3_val:.{decimals}f}{tp3_src_display}\n"
                f"    Close {tp3_pos:.2f} lots ({signal.tp3_fraction*100:.0f}%)\n\n"
                f"Risk:Reward: 1:{signal.risk_reward:.2f} (to TP1)\n"
                f"Total Position: {signal.position_size:.2f} lots\n"
                f"Move SL to BE on TP1: Yes\n"
                f"Trail SL after TP2: {'Yes' if trail_sl else 'No'}\n"
                f"Confluence Score: {signal.confluence_score}/5\n\n"
                "Confluence Factors:\n"
            )
        elif has_2tier_tp:
            tp1_source = getattr(signal, 'tp1_source', '') or ''
            tp2_source = getattr(signal, 'tp2_source', '') or ''
            tp1_src_display = f" ({tp1_source})" if tp1_source else ""
            tp2_src_display = f" ({tp2_source})" if tp2_source else ""
            trade_style = getattr(signal, "trade_style", "unknown")
            message = (
                f"{signal.signal_type} SIGNAL\n\n"
                f"Symbol: {signal.symbol}\n"
                f"Style: {trade_style}\n"
                f"Entry Zone: {entry_bottom:.{decimals}f} - {entry_top:.{decimals}f}\n"
                f"Stop Loss: {signal.stop_loss:.{decimals}f}\n\n"
                f"TP1: {signal.tp1:.{decimals}f}{tp1_src_display}\n"
                f"    Close {signal.tp1_position_size:.2f} lots ({signal.tp1_fraction*100:.0f}%)\n"
                f"TP2: {signal.tp2:.{decimals}f}{tp2_src_display}\n"
                f"    Close {signal.tp2_position_size:.2f} lots ({signal.tp2_fraction*100:.0f}%)\n\n"
                f"Risk:Reward: 1:{signal.risk_reward:.2f} (to TP1)\n"
                f"Total Position: {signal.position_size:.2f} lots\n"
                f"Move SL to BE on TP1: Yes\n"
                f"Confluence Score: {signal.confluence_score}/5\n\n"
                "Confluence Factors:\n"
            )
        else:
            trade_style = getattr(signal, "trade_style", "unknown")
            message = (
                f"{signal.signal_type} SIGNAL\n\n"
                f"Symbol: {signal.symbol}\n"
                f"Style: {trade_style}\n"
                f"Entry Zone: {entry_bottom:.{decimals}f} - {entry_top:.{decimals}f}\n"
                f"Stop Loss: {signal.stop_loss:.{decimals}f}\n"
                f"Take Profit 1: {signal.tp1:.{decimals}f}\n"
                f"Take Profit 2: {signal.tp2:.{decimals}f}\n"
            )
            if tp3_val and tp3_val > 0:
                message += f"Take Profit 3: {tp3_val:.{decimals}f}\n"
            message += (
                f"Risk:Reward: 1:{signal.risk_reward:.2f}\n"
                f"Position Size: {signal.position_size:.2f} lots\n"
                f"Confluence Score: {signal.confluence_score}/5\n\n"
                "Confluence Factors:\n"
            )

        for factor in signal.confluence_factors:
            message += f"- {factor}\n"

        message += f"\nSignal Time: {signal.timestamp.strftime('%Y-%m-%d %H:%M:%S')}"

        # Add warning if position size was calculated with default balance
        if getattr(signal, 'using_default_balance', False):
            balance_used = getattr(signal, 'account_balance_used', 10000.0)
            message += (
                f"\n\n[!] Position size calculated using default balance (${balance_used:.0f}). "
                "Use /balance to set your actual account balance for accurate lot sizing."
            )

        try:
            with open(chart_path, 'rb') as photo:
                await self.application.bot.send_photo(
                    chat_id=chat_id,
                    photo=photo,
                    caption=message
                )
            logger.info(f"Signal sent to chat {chat_id}: {signal.symbol} {signal.signal_type}")
        except Exception as e:
            logger.error(f"Failed to send signal: {e}")
            raise

    async def send_idm_intent(self, chat_id: int, intent) -> None:
        """Send an IDM intraday intent message (text-only)."""
        try:
            symbol = intent.metadata.get("symbol", "UNKNOWN")
            decimals = self._get_price_decimals(symbol)
            entry_top, entry_bottom = intent.entry_zone

            tp_lines = []
            for idx, target in enumerate(intent.targets, start=1):
                tp_lines.append(
                    f"TP{idx}: {target.price:.{decimals}f} ({target.source})"
                )
            tp_block = "\n".join(tp_lines) if tp_lines else "TP: N/A"

            message = (
                "IDM INTRADAY INTENT\n\n"
                f"Symbol: {symbol}\n"
                f"Direction: {intent.direction}\n"
                f"Entry Zone: {entry_bottom:.{decimals}f} - {entry_top:.{decimals}f}\n"
                f"Entry Price: {intent.entry_price:.{decimals}f}\n"
                f"Stop Loss: {intent.stop_loss:.{decimals}f}\n"
                f"{tp_block}\n"
                f"Confidence: {intent.confidence:.2f}\n"
            )
            await self.application.bot.send_message(
                chat_id=chat_id,
                text=message
            )
            logger.info(f"IDM intent sent to chat {chat_id}")
        except Exception as e:
            logger.error(f"Failed to send IDM intent: {e}")

    async def stats_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Show performance statistics."""
        # Parse days argument (default 7)
        days = 7
        if context.args and len(context.args) > 0:
            try:
                days = int(context.args[0])
                days = max(1, min(days, 365))
            except ValueError:
                pass
        
        try:
            summary = get_outcome_summary(days=days)
            
            message = (
                f"Performance Stats ({days} days)\n"
                f"{'='*30}\n\n"
                f"Total Signals: {summary['total']}\n"
                f"Wins: {summary['win']}\n"
                f"Losses: {summary['loss']}\n"
                f"Breakeven: {summary['breakeven']}\n"
                f"Pending: {summary['pending']}\n\n"
                f"Win Rate: {summary['win_rate']:.1f}%\n"
                f"Avg R:R: {summary['avg_rr']:.2f}\n"
                f"Expectancy: {summary['expectancy']:.3f}R\n"
                f"Total P&L: ${summary['total_pnl']:.2f}\n"
            )
            
            await update.message.reply_text(message)
        except Exception as e:
            logger.error(f"Error in stats command: {e}")
            await update.message.reply_text("Failed to retrieve statistics.")

    async def performance_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Show per-symbol performance."""
        # Parse symbol argument
        if not context.args or len(context.args) == 0:
            await update.message.reply_text(
                "Usage: /performance <SYMBOL>\n"
                "Example: /performance EURUSD"
            )
            return
        
        symbol = context.args[0].upper()
        
        try:
            summary = get_outcome_summary(days=30)
            analytics = get_analytics_summary(days=30, symbol=symbol)
            outcomes = analytics.get('outcomes', {})
            
            if outcomes.get('total', 0) == 0:
                await update.message.reply_text(f"No signals found for {symbol} in the last 30 days.")
                return
            
            message = (
                f"Performance: {symbol} (30 days)\n"
                f"{'='*30}\n\n"
                f"Total Signals: {outcomes.get('total', 0)}\n"
                f"Wins: {outcomes.get('win', 0)}\n"
                f"Losses: {outcomes.get('loss', 0)}\n\n"
                f"Win Rate: {outcomes.get('win_rate', 0):.1f}%\n"
                f"Avg R:R: {outcomes.get('avg_rr', 0):.2f}\n"
                f"Expectancy: {outcomes.get('expectancy', 0):.3f}R\n"
            )
            
            # Add best confluence factors if available
            best_factors = analytics.get('best_confluence_factors', [])
            if best_factors:
                message += "\nBest Factors:\n"
                for f in best_factors[:3]:
                    message += f"- {f['factor']}: {f['win_rate_when_present']:.0f}% WR\n"
            
            await update.message.reply_text(message)
        except Exception as e:
            logger.error(f"Error in performance command: {e}")
            await update.message.reply_text("Failed to retrieve performance data.")

    async def recommendations_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Show top recommendations for improving win rate."""
        try:
            analytics = get_analytics_summary(days=30)
            
            message = "Recommendations (30 days)\n"
            message += f"{'='*30}\n\n"
            
            # Pain points
            pain_points = analytics.get('pain_points', [])
            if pain_points:
                message += "Pain Points:\n"
                for p in pain_points[:3]:
                    message += f"- {p['name']}: {p['issue']}\n"
                message += "\n"
            
            # Strengths
            strengths = analytics.get('strengths', [])
            if strengths:
                message += "Strengths:\n"
                for s in strengths[:3]:
                    message += f"- {s['name']}: {s['benefit']}\n"
                message += "\n"
            
            # Gate recommendations
            gate_recs = analytics.get('gate_recommendations', [])
            if gate_recs:
                message += "Gate Adjustments:\n"
                for g in gate_recs[:3]:
                    message += f"- {g['gate']}: {g['recommendation']}\n"
            
            if not (pain_points or strengths or gate_recs):
                message += "Not enough data for recommendations yet.\n"
                message += "Need at least 20 closed signals."
            
            await update.message.reply_text(message)
        except Exception as e:
            logger.error(f"Error in recommendations command: {e}")
            await update.message.reply_text("Failed to retrieve recommendations.")

    async def export_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Export AI analysis data and send it as a document."""
        days = 30
        symbol = None
        export_format = "ai"
        outcome_filter = None
        if context.args:
            try:
                days = int(context.args[0])
                days = max(1, min(days, 365))
                if len(context.args) > 1:
                    symbol = context.args[1].upper()
            except ValueError:
                symbol = context.args[0].upper()
            if len(context.args) > 2:
                export_format = context.args[2].lower()
            if len(context.args) > 3:
                outcome_filter = self._parse_outcome_filter(context.args[3])

        try:
            export_data = await asyncio.to_thread(
                export_for_ai_analysis,
                days=days,
                symbol=symbol,
                outcome_filter=outcome_filter,
            )

            if export_format not in ("ai", "ai-jsonl"):
                export_format = "ai"

            if export_format == "ai-jsonl":
                suffix = ".jsonl"
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    suffix=suffix,
                    delete=False,
                    encoding="utf-8"
                ) as tmp:
                    tmp.write(json.dumps(
                        {"type": "summary", "data": export_data.get("summary", {})},
                        default=str
                    ) + "\n")
                    tmp.write(json.dumps(
                        {"type": "data_dictionary", "data": export_data.get("data_dictionary", {})},
                        default=str
                    ) + "\n")
                    for signal in export_data.get("signals", []):
                        tmp.write(json.dumps({"type": "signal", "data": signal}, default=str) + "\n")
                    tmp_path = tmp.name
            else:
                suffix = ".json"
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    suffix=suffix,
                    delete=False,
                    encoding="utf-8"
                ) as tmp:
                    json.dump(export_data, tmp, indent=2, default=str)
                    tmp_path = tmp.name

            caption = f"AI export ({days} days)"
            if symbol:
                caption += f" - {symbol}"
            if export_format == "ai-jsonl":
                caption += " [jsonl]"
            if outcome_filter:
                caption += " (filtered)"

            with open(tmp_path, "rb") as doc:
                await self.application.bot.send_document(
                    chat_id=update.effective_chat.id,
                    document=doc,
                    caption=caption
                )

            os.remove(tmp_path)
        except Exception as e:
            logger.error(f"Error in export command: {e}")
            await update.message.reply_text("Failed to generate export.")

    def _parse_outcome_filter(self, raw: str) -> Optional[list]:
        """Parse comma-separated outcomes into SignalOutcome values."""
        if not raw:
            return None
        outcomes = []
        for value in raw.split(","):
            cleaned = value.strip().lower()
            if not cleaned:
                continue
            try:
                outcomes.append(SignalOutcome(cleaned))
            except ValueError:
                continue
        return outcomes or None


if __name__ == "__main__":
    bot = TelegramBot()
    bot.run()
