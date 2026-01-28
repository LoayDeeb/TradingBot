from datetime import datetime, timezone
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query

from feature_analyzer import (
    analyze_confluence_factors,
    analyze_feature_importance,
    analyze_gate_performance,
    export_for_ai_analysis,
    get_analytics_summary,
)
from models import SignalOutcome
from database import get_signals_with_outcomes
from outcome_tracker import get_outcome_summary

app = FastAPI(title="Signal Analytics API", version="1.0")


def _parse_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid datetime: {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_outcomes(outcome_values: Optional[str]) -> Optional[List[SignalOutcome]]:
    if not outcome_values:
        return None
    results: List[SignalOutcome] = []
    for raw in outcome_values.split(","):
        value = raw.strip().lower()
        if not value:
            continue
        try:
            results.append(SignalOutcome(value))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid outcome: {value}") from exc
    return results or None


def _status_to_outcomes(status: str) -> Optional[List[SignalOutcome]]:
    if status == "all":
        return None
    if status == "closed":
        return [
            SignalOutcome.WIN,
            SignalOutcome.LOSS,
            SignalOutcome.BREAKEVEN,
            SignalOutcome.PARTIAL_WIN,
        ]
    if status == "pending":
        return [SignalOutcome.PENDING]
    if status == "expired":
        return [SignalOutcome.EXPIRED]
    raise HTTPException(status_code=400, detail=f"Invalid status: {status}")


def _signal_to_dict(signal) -> dict:
    return {
        "id": signal.db_id,
        "timestamp": signal.timestamp.isoformat() if signal.timestamp else None,
        "symbol": signal.symbol,
        "type": signal.signal_type,
        "entry_zone": list(signal.entry_zone),
        "entry_price": signal.entry_price,
        "stop_loss": signal.stop_loss,
        "tp1": signal.tp1,
        "tp2": signal.tp2,
        "risk_reward": signal.risk_reward,
        "position_size": signal.position_size,
        "confluence_score": signal.confluence_score,
        "confluence_factors": signal.confluence_factors,
        "outcome": signal.outcome.value if signal.outcome else None,
        "outcome_pnl": signal.outcome_pnl,
        "outcome_rr_achieved": signal.outcome_rr_achieved,
        "outcome_details": signal.outcome_details,
        "feature_snapshot": signal.feature_snapshot,
        "ml_score": signal.ml_score,
    }


@app.get("/analytics/summary")
def analytics_summary(
    days: int = Query(30, ge=1, le=365),
    symbol: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
):
    start_date = _parse_datetime(start)
    end_date = _parse_datetime(end)
    return get_analytics_summary(
        days=days,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )


@app.get("/analytics/signals")
def analytics_signals(
    status: str = "all",
    days: int = Query(30, ge=1, le=365),
    symbol: Optional[str] = None,
    outcomes: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    limit: int = Query(500, ge=1, le=5000),
):
    start_date = _parse_datetime(start)
    end_date = _parse_datetime(end)
    outcome_filter = _parse_outcomes(outcomes) if outcomes else _status_to_outcomes(status)

    signals = get_signals_with_outcomes(
        days=days,
        outcome_filter=outcome_filter,
        symbol=symbol,
        limit=limit,
        start_date=start_date,
        end_date=end_date,
    )
    return {"count": len(signals), "signals": [_signal_to_dict(s) for s in signals]}


@app.get("/analytics/features/importance")
def analytics_features_importance(
    days: int = Query(30, ge=1, le=365),
    symbol: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
):
    start_date = _parse_datetime(start)
    end_date = _parse_datetime(end)
    results = analyze_feature_importance(
        days=days,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )
    return {"features": [r.__dict__ for r in results]}


@app.get("/analytics/gates/performance")
def analytics_gates_performance(
    days: int = Query(30, ge=1, le=365),
    symbol: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
):
    start_date = _parse_datetime(start)
    end_date = _parse_datetime(end)
    results = analyze_gate_performance(
        days=days,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )
    return {"gates": [r.__dict__ for r in results]}


@app.get("/analytics/confluence/performance")
def analytics_confluence_performance(
    days: int = Query(30, ge=1, le=365),
    symbol: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
):
    start_date = _parse_datetime(start)
    end_date = _parse_datetime(end)
    results = analyze_confluence_factors(
        days=days,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )
    return {"factors": [r.__dict__ for r in results]}


@app.get("/analytics/export/ai")
def analytics_export_ai(
    days: int = Query(30, ge=1, le=365),
    symbol: Optional[str] = None,
    outcomes: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
):
    start_date = _parse_datetime(start)
    end_date = _parse_datetime(end)
    outcome_filter = _parse_outcomes(outcomes)
    return export_for_ai_analysis(
        days=days,
        outcome_filter=outcome_filter,
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
    )


@app.get("/analytics/summary/outcomes")
def analytics_outcomes_summary(
    days: int = Query(30, ge=1, le=365),
    start: Optional[str] = None,
    end: Optional[str] = None,
):
    start_date = _parse_datetime(start)
    end_date = _parse_datetime(end)
    return get_outcome_summary(days=days, start_date=start_date, end_date=end_date)
