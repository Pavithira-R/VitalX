"""
data_prep.py — loads PhysioNet 2019 Sepsis Challenge .psv files and
builds a flat, model-ready CSV.

Each .psv file is one patient's ICU stay, one row per hour, with
columns including HR, O2Sat, Temp, SBP, MAP, DBP, Resp, and
SepsisLabel. This script:
  1. Reads every .psv file under data/training_setA and training_setB
  2. Keeps just the columns we actually use (matching the vitals our
     ESP32 + simulator can realistically produce)
  3. Drops rows missing ALL of the core vitals (nothing to learn from)
  4. Forward-fills short gaps within a patient (a missed hourly
     reading shouldn't drop the whole row if nearby readings exist)
  5. Writes processed_data.csv for train_model.py to consume

Run: python data_prep.py
"""

import os
import glob
import pandas as pd

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
OUTPUT_PATH = os.path.join(os.path.dirname(__file__), "processed_data.csv")

# Matches the vitals our system actually has (real or simulated).
# Note: PhysioNet uses SBP for systolic BP; O2Sat for SpO2.
CORE_COLUMNS = ["HR", "O2Sat", "Resp", "Temp", "SBP", "SepsisLabel"]


def find_psv_files():
    patterns = [
        os.path.join(DATA_DIR, "training_setA", "*.psv"),
        os.path.join(DATA_DIR, "training_setB", "*.psv"),
        os.path.join(DATA_DIR, "*.psv"),  # fallback if extracted flat
    ]
    files = []
    for p in patterns:
        files.extend(glob.glob(p))
    return files


def load_and_process():
    files = find_psv_files()
    if not files:
        raise FileNotFoundError(
            f"No .psv files found under {DATA_DIR}. "
            f"See ml/README.md for the manual download steps -- "
            f"PhysioNet requires downloading via browser, not automated fetch."
        )

    print(f"Found {len(files)} patient files. Processing...")

    all_rows = []
    for i, filepath in enumerate(files):
        if i % 2000 == 0 and i > 0:
            print(f"  ...{i}/{len(files)} files processed")

        df = pd.read_csv(filepath, sep="|")

        missing_cols = [c for c in CORE_COLUMNS if c not in df.columns]
        if missing_cols:
            continue  # skip malformed files rather than crash the whole run

        df = df[CORE_COLUMNS].copy()

        # Forward-fill within this one patient's timeline only -- gaps
        # of a missed hourly reading get bridged from the prior reading,
        # which is a reasonable clinical assumption (vitals don't reset
        # to unknown just because one measurement was skipped).
        df = df.ffill()

        # Drop rows still missing a core vital after fill (e.g. very
        # start of a stay before the first reading of that type).
        df = df.dropna(subset=["HR", "O2Sat", "Resp", "Temp", "SBP"])

        df["patient_file"] = os.path.basename(filepath)
        all_rows.append(df)

    if not all_rows:
        raise ValueError("No usable rows found across any patient file -- check data format.")

    combined = pd.concat(all_rows, ignore_index=True)
    combined = combined.rename(columns={
        "HR": "heart_rate",
        "O2Sat": "spo2",
        "Resp": "resp_rate",
        "Temp": "temperature",
        "SBP": "systolic_bp",
        "SepsisLabel": "label",
    })

    print(f"Final dataset: {len(combined)} rows from {len(all_rows)} patients")
    print(f"Positive label rate: {combined['label'].mean():.3%}")

    combined.to_csv(OUTPUT_PATH, index=False)
    print(f"Wrote {OUTPUT_PATH}")


if __name__ == "__main__":
    load_and_process()
