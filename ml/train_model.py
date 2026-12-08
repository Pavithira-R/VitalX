"""
train_model.py — trains the deterioration-risk model.

Uses Random Forest by default (no extra dependency beyond
scikit-learn, trains in under a minute even on a modest laptop).
Switch USE_XGBOOST = True below if you have xgboost installed and
want to compare -- published results suggest XGBoost edges out RF
on this kind of data, but RF is the safer default under time
pressure since it has fewer hyperparameters to get wrong.

Handles severe class imbalance (sepsis-positive rows are a small
minority) via class_weight="balanced" rather than SMOTE -- simpler,
no risk of generating physiologically implausible synthetic vitals,
and a reasonable first choice per the original architecture doc's own
plan (which listed SMOTE as one option, not the only one).

Run: python train_model.py
"""

import os
import pandas as pd
import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import roc_auc_score, classification_report
import joblib

USE_XGBOOST = False  # flip to True if xgboost is installed and you want to try it

DATA_PATH = os.path.join(os.path.dirname(__file__), "processed_data.csv")
MODEL_OUTPUT_PATH = os.path.join(os.path.dirname(__file__), "trained_model.joblib")

# MUST match the feature order in server/ml_inference.py's predict_risk()
FEATURE_COLUMNS = ["heart_rate", "spo2", "resp_rate", "temperature", "systolic_bp"]


def main():
    if not os.path.exists(DATA_PATH):
        raise FileNotFoundError(
            f"{DATA_PATH} not found. Run data_prep.py first (see ml/README.md)."
        )

    df = pd.read_csv(DATA_PATH)
    X = df[FEATURE_COLUMNS].values
    y = df["label"].values

    print(f"Dataset: {len(df)} rows, {y.mean():.3%} positive rate")

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    if USE_XGBOOST:
        from xgboost import XGBClassifier
        scale_pos_weight = (y_train == 0).sum() / max(1, (y_train == 1).sum())
        model = XGBClassifier(
            n_estimators=200, max_depth=5, learning_rate=0.1,
            scale_pos_weight=scale_pos_weight, eval_metric="auc",
            random_state=42,
        )
    else:
        model = RandomForestClassifier(
            n_estimators=200, max_depth=10, class_weight="balanced",
            random_state=42, n_jobs=-1,
        )

    print(f"Training {'XGBoost' if USE_XGBOOST else 'Random Forest'}...")
    model.fit(X_train, y_train)

    y_pred_proba = model.predict_proba(X_test)[:, 1]
    auc = roc_auc_score(y_test, y_pred_proba)
    print(f"\nTest set AUROC: {auc:.4f}")
    print("\nClassification report at 0.5 threshold:")
    print(classification_report(y_test, y_pred_proba >= 0.5))

    if hasattr(model, "feature_importances_"):
        print("\nFeature importances:")
        for name, importance in zip(FEATURE_COLUMNS, model.feature_importances_):
            print(f"  {name}: {importance:.3f}")

    joblib.dump(model, MODEL_OUTPUT_PATH)
    print(f"\nSaved model to {MODEL_OUTPUT_PATH}")
    print("Restart the server -- ml_inference.py will pick this up automatically.")


if __name__ == "__main__":
    main()
