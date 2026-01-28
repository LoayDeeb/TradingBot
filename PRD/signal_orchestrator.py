"""
Signal Orchestrator

Runs the existing SMC signal engine alongside the IDM intraday module.
Deduplicates overlapping signals and returns both outputs for downstream handling.
"""

from dataclasses import dataclass
from typing import Optional, Tuple
import logging

from config import TradingMode, get_cache_tolerance
from mtf_analyzer import analyze_mtf, MTFAnalysis
from signal_engine import generate_signal, generate_signal_with_strategy_comparison
from idm_intraday import generate_idm_intraday_intent, IDMIntent
from models import Signal

logger = logging.getLogger(__name__)


@dataclass
class OrchestratorResult:
    signal: Optional[Signal]
    mtf_analysis: Optional[MTFAnalysis]
    comparison_message: Optional[str]
    idm_intent: Optional[IDMIntent]


def _signal_direction(signal: Signal) -> Optional[int]:
    if signal.signal_type == "BUY":
        return 1
    if signal.signal_type == "SELL":
        return -1
    return None


def _intent_direction(intent: IDMIntent) -> Optional[int]:
    if intent.direction == "LONG":
        return 1
    if intent.direction == "SHORT":
        return -1
    return None


def _is_duplicate_intent(signal: Signal, intent: IDMIntent) -> bool:
    direction = _signal_direction(signal)
    intent_dir = _intent_direction(intent)
    if direction is None or intent_dir is None or direction != intent_dir:
        return False

    entry_mid = (signal.entry_zone[0] + signal.entry_zone[1]) / 2.0
    tolerance = get_cache_tolerance(signal.symbol, entry_mid)
    return abs(intent.entry_price - entry_mid) <= tolerance


def generate_signals(
    symbol: str,
    trading_mode: TradingMode,
    account_balance: float,
    risk_percent: float,
    using_default_balance: bool,
    enable_strategy_comparison: bool,
    enable_idm_intraday: bool,
    min_confluence: int = 2,
    min_quality_score: float = 0.4,
) -> OrchestratorResult:
    signal: Optional[Signal] = None
    mtf_analysis: Optional[MTFAnalysis] = None
    comparison_message: Optional[str] = None

    if enable_strategy_comparison:
        result = generate_signal_with_strategy_comparison(
            symbol=symbol,
            trading_mode=trading_mode,
            account_balance=account_balance,
            risk_percent=risk_percent,
            min_confluence=min_confluence,
            using_default_balance=using_default_balance,
            min_quality_score=min_quality_score,
        )
        if result is not None:
            signal, mtf_analysis, _strategy_results, comparison_message = result
    else:
        result = generate_signal(
            symbol=symbol,
            trading_mode=trading_mode,
            account_balance=account_balance,
            risk_percent=risk_percent,
            min_confluence=min_confluence,
            using_default_balance=using_default_balance,
        )
        if result is not None:
            signal, mtf_analysis = result

    if mtf_analysis is None and enable_idm_intraday:
        mtf_analysis = analyze_mtf(symbol, trading_mode)

    idm_intent: Optional[IDMIntent] = None
    if enable_idm_intraday and mtf_analysis is not None:
        idm_intent = generate_idm_intraday_intent(symbol, mtf_analysis)

    if signal is not None and idm_intent is not None:
        if _is_duplicate_intent(signal, idm_intent):
            logger.info(
                f"[{symbol}] IDM intent overlaps with main signal; skipping IDM intent"
            )
            idm_intent = None

    return OrchestratorResult(
        signal=signal,
        mtf_analysis=mtf_analysis,
        comparison_message=comparison_message,
        idm_intent=idm_intent,
    )
