"""
ml_inference.py — loads the trained deterioration-risk model and scores
incoming vitals in parallel with the NEWS2 engine.

IMPORTANT: until you've actually trained a model (see ml/train_model.py),
this falls back to a simple, clearly-labeled HEURISTIC — not a trained
model. This lets the rest of the system (server, frontend, simulator)
run and be demoed end-to-end before the ML pipeline is finished, and
makes it obvious in the UI/logs which mode is active so you never
accidentally present the heuristic as if it were the real model.
"""

import os
import joblib
import numpy as np

MODEL_PATH = os.path.join(os.path.dirname(__file__), "..", "ml", "trained_model.joblib")

_model = None
_model_loaded = False


def _try_load_model():
    global _model, _model_loaded
    if _model_loaded:
        return
    _model_loaded = True
    if os.path.exists(MODEL_PATH):
        try:
            _model = joblib.load(MODEL_PATH)
            print(f"[ml_inference] Loaded trained model from {MODEL_PATH}")
        except Exception as e:
            print(f"[ml_inference] Failed to load model ({e}); using heuristic fallback.")
            _model = None
    else:
        print(f"[ml_inference] No trained model found at {MODEL_PATH}; using heuristic fallback.")


def is_using_real_model() -> bool:
    _try_load_model()
    return _model is not None


def _heuristic_risk_score(
    heart_rate, spo2, resp_rate, temperature, systolic_bp
) -> float:
    """
    NOT a trained model. A simple weighted-deviation heuristic so the
    pipeline has something to show before ml/train_model.py has been
    run. Deliberately crude — normalizes each vital's distance from a
    healthy midpoint and averages them into a 0-1 "risk" number.
    Replace this with real model inference as soon as training is done.
    """
    def dev(value, low, high):
        if value is None:
            return 0.0
        mid = (low + high) / 2
        span = (high - low) / 2
        return min(1.0, abs(value - mid) / span) if span > 0 else 0.0

    deviations = [
        dev(heart_rate, 60, 100),
        dev(spo2, 95, 100),
        dev(resp_rate, 12, 20),
        dev(temperature, 36.1, 37.5),
        dev(systolic_bp, 100, 130),
    ]
    return float(np.clip(np.mean(deviations), 0.0, 1.0))


def predict_risk(
    heart_rate=None, spo2=None, resp_rate=None, temperature=None, systolic_bp=None
) -> dict:
    """
    Returns: {"risk_score": float in [0,1], "using_real_model": bool}

    risk_score is intentionally on a 0-1 scale regardless of which path
    (real model vs heuristic) produced it, so the server/frontend code
    never needs to know which one is active.
    """
    _try_load_model()

    if _model is not None:
        # Feature order MUST match ml/train_model.py's training feature
        # order exactly. Keep these two files in sync.
        features = np.array([[
            heart_rate or 0, spo2 or 0, resp_rate or 0,
            temperature or 0, systolic_bp or 0,
        ]])
        try:
            proba = _model.predict_proba(features)[0][1]  # probability of positive class
            return {"risk_score": float(proba), "using_real_model": True}
        except Exception as e:
            print(f"[ml_inference] Model inference failed ({e}); falling back to heuristic for this reading.")

    score = _heuristic_risk_score(heart_rate, spo2, resp_rate, temperature, systolic_bp)
    return {"risk_score": score, "using_real_model": False}
