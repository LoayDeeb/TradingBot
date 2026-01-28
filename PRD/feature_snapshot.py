"""
Feature Snapshot Module

Captures a complete snapshot of all features/conditions when a signal is generated.
This data is used for ML training, analytics, and identifying pain points.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from signal_audit import SignalDecisionTrace, GateResult

logger = logging.getLogger(__name__)


def capture_signal_features(
    *,
    # Signal basics
    symbol: str,
    signal_type: str,
    entry_price: float,
    stop_loss: float,
    tp1: float,
    tp2: float,
    tp3: Optional[float] = None,
    risk_reward: float,
    position_size: float,
    
    # Zone details
    zone_type: str,
    zone_source: Optional[str] = None,
    zone_id: Optional[str] = None,
    zone_top: Optional[float] = None,
    zone_bottom: Optional[float] = None,
    zone_touches: Optional[int] = None,
    zone_is_fresh: Optional[bool] = None,
    zone_invalidation: Optional[float] = None,
    
    # Market context
    price_position_pct: Optional[float] = None,
    dealing_range_source: Optional[str] = None,
    current_session: Optional[str] = None,
    volatility_regime: Optional[str] = None,
    htf_bias: Optional[int] = None,
    
    # Structure details
    structure_type: Optional[str] = None,
    structure_bar_index: Optional[int] = None,
    structure_level: Optional[float] = None,
    structure_strength: Optional[int] = None,
    impulse_high: Optional[float] = None,
    impulse_low: Optional[float] = None,
    
    # Displacement details
    displacement_score: Optional[float] = None,
    displacement_body_ratio: Optional[float] = None,
    displacement_atr_multiple: Optional[float] = None,
    displacement_fvg_created: Optional[bool] = None,
    displacement_momentum: Optional[float] = None,
    displacement_commitment: Optional[float] = None,
    
    # OTE details
    in_ote_zone: bool = False,
    ote_alignment_pct: Optional[float] = None,
    
    # Confluence details
    confluence_score: float = 0.0,
    confluence_factors: Optional[List[str]] = None,
    ob_fvg_overlap: bool = False,
    mtf_stack: bool = False,
    
    # Liquidity details
    has_liquidity_sweep: bool = False,
    liquidity_type: Optional[str] = None,
    liquidity_direction: Optional[int] = None,
    
    # IDM (Inducement) details
    idm_detected: bool = False,
    idm_swept: bool = False,
    idm_type: Optional[str] = None,
    idm_price: Optional[float] = None,
    idm_distance_atr: Optional[float] = None,
    bars_since_idm_sweep: Optional[int] = None,
    
    # Strategy details
    strategy_name: Optional[str] = None,
    strategy_quality: Optional[float] = None,
    is_trend_following: bool = False,
    
    # Gate results from decision trace
    gate_results: Optional[List[GateResult]] = None,
    
    # TP details
    tp1_source: Optional[str] = None,
    tp2_source: Optional[str] = None,
    tp3_source: Optional[str] = None,
    tp_mode: Optional[str] = None,
    
    # Additional context
    atr: Optional[float] = None,
    spread: Optional[float] = None,
    
    # Raw metadata dict (merged into snapshot)
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Capture a complete feature snapshot for a signal.
    
    All parameters are optional except for the basic signal details.
    The snapshot is used for:
    - ML model training (predicting win probability)
    - Feature importance analysis
    - Gate performance tracking
    - Identifying pain points in the system
    
    Returns:
        Dict containing all captured features, ready for JSON serialization.
    """
    snapshot: Dict[str, Any] = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "version": "1.0",
        
        # Signal basics
        "signal": {
            "symbol": symbol,
            "type": signal_type,
            "entry_price": entry_price,
            "stop_loss": stop_loss,
            "tp1": tp1,
            "tp2": tp2,
            "tp3": tp3,
            "risk_reward": risk_reward,
            "position_size": position_size,
        },
        
        # Zone details
        "zone": {
            "type": zone_type,
            "source": zone_source,
            "id": zone_id,
            "top": zone_top,
            "bottom": zone_bottom,
            "touches": zone_touches,
            "is_fresh": zone_is_fresh,
            "invalidation": zone_invalidation,
        },
        
        # Market context
        "market": {
            "price_position_pct": _safe_round(price_position_pct, 4),
            "dealing_range_source": dealing_range_source,
            "session": current_session,
            "volatility_regime": volatility_regime,
            "htf_bias": htf_bias,
            "atr": _safe_round(atr, 6),
            "spread": _safe_round(spread, 6),
        },
        
        # Structure details
        "structure": {
            "type": structure_type,
            "bar_index": structure_bar_index,
            "level": _safe_round(structure_level, 6),
            "strength": structure_strength,
            "impulse_high": _safe_round(impulse_high, 6),
            "impulse_low": _safe_round(impulse_low, 6),
        },
        
        # Displacement details
        "displacement": {
            "score": _safe_round(displacement_score, 4),
            "body_ratio": _safe_round(displacement_body_ratio, 4),
            "atr_multiple": _safe_round(displacement_atr_multiple, 4),
            "fvg_created": displacement_fvg_created,
            "momentum": _safe_round(displacement_momentum, 4),
            "commitment": _safe_round(displacement_commitment, 4),
        },
        
        # OTE details
        "ote": {
            "in_zone": in_ote_zone,
            "alignment_pct": _safe_round(ote_alignment_pct, 4),
        },
        
        # Confluence details
        "confluence": {
            "score": confluence_score,
            "factors": confluence_factors or [],
            "ob_fvg_overlap": ob_fvg_overlap,
            "mtf_stack": mtf_stack,
        },
        
        # Liquidity details
        "liquidity": {
            "has_sweep": has_liquidity_sweep,
            "type": liquidity_type,
            "direction": liquidity_direction,
        },
        
        # IDM (Inducement) details
        "idm": {
            "detected": idm_detected,
            "swept": idm_swept,
            "type": idm_type,
            "price": _safe_round(idm_price, 6),
            "distance_atr": _safe_round(idm_distance_atr, 4),
            "bars_since_sweep": bars_since_idm_sweep,
        },
        
        # Strategy details
        "strategy": {
            "name": strategy_name,
            "quality": _safe_round(strategy_quality, 4),
            "is_trend_following": is_trend_following,
        },
        
        # TP details
        "take_profit": {
            "tp1_source": tp1_source,
            "tp2_source": tp2_source,
            "tp3_source": tp3_source,
            "mode": tp_mode,
        },
    }
    
    # Add gate results if provided
    if gate_results:
        snapshot["gates"] = [
            {
                "name": gate.name,
                "passed": gate.passed,
                "details": _safe_dict(gate.details),
            }
            for gate in gate_results
        ]
    
    # Merge additional metadata
    if metadata:
        snapshot["metadata"] = _safe_dict(metadata)
    
    return snapshot


