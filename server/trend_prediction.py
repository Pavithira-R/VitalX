"""
trend_prediction.py — projects NEWS2 forward 2h and 6h from the recent
trajectory of a patient's vitals, rather than just scoring the current
reading in isolation.

HONEST FRAMING: this is a linear extrapolation over the last N
readings, not a trained temporal/sequence model (an LSTM trained on
labeled deterioration windows, as in the original architecture doc's
ML pipeline plan, would be the real next step -- see ml/train_lstm.py
stub). What this DOES give you, legitimately: the same core idea
behind real clinical early-warning research -- that the *rate of
change* of vitals matters, not just their current value -- implemented
simply enough to be verifiable and explainable, which matters for a
demo where you need to be able to explain exactly what the system did
and why.

Method: for each vital, fit a straight line (least-squares) against
the last N readings' timestamps, extrapolate to +2h and +6h, clip to
physiologically plausible bounds, then run the projected vitals
through the same real news2.calculate_news2() used for the current
score -- so "projected NEWS2" is directly comparable to "current
NEWS2", not a different scale.

IMPORTANT CALIBRATION NOTE: a slope fit across a very SHORT real time
span (e.g. this demo's simulator, which publishes readings every 3
real seconds for demo speed) gets catastrophically amplified when
extrapolated 2-6 real HOURS ahead -- tiny noise over 15 seconds of
data implies an absurd rate-of-change once multiplied out to hours.
This is why MIN_SPAN_MINUTES_FOR_TREND exists alongside
MIN_READINGS_FOR_TREND: reading COUNT alone isn't enough to trust an
hours-ahead extrapolation, the readings also need to span enough real
time. Discovered and fixed after testing surfaced a 'stable' demo
patient incorrectly showing a worsening trend early in a run.
"""

from datetime import datetime
import numpy as np

import news2

MIN_READINGS_FOR_TREND = 3  # can't fit a meaningful trend on fewer than this
MIN_SPAN_MINUTES_FOR_TREND = 3.0
MAX_READINGS_CONSIDERED = 80  # ~4 minutes of real span at this demo's ~3s sampling interval

# Standard statistical guideline: don't extrapolate far beyond your
# observed data range. Fixed 120min/360min horizons sound clinically
# meaningful, but if the actual OBSERVED span is only a few minutes,
# projecting 90x beyond it just amplifies noise into a false alarm
# (this is exactly the bug that showed up during testing: genuinely
# stable patients were flagged "worsening" because a 4-minute window
# was being extrapolated a full 6 hours out). Capping the projection
# to a bounded multiple of the observed span keeps the extrapolation
# statistically defensible regardless of how much history exists yet.
MAX_EXTRAPOLATION_RATIO = 3

# Physiologically plausible clip ranges -- prevents a short, noisy
# trend from extrapolating to an absurd projected value (e.g. HR of
# 400) which would make the projected NEWS2 meaningless.
CLIP_RANGES = {
    "heart_rate": (20, 220),
    "spo2": (50, 100),
    "resp_rate": (4, 60),
    "temperature": (30, 42),
    "systolic_bp": (40, 250),
}


def _fit_and_project(timestamps_minutes, values, project_minutes_ahead):
    """Least-squares line fit, returns the projected value at the given offset."""
    if len(values) < 2:
        return values[-1] if values else None
    slope, intercept = np.polyfit(timestamps_minutes, values, 1)
    last_t = timestamps_minutes[-1]
    return slope * (last_t + project_minutes_ahead) + intercept


def _clip(field, value):
    if value is None:
        return None
    low, high = CLIP_RANGES[field]
    return max(low, min(high, value))


def project_deterioration(vitals_history):
    """
    vitals_history: list of dicts (as returned by database.get_vitals_history),
    ordered NEWEST FIRST (matches the DB query's ORDER BY timestamp DESC).
    Must include 'timestamp', 'heart_rate', 'spo2', 'resp_rate',
    'temperature', 'systolic_bp'.

    Returns None if there isn't enough history yet for a meaningful trend.
    """
    usable = [
        r for r in vitals_history
        if r.get("heart_rate") is not None and r.get("spo2") is not None
    ][:MAX_READINGS_CONSIDERED]

    if len(usable) < MIN_READINGS_FOR_TREND:
        return None

    chron = list(reversed(usable))  # oldest-first for the fit
    t0 = datetime.fromisoformat(chron[0]["timestamp"])
    minutes = [
        (datetime.fromisoformat(r["timestamp"]) - t0).total_seconds() / 60.0
        for r in chron
    ]

    span_minutes = minutes[-1] - minutes[0]
    if span_minutes < MIN_SPAN_MINUTES_FOR_TREND:
        # Not enough REAL TIME elapsed to trust an hours-ahead
        # extrapolation, regardless of how many readings we have --
        # see the module docstring's calibration note.
        return None

    fields = ["heart_rate", "spo2", "resp_rate", "temperature", "systolic_bp"]

    # The actual horizon we project to is capped at MAX_EXTRAPOLATION_RATIO
    # times what we've actually observed -- NOT a fixed 120/360 minutes
    # regardless of how little data exists. With more real history (span_minutes
    # growing over a patient's stay), these converge toward the full 2h/6h.
    horizon_2h_minutes = min(120, MAX_EXTRAPOLATION_RATIO * span_minutes)
    horizon_6h_minutes = min(360, MAX_EXTRAPOLATION_RATIO * span_minutes)

    projections = {"2h": {}, "6h": {}}
    for horizon_label, horizon_minutes in (("2h", horizon_2h_minutes), ("6h", horizon_6h_minutes)):
        for field in fields:
            values = [r.get(field) for r in chron]
            if any(v is None for v in values):
                projections[horizon_label][field] = None
                continue
            projected = _fit_and_project(minutes, values, horizon_minutes)
            projections[horizon_label][field] = _clip(field, projected)

    def score_projection(horizon_label):
        p = projections[horizon_label]
        vitals_input = news2.VitalsInput(
            respiration_rate=p["resp_rate"], spo2=p["spo2"], systolic_bp=p["systolic_bp"],
            heart_rate=p["heart_rate"], temperature=p["temperature"],
        )
        return news2.calculate_news2(vitals_input).total_score

    current_score = news2.calculate_news2(news2.VitalsInput(
        respiration_rate=chron[-1].get("resp_rate"), spo2=chron[-1].get("spo2"),
        systolic_bp=chron[-1].get("systolic_bp"), heart_rate=chron[-1].get("heart_rate"),
        temperature=chron[-1].get("temperature"),
    )).total_score

    projected_2h = score_projection("2h")
    projected_6h = score_projection("6h")

    if projected_6h > current_score + 1:
        direction = "worsening"
    elif projected_6h < current_score - 1:
        direction = "improving"
    else:
        direction = "stable"

    return {
        "trend_projected_news2_2h": projected_2h,
        "trend_projected_news2_6h": projected_6h,
        "trend_direction": direction,
        "current_news2": current_score,
        "observed_span_minutes": round(span_minutes, 1),
        "actual_horizon_2h_minutes": round(horizon_2h_minutes, 1),
        "actual_horizon_6h_minutes": round(horizon_6h_minutes, 1),
        # Early-warning signal: projection crosses the clinical high-risk
        # threshold before the current reading does -- this is the
        # actual "catch it before NEWS2 does" value proposition.
        "early_warning": projected_2h >= 7 and current_score < 7,
    }
