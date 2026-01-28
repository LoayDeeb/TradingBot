"""
Signal Scorer Module

ML-based signal scoring using historical win/loss data.
Trains a lightweight model to predict win probability for new signals.
"""

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from models import Signal, SignalOutcome
from database import get_signals_with_outcomes
from feature_snapshot import extract_ml_features

logger = logging.getLogger(__name__)

MODEL_PATH = Path(os.environ.get("ML_MODEL_PATH", "models/signal_scorer.joblib"))
METRICS_PATH = Path(os.environ.get("ML_METRICS_PATH", "models/scorer_metrics.json"))
MIN_TRAINING_SAMPLES = int(os.environ.get("ML_MIN_TRAINING_SAMPLES", "100"))
RETRAIN_INTERVAL_DAYS = 7


@dataclass
class ModelMetrics:
    """Metrics from model training."""
    trained_at: str
    samples_total: int
    samples_wins: int
    samples_losses: int
    accuracy: float
    precision: float
    recall: float
    f1: float
    auc: float
    feature_count: int
    top_features: List[Tuple[str, float]]


class SignalScorer:
    """ML-based signal scorer using logistic regression or gradient boosting."""

    def __init__(self):
        self.model = None
        self.feature_names: List[str] = []
        self.metrics: Optional[ModelMetrics] = None
        self._load_model()

    def _load_model(self) -> bool:
        """Load trained model from disk if available."""
        if not MODEL_PATH.exists():
            logger.info("No trained model found at %s", MODEL_PATH)
            return False

        try:
            import joblib
            data = joblib.load(MODEL_PATH)
            self.model = data["model"]
            self.feature_names = data["feature_names"]
            logger.info("Loaded signal scorer model with %d features", len(self.feature_names))

            if METRICS_PATH.exists():
                with open(METRICS_PATH, "r", encoding="utf-8") as f:
                    metrics_dict = json.load(f)
                self.metrics = ModelMetrics(**metrics_dict)

            return True
        except Exception as e:
            logger.error("Failed to load model: %s", e)
            return False

    def is_ready(self) -> bool:
        """Check if model is trained and ready for scoring."""
        return self.model is not None

    def score(self, signal: Signal) -> Optional[float]:
        """
        Score a signal's win probability.

        Args:
            signal: The signal to score

        Returns:
            Win probability 0.0-1.0, or None if model not ready
        """
        if not self.is_ready():
            return None

        if not signal.feature_snapshot:
            logger.warning("Signal has no feature snapshot, cannot score")
            return None

        try:
            features = extract_ml_features(signal.feature_snapshot)
            feature_vector = [features.get(name, 0.0) for name in self.feature_names]

            import numpy as np
            X = np.array([feature_vector])
            proba = self.model.predict_proba(X)[0]
            win_prob = float(proba[1]) if len(proba) > 1 else float(proba[0])

            return round(win_prob, 4)
        except Exception as e:
            logger.error("Error scoring signal: %s", e)
            return None

    def train(
        self,
        days: int = 90,
        min_samples: int = MIN_TRAINING_SAMPLES,
        use_gradient_boosting: bool = False,
    ) -> Optional[ModelMetrics]:
        """
        Train or retrain the model on historical data.

        Args:
            days: Number of days of history to use
            min_samples: Minimum closed signals required
            use_gradient_boosting: Use GradientBoostingClassifier instead of LogisticRegression

        Returns:
            ModelMetrics if training successful, None otherwise
        """
        outcome_filter = [SignalOutcome.WIN, SignalOutcome.LOSS]
        signals = get_signals_with_outcomes(days=days, outcome_filter=outcome_filter)

        signals_with_snapshots = [s for s in signals if s.feature_snapshot]

        if len(signals_with_snapshots) < min_samples:
            logger.warning(
                "Insufficient training data: %d signals (need %d)",
                len(signals_with_snapshots),
                min_samples,
            )
            return None

        logger.info("Training on %d signals", len(signals_with_snapshots))

        X_data: List[Dict[str, float]] = []
        y_data: List[int] = []

        for signal in signals_with_snapshots:
            features = extract_ml_features(signal.feature_snapshot)
            X_data.append(features)
            y_data.append(1 if signal.outcome == SignalOutcome.WIN else 0)

        if not X_data:
            logger.error("No valid feature data extracted")
            return None

        all_feature_names = sorted(set().union(*(d.keys() for d in X_data)))
        self.feature_names = all_feature_names

        import numpy as np
        X = np.array([[d.get(name, 0.0) for name in all_feature_names] for d in X_data])
        y = np.array(y_data)

        from sklearn.model_selection import train_test_split, cross_val_score
        from sklearn.preprocessing import StandardScaler
        from sklearn.pipeline import Pipeline
        from sklearn.metrics import (
            accuracy_score,
            precision_score,
            recall_score,
            f1_score,
            roc_auc_score,
        )

        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=42, stratify=y
        )

        if use_gradient_boosting:
            from sklearn.ensemble import GradientBoostingClassifier
            classifier = GradientBoostingClassifier(
                n_estimators=100,
                max_depth=3,
                learning_rate=0.1,
                random_state=42,
            )
        else:
            from sklearn.linear_model import LogisticRegression
            classifier = LogisticRegression(
                max_iter=1000,
                random_state=42,
                class_weight="balanced",
            )

        pipeline = Pipeline([
            ("scaler", StandardScaler()),
            ("classifier", classifier),
        ])

        pipeline.fit(X_train, y_train)

        y_pred = pipeline.predict(X_test)
        y_proba = pipeline.predict_proba(X_test)[:, 1]

        accuracy = accuracy_score(y_test, y_pred)
        precision = precision_score(y_test, y_pred, zero_division=0)
        recall = recall_score(y_test, y_pred, zero_division=0)
        f1 = f1_score(y_test, y_pred, zero_division=0)

        try:
            auc = roc_auc_score(y_test, y_proba)
        except ValueError:
            auc = 0.5

        top_features = self._get_feature_importance(pipeline, all_feature_names)

        self.model = pipeline
        self.metrics = ModelMetrics(
            trained_at=datetime.now(timezone.utc).isoformat(),
            samples_total=len(signals_with_snapshots),
            samples_wins=sum(y_data),
            samples_losses=len(y_data) - sum(y_data),
            accuracy=round(accuracy, 4),
            precision=round(precision, 4),
            recall=round(recall, 4),
            f1=round(f1, 4),
            auc=round(auc, 4),
            feature_count=len(all_feature_names),
            top_features=top_features[:10],
        )

        self._save_model()

        logger.info(
            "Model trained: accuracy=%.3f, precision=%.3f, recall=%.3f, AUC=%.3f",
            accuracy,
            precision,
            recall,
            auc,
        )

        return self.metrics

    def _get_feature_importance(
        self,
        pipeline: Any,
        feature_names: List[str],
    ) -> List[Tuple[str, float]]:
        """Extract feature importance from trained model."""
        try:
            classifier = pipeline.named_steps["classifier"]

            if hasattr(classifier, "feature_importances_"):
                importances = classifier.feature_importances_
            elif hasattr(classifier, "coef_"):
                importances = abs(classifier.coef_[0])
            else:
                return []

            feature_importance = list(zip(feature_names, importances))
            feature_importance.sort(key=lambda x: abs(x[1]), reverse=True)

            return [(name, round(float(imp), 4)) for name, imp in feature_importance]
        except Exception as e:
            logger.warning("Could not extract feature importance: %s", e)
            return []

    def _save_model(self) -> bool:
        """Save trained model to disk."""
        if self.model is None:
            return False

        try:
            MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)

            import joblib
            joblib.dump(
                {"model": self.model, "feature_names": self.feature_names},
                MODEL_PATH,
            )

            if self.metrics:
                metrics_dict = {
                    "trained_at": self.metrics.trained_at,
                    "samples_total": self.metrics.samples_total,
                    "samples_wins": self.metrics.samples_wins,
                    "samples_losses": self.metrics.samples_losses,
                    "accuracy": self.metrics.accuracy,
                    "precision": self.metrics.precision,
                    "recall": self.metrics.recall,
                    "f1": self.metrics.f1,
                    "auc": self.metrics.auc,
                    "feature_count": self.metrics.feature_count,
                    "top_features": self.metrics.top_features,
                }
                with open(METRICS_PATH, "w", encoding="utf-8") as f:
                    json.dump(metrics_dict, f, indent=2)

            logger.info("Saved model to %s", MODEL_PATH)
            return True
        except Exception as e:
            logger.error("Failed to save model: %s", e)
            return False

    def get_metrics_summary(self) -> Dict[str, Any]:
        """Get model metrics as a dict for display."""
        if not self.metrics:
            return {"status": "not_trained"}

        return {
            "status": "ready",
            "trained_at": self.metrics.trained_at,
            "samples": self.metrics.samples_total,
            "win_rate_training": round(
                self.metrics.samples_wins / max(self.metrics.samples_total, 1) * 100, 1
            ),
            "accuracy": self.metrics.accuracy,
            "precision": self.metrics.precision,
            "recall": self.metrics.recall,
            "f1": self.metrics.f1,
            "auc": self.metrics.auc,
            "top_features": self.metrics.top_features[:5],
        }

    def needs_retraining(self) -> bool:
        """Check if model should be retrained."""
        if not self.metrics:
            return True

        from datetime import timedelta

        try:
            trained_at = datetime.fromisoformat(self.metrics.trained_at.replace("Z", "+00:00"))
            age = datetime.now(timezone.utc) - trained_at
            return age > timedelta(days=RETRAIN_INTERVAL_DAYS)
        except Exception:
            return True


_scorer_instance: Optional[SignalScorer] = None


def get_scorer() -> SignalScorer:
    """Get singleton scorer instance."""
    global _scorer_instance
    if _scorer_instance is None:
        _scorer_instance = SignalScorer()
    return _scorer_instance


def score_signal(signal: Signal) -> Optional[float]:
    """Score a signal using the trained model."""
    return get_scorer().score(signal)


def train_model(
    days: int = 90,
    min_samples: int = MIN_TRAINING_SAMPLES,
    use_gradient_boosting: bool = False,
) -> Optional[ModelMetrics]:
    """Train or retrain the scoring model."""
    return get_scorer().train(
        days=days,
        min_samples=min_samples,
        use_gradient_boosting=use_gradient_boosting,
    )


def is_scorer_ready() -> bool:
    """Check if scorer is ready for use."""
    return get_scorer().is_ready()


def get_scorer_metrics() -> Dict[str, Any]:
    """Get scorer metrics summary."""
    return get_scorer().get_metrics_summary()