def extract_ml_features(snapshot: Dict[str, Any]) -> Dict[str, float]:
    """
    Extract numeric features from a snapshot for ML model training.
    
    Converts the nested snapshot structure into a flat dict of numeric values
    suitable for sklearn models.
    
    Args:
        snapshot: A feature snapshot dict
    
    Returns:
        Dict of feature_name -> float value (all numeric)
    """
    features: Dict[str, float] = {}
    
    # Signal features
    signal = snapshot.get("signal", {})
    features["risk_reward"] = float(signal.get("risk_reward") or 0)
    features["position_size"] = float(signal.get("position_size") or 0)
    
    # Zone features
    zone = snapshot.get("zone", {})
    features["zone_touches"] = float(zone.get("touches") or 0)
    features["zone_is_fresh"] = 1.0 if zone.get("is_fresh") else 0.0
    features["zone_type_premium"] = 1.0 if zone.get("type") == "premium" else 0.0
    features["zone_type_discount"] = 1.0 if zone.get("type") == "discount" else 0.0
    features["zone_source_ob"] = 1.0 if zone.get("source") == "order_block" else 0.0
    features["zone_source_fvg"] = 1.0 if zone.get("source") == "fvg" else 0.0
    
    # Market features
    market = snapshot.get("market", {})
    features["price_position_pct"] = float(market.get("price_position_pct") or 0.5)
    features["htf_bias"] = float(market.get("htf_bias") or 0)
    features["atr"] = float(market.get("atr") or 0)
    
    # Session encoding
    session = market.get("session") or ""
    features["session_london"] = 1.0 if "london" in session.lower() else 0.0
    features["session_ny"] = 1.0 if "new_york" in session.lower() or "ny" in session.lower() else 0.0
    features["session_asia"] = 1.0 if "asia" in session.lower() or "tokyo" in session.lower() else 0.0
    
    # Volatility encoding
    vol = market.get("volatility_regime") or ""
    features["volatility_high"] = 1.0 if vol == "high" else 0.0
    features["volatility_low"] = 1.0 if vol == "low" else 0.0
    
    # Structure features
    structure = snapshot.get("structure", {})
    features["structure_strength"] = float(structure.get("strength") or 0)
    features["structure_bos"] = 1.0 if structure.get("type") == "BOS" else 0.0
    features["structure_choch"] = 1.0 if structure.get("type") == "CHoCH" else 0.0
    
    # Displacement features
    displacement = snapshot.get("displacement", {})
    features["displacement_score"] = float(displacement.get("score") or 0)
    features["displacement_body_ratio"] = float(displacement.get("body_ratio") or 0)
    features["displacement_atr_multiple"] = float(displacement.get("atr_multiple") or 0)
    features["displacement_fvg_created"] = 1.0 if displacement.get("fvg_created") else 0.0
    features["displacement_momentum"] = float(displacement.get("momentum") or 0)
    features["displacement_commitment"] = float(displacement.get("commitment") or 0)
    
    # OTE features
    ote = snapshot.get("ote", {})
    features["ote_in_zone"] = 1.0 if ote.get("in_zone") else 0.0
    features["ote_alignment_pct"] = float(ote.get("alignment_pct") or 0)
    
    # Confluence features
    confluence = snapshot.get("confluence", {})
    features["confluence_score"] = float(confluence.get("score") or 0)
    features["confluence_ob_fvg_overlap"] = 1.0 if confluence.get("ob_fvg_overlap") else 0.0
    features["confluence_mtf_stack"] = 1.0 if confluence.get("mtf_stack") else 0.0
    features["confluence_factor_count"] = float(len(confluence.get("factors") or []))
    
    # Liquidity features
    liquidity = snapshot.get("liquidity", {})
    features["liquidity_has_sweep"] = 1.0 if liquidity.get("has_sweep") else 0.0
    features["liquidity_internal"] = 1.0 if liquidity.get("type") == "internal" else 0.0
    features["liquidity_external"] = 1.0 if liquidity.get("type") == "external" else 0.0
    
    # IDM features
    idm = snapshot.get("idm", {})
    features["idm_detected"] = 1.0 if idm.get("detected") else 0.0
    features["idm_swept"] = 1.0 if idm.get("swept") else 0.0
    features["idm_type_major"] = 1.0 if idm.get("type") == "major" else 0.0
    features["idm_type_minor"] = 1.0 if idm.get("type") == "minor" else 0.0
    features["idm_distance_atr"] = float(idm.get("distance_atr") or 0)
    features["idm_bars_since_sweep"] = float(idm.get("bars_since_sweep") or 0)
    
    # Strategy features
    strategy = snapshot.get("strategy", {})
    features["strategy_quality"] = float(strategy.get("quality") or 0)
    features["strategy_trend_following"] = 1.0 if strategy.get("is_trend_following") else 0.0
    
    # Gate pass count
    gates = snapshot.get("gates", [])
    features["gates_passed"] = float(sum(1 for g in gates if g.get("passed")))
    features["gates_total"] = float(len(gates))
    features["gates_pass_rate"] = features["gates_passed"] / max(features["gates_total"], 1)
    
    return features


def _safe_round(value: Optional[float], decimals: int) -> Optional[float]:
    """Safely round a value, handling None."""
    if value is None:
        return None
    try:
        return round(float(value), decimals)
    except (TypeError, ValueError):
        return None


def _safe_dict(obj: Any) -> Dict[str, Any]:
    """Convert an object to a JSON-safe dict."""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        result = {}
        for key, value in obj.items():
            try:
                if isinstance(value, (str, int, float, bool, type(None))):
                    result[str(key)] = value
                elif isinstance(value, (list, tuple)):
                    result[str(key)] = [_safe_value(v) for v in value]
                elif isinstance(value, dict):
                    result[str(key)] = _safe_dict(value)
                else:
                    result[str(key)] = str(value)
            except Exception:
                result[str(key)] = str(value)
        return result
    return {"value": str(obj)}


def _safe_value(value: Any) -> Any:
    """Convert a value to a JSON-safe type."""
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return _safe_dict(value)
    if isinstance(value, (list, tuple)):
        return [_safe_value(v) for v in value]
    return str(value)
