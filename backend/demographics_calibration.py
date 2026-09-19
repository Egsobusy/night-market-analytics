"""Pure demographics calibration math — no I/O, unit-tested."""

from __future__ import annotations

import os
from typing import Optional, Sequence

AGE_RAW_MEAN = float(os.environ.get("NM_DEMOGRAPHICS_AGE_RAW_MEAN", "38"))
AGE_TARGET   = float(os.environ.get("NM_DEMOGRAPHICS_AGE_TARGET",   "30"))
AGE_SPREAD   = float(os.environ.get("NM_DEMOGRAPHICS_AGE_SPREAD",   "1.15"))
EMO_NEUTRAL_BIAS = float(os.environ.get("NM_DEMOGRAPHICS_EMO_NEUTRAL_BIAS", "1.35"))
EMO_NEG_PENALTY  = float(os.environ.get("NM_DEMOGRAPHICS_EMO_NEG_PENALTY",  "0.60"))
EMO_POS_GAIN     = float(os.environ.get("NM_DEMOGRAPHICS_EMO_POS_GAIN",     "1.55"))


def age_group(age: float) -> str:
    """Bucket a raw age estimate into reportable groups."""
    if age < 13:
        return "child"          # 0–12
    if age < 20:
        return "teen"           # 13–19
    if age < 30:
        return "young-adult"    # 20–29
    if age < 45:
        return "adult"          # 30–44
    if age < 60:
        return "middle-aged"    # 45–59
    return "senior"             # 60+


def calibrate_age(age: float) -> float:
    """Recentre + spread a raw age estimate onto the expected distribution, then clip."""
    if age <= 0:
        return age
    return max(5.0, min(85.0, AGE_TARGET + (age - AGE_RAW_MEAN) * AGE_SPREAD))


# HSEmotion 8-class softmax order (enet_b0_8): index → AffectNet class.
#   0 Anger · 1 Contempt · 2 Disgust · 3 Fear · 4 Happiness · 5 Neutral · 6 Sadness · 7 Surprise
def calibrate_emotion(scores: Sequence[float]) -> str:
    """Pick a valence from the 8 softmax scores, weighted (not argmax) to counter
    the model's negative-class bias on dark crops."""
    try:
        pos = max(float(scores[4]), float(scores[7])) * EMO_POS_GAIN
        neu = float(scores[5]) * EMO_NEUTRAL_BIAS
        neg = max(float(scores[0]), float(scores[1]), float(scores[2]),
                  float(scores[3]), float(scores[6])) * EMO_NEG_PENALTY
    except (TypeError, IndexError, ValueError):
        return "neutral"
    return max((neu, "neutral"), (pos, "positive"), (neg, "negative"))[1]
