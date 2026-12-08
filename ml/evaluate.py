"""
evaluate.py — the headline comparison for your presentation: does the
trained ML model actually beat NEWS2 on held-out data?

Computes AUROC for both the trained model AND a NEWS2-score-as-predictor
baseline on the same held-out rows, so you have a real, defensible
number to put in front of judges (e.g. "our model: AUROC 0.87 vs
NEWS2: AUROC 0.79 on the same test set").

Run: python evaluate.py   (after train_model.py has produced trained_model.joblib)
"""

import os
import sys
import pandas as pd
import joblib
from sklearn.model_selection import train_test_split
from sklearn.metrics import roc_auc_score

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import news2  # noqa: E402  (import after sys.path modification, deliberately)

DATA_PATH = os.path.join(os.path.dirname(__file__), "processed_data.csv")
MODEL_PATH = os.path.join(os.path.dirname(__file__), "trained_model.joblib")
FEATURE_COLUMNS = ["heart_rate", "spo2", "resp_rate", "temperature", "systolic_bp"]


def compute_news2_scores(df):
    scores = []
    for _, row in df.iterrows():
        vitals = news2.VitalsInput(
            respiration_rate=row["resp_rate"],
            spo2=row["spo2"],
            systolic_bp=row["systolic_bp"],
            heart_rate=row["heart_rate"],
            temperature=row["temperature"],
        )
        result = news2.calculate_news2(vitals)
        scores.append(result.total_score)
    return scores


def main():
    if not os.path.exists(DATA_PATH):
        raise FileNotFoundError(f"{DATA_PATH} not found. Run data_prep.py first.")
    if not os.path.exists(MODEL_PATH):
        raise FileNotFoundError(f"{MODEL_PATH} not found. Run train_model.py first.")

    df = pd.read_csv(DATA_PATH)
    _, test_df = train_test_split(
        df, test_size=0.2, random_state=42, stratify=df["label"]
    )

    print(f"Evaluating on {len(test_df)} held-out rows...")

    # --- ML model ---
    model = joblib.load(MODEL_PATH)
    X_test = test_df[FEATURE_COLUMNS].values
    y_test = test_df["label"].values
    ml_proba = model.predict_proba(X_test)[:, 1]
    ml_auc = roc_auc_score(y_test, ml_proba)

    # --- NEWS2 baseline: use the raw total score as the "risk predictor" ---
    print("Computing NEWS2 scores for baseline comparison (this takes a moment)...")
    news2_scores = compute_news2_scores(test_df)
    news2_auc = roc_auc_score(y_test, news2_scores)

    print("\n" + "=" * 50)
    print(f"  ML model AUROC:  {ml_auc:.4f}")
    print(f"  NEWS2 AUROC:     {news2_auc:.4f}")
    print(f"  Improvement:     {ml_auc - news2_auc:+.4f}")
    print("=" * 50)
    print("\nUse these numbers in your presentation -- this is the direct,")
    print("apples-to-apples comparison judges will want to see.")


if __name__ == "__main__":
    main()
