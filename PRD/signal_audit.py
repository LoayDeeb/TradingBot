import json
import logging
import os
from dataclasses import dataclass
from typing import Dict, List

logger = logging.getLogger(__name__)

DEFAULT_AUDIT_PATH = "audit/decision_traces.jsonl"


@dataclass
class GateResult:
    name: str
    passed: bool
    details: Dict


@dataclass
class SignalDecisionTrace:
    symbol: str
    timeframe: str
    gates: List[GateResult]
    created_at: str


def _safe_details(details: object) -> Dict:
    if isinstance(details, dict):
        return details
    return {"detail": str(details)}


def _get_log_path() -> str:
    return os.getenv("AUDIT_LOG_PATH", DEFAULT_AUDIT_PATH)


def _trace_to_dict(trace: SignalDecisionTrace) -> Dict:
    return {
        "symbol": trace.symbol,
        "timeframe": trace.timeframe,
        "created_at": trace.created_at,
        "gates": [
            {
                "name": gate.name,
                "passed": gate.passed,
                "details": _safe_details(gate.details),
            }
            for gate in trace.gates
        ],
    }


def record_trace(trace: SignalDecisionTrace) -> None:
    """Persist a decision trace as JSONL for audit/debug."""
    try:
        path = _get_log_path()
        dir_name = os.path.dirname(path)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
        payload = _trace_to_dict(trace)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=True, default=str) + "\n")
    except Exception as exc:
        logger.debug(f"Failed to record decision trace: {exc}")
