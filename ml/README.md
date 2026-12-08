# ML Pipeline — Deterioration Risk Model

Trains the model that `server/ml_inference.py` loads. Runs completely
offline/separately from the server — you train once, export a file,
the server picks it up automatically on next restart.

## 1. Get the data (manual download required)

Dataset: **PhysioNet/Computing in Cardiology Challenge 2019 — Early
Prediction of Sepsis from Clinical Data**. Public, no credentialing
needed (unlike full MIMIC-III).

1. Go to: https://physionet.org/content/challenge-2019/1.0.0/
2. Download the training data (two ZIPs: `training_setA.zip` and
   `training_setB.zip`, or use the "Download the ZIP file" link for
   everything at once).
3. Extract into this folder so you have:
   ```
   ml/data/training_setA/*.psv
   ml/data/training_setB/*.psv
   ```
   (thousands of small pipe-separated files, one per patient)

Each `.psv` file has one row per ICU-hour with columns including
`HR`, `O2Sat`, `Temp`, `SBP`, `MAP`, `DBP`, `Resp`, and a `SepsisLabel`
column (1 if sepsis within the next 6 hours, 0 otherwise).

## 2. Run the pipeline

```bash
cd ml
pip install -r requirements.txt
python data_prep.py      # reads data/training_set{A,B}, writes processed_data.csv
python train_model.py    # trains, writes trained_model.joblib (used by the server)
python evaluate.py        # prints AUROC vs. a NEWS2 baseline on held-out data
```

After `train_model.py` succeeds, restart the server
(`uvicorn main:app ...`) — `ml_inference.py` will detect
`trained_model.joblib` automatically and switch from the heuristic
fallback to the real model, logging this at startup.

## 3. What model this trains, and why

Starts with **Random Forest / XGBoost on a handful of vitals** rather
than an LSTM. This is a deliberate choice for competition timelines:
multiple published studies get strong results (AUROC 0.85+) with
tree-based models on exactly this kind of vitals data, and they train
in minutes rather than requiring careful LSTM tuning. If time allows,
an LSTM on a sliding time window is a natural next step (see
`train_lstm.py` stub) — treat it as a stretch goal, not the critical
path.

## 4. Feature order — MUST match `server/ml_inference.py`

`ml_inference.py`'s `predict_risk()` builds its feature vector in this
exact order:

```
[heart_rate, spo2, resp_rate, temperature, systolic_bp]
```

`train_model.py` builds features in the same order deliberately —
if you change one, change the other.
