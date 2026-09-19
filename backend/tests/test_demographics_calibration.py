import pytest

from demographics_calibration import age_group, calibrate_age, calibrate_emotion


# ── age_group ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("age,expected", [
    (0, "child"), (12, "child"),
    (13, "teen"), (19, "teen"),
    (20, "young-adult"), (29, "young-adult"),
    (30, "adult"), (44, "adult"),
    (45, "middle-aged"), (59, "middle-aged"),
    (60, "senior"), (100, "senior"),
])
def test_age_group_buckets(age, expected):
    assert age_group(age) == expected


# ── calibrate_age ─────────────────────────────────────────────────────────────

def test_calibrate_age_passthrough_for_nonpositive():
    assert calibrate_age(0) == 0
    assert calibrate_age(-5) == -5


def test_calibrate_age_recentres_raw_mean_to_target():
    # AGE_RAW_MEAN=38, AGE_TARGET=30 by default — the raw mean maps to the target.
    assert calibrate_age(38) == pytest.approx(30.0)


def test_calibrate_age_clips_to_range():
    assert calibrate_age(1000) == pytest.approx(85.0)
    assert calibrate_age(0.001) == pytest.approx(5.0)


def test_calibrate_age_preserves_relative_ordering():
    assert calibrate_age(20) < calibrate_age(38) < calibrate_age(60)


# ── calibrate_emotion ───────────────────────────────────────────────────────

def test_calibrate_emotion_picks_dominant_positive():
    scores = [0.0, 0.0, 0.0, 0.0, 0.9, 0.05, 0.0, 0.05]  # Happiness dominant
    assert calibrate_emotion(scores) == "positive"


def test_calibrate_emotion_picks_dominant_neutral():
    scores = [0.05, 0.0, 0.0, 0.05, 0.0, 0.9, 0.0, 0.0]  # Neutral dominant
    assert calibrate_emotion(scores) == "neutral"


def test_calibrate_emotion_negative_penalised_below_weak_neutral():
    scores = [0.5, 0.0, 0.0, 0.0, 0.0, 0.4, 0.0, 0.0]  # Anger 0.5 vs Neutral 0.4
    assert calibrate_emotion(scores) == "neutral"


def test_calibrate_emotion_falls_back_to_neutral_on_malformed_input():
    assert calibrate_emotion([]) == "neutral"
    assert calibrate_emotion(None) == "neutral"
    assert calibrate_emotion([0, 0, 0]) == "neutral"
