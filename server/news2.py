"""
news2.py — National Early Warning Score 2 (NEWS2) calculator.

This is the deterministic safety net, exactly as in the original
architecture doc: pure rule-based scoring, zero dependency on any ML
model. Every function here is a straight lookup against the official
NEWS2 scoring bands, so it's independently checkable against published
clinical reference tables.

Reference bands (standard NEWS2, Royal College of Physicians):
  Respiration rate (breaths/min)
  SpO2 Scale 1 (used here; Scale 2 is for COPD patients on target
    88-92% and is NOT implemented — flagged as a known simplification)
  Air or supplemental oxygen
  Systolic blood pressure (mmHg)
  Pulse (bpm)
  Consciousness (AVPU: Alert / Voice / Pain / Unresponsive)
  Temperature (°C)
"""

from dataclasses import dataclass
from typing import Optional


@dataclass
class VitalsInput:
    respiration_rate: Optional[float] = None   # breaths/min
    spo2: Optional[float] = None                # %
    on_supplemental_oxygen: bool = False
    systolic_bp: Optional[float] = None          # mmHg
    heart_rate: Optional[float] = None           # bpm
    consciousness_alert: bool = True             # True = "A" on AVPU, False = V/P/U
    temperature: Optional[float] = None          # °C


@dataclass
class News2Result:
    total_score: int
    risk_level: str          # "low", "low-medium", "medium", "high"
    single_param_3: bool     # True if any individual parameter scored 3
    component_scores: dict   # per-parameter breakdown, useful for the UI/debugging
    missing_params: list     # which inputs were None and therefore skipped


def _score_respiration_rate(rr: Optional[float]) -> int:
    if rr is None:
        return 0
    if rr <= 8:
        return 3
    if rr <= 11:
        return 1
    if rr <= 20:
        return 0
    if rr <= 24:
        return 2
    return 3  # >= 25


def _score_spo2(spo2: Optional[float]) -> int:
    # Scale 1 (standard patients, not COPD on target sats)
    if spo2 is None:
        return 0
    if spo2 <= 91:
        return 3
    if spo2 <= 93:
        return 2
    if spo2 <= 95:
        return 1
    return 0  # >= 96


def _score_oxygen(on_oxygen: bool) -> int:
    return 2 if on_oxygen else 0


def _score_systolic_bp(sbp: Optional[float]) -> int:
    if sbp is None:
        return 0
    if sbp <= 90:
        return 3
    if sbp <= 100:
        return 2
    if sbp <= 110:
        return 1
    if sbp <= 219:
        return 0
    return 3  # >= 220


def _score_heart_rate(hr: Optional[float]) -> int:
    if hr is None:
        return 0
    if hr <= 40:
        return 3
    if hr <= 50:
        return 1
    if hr <= 90:
        return 0
    if hr <= 110:
        return 1
    if hr <= 130:
        return 2
    return 3  # >= 131


def _score_consciousness(alert: bool) -> int:
    return 0 if alert else 3


def _score_temperature(temp: Optional[float]) -> int:
    if temp is None:
        return 0
    if temp <= 35.0:
        return 3
    if temp <= 36.0:
        return 1
    if temp <= 38.0:
        return 0
    if temp <= 39.0:
        return 1
    return 2  # >= 39.1


def calculate_news2(vitals: VitalsInput) -> News2Result:
    missing = []
    if vitals.respiration_rate is None:
        missing.append("respiration_rate")
    if vitals.spo2 is None:
        missing.append("spo2")
    if vitals.systolic_bp is None:
        missing.append("systolic_bp")
    if vitals.heart_rate is None:
        missing.append("heart_rate")
    if vitals.temperature is None:
        missing.append("temperature")

    scores = {
        "respiration_rate": _score_respiration_rate(vitals.respiration_rate),
        "spo2": _score_spo2(vitals.spo2),
        "oxygen": _score_oxygen(vitals.on_supplemental_oxygen),
        "systolic_bp": _score_systolic_bp(vitals.systolic_bp),
        "heart_rate": _score_heart_rate(vitals.heart_rate),
        "consciousness": _score_consciousness(vitals.consciousness_alert),
        "temperature": _score_temperature(vitals.temperature),
    }

    total = sum(scores.values())
    single_3 = any(s == 3 for s in scores.values())

    # Standard NEWS2 risk banding:
    #   0            -> low
    #   1-4          -> low-medium (unless a single param scored 3 -> medium)
    #   5-6          -> medium
    #   >=7          -> high
    if total == 0:
        risk = "low"
    elif single_3 and total < 5:
        risk = "medium"  # any single 3 escalates to at least medium, per NEWS2 guidance
    elif total <= 4:
        risk = "low-medium"
    elif total <= 6:
        risk = "medium"
    else:
        risk = "high"

    return News2Result(
        total_score=total,
        risk_level=risk,
        single_param_3=single_3,
        component_scores=scores,
        missing_params=missing,
    )


# ---------------------------------------------------------------------
# Self-test against known published NEWS2 worked examples. Run this file
# directly (`python news2.py`) to sanity-check the scoring logic itself,
# independent of any hardware, simulator, or server code.
# ---------------------------------------------------------------------
if __name__ == "__main__":
    # Case 1: a fully normal, healthy set of observations -> expect 0
    normal = VitalsInput(
        respiration_rate=16, spo2=98, on_supplemental_oxygen=False,
        systolic_bp=120, heart_rate=75, consciousness_alert=True, temperature=36.8,
    )
    result = calculate_news2(normal)
    print(f"Normal vitals -> total={result.total_score}, risk={result.risk_level}")
    assert result.total_score == 0, "Expected 0 for fully normal vitals"

    # Case 2: clearly critical -> expect high score, single_param_3 True
    critical = VitalsInput(
        respiration_rate=26, spo2=89, on_supplemental_oxygen=True,
        systolic_bp=85, heart_rate=135, consciousness_alert=False, temperature=34.5,
    )
    result = calculate_news2(critical)
    print(f"Critical vitals -> total={result.total_score}, risk={result.risk_level}")
    assert result.risk_level == "high", "Expected high risk for critical vitals"

    # Case 3: single deranged parameter (very low HR) should escalate to at
    # least medium risk even though other vitals are normal.
    single_deranged = VitalsInput(
        respiration_rate=16, spo2=98, on_supplemental_oxygen=False,
        systolic_bp=120, heart_rate=38, consciousness_alert=True, temperature=36.8,
    )
    result = calculate_news2(single_deranged)
    print(f"Single deranged param (low HR) -> total={result.total_score}, risk={result.risk_level}")
    assert result.risk_level in ("medium", "high"), "A single param=3 should escalate risk"

    print("All NEWS2 self-tests passed.")
