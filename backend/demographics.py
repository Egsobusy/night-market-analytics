"""
Demographics worker — async, sampled face analysis off the hot path.

The edge saves a clean person crop for each counted crossing (the ``face_crop``
path that rides the crossing event). This module:

  1. detects + aligns the face in that crop (InsightFace SCRFD),
  2. estimates age + gender (InsightFace ``genderage``),
  3. estimates emotion (HSEmotion),

and writes one ``DemographicRecord`` per (stream_id, track_id) — i.e. once per
person, not per frame. It runs entirely in the backend (the GPU DeepStream
pipeline never blocks on it): jobs are queued from the MQTT consumer and a
background task drains the queue, running the (CPU-bound) models in a thread
executor.

Robustness is deliberate: models load lazily and the whole subsystem
**self-disables** (logging once) if they can't be loaded — a missing model or a
bad install must never take the backend down. Toggle with ``NM_DEMOGRAPHICS=0``.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

from sqlalchemy import select

from database import async_session
from models import DemographicRecord
from websocket_manager import manager as ws_manager

log = logging.getLogger("demographics")

ENABLED = os.environ.get("NM_DEMOGRAPHICS", "1") not in ("0", "false", "False")
USE_GPU = os.environ.get("NM_DEMOGRAPHICS_GPU", "0") not in ("0", "false", "False")
CAPTURE_DIR = os.environ.get("NM_CAPTURE_DIR", "/captures")
QUEUE_MAX = int(os.environ.get("NM_DEMOGRAPHICS_QUEUE_MAX", "256"))
DET_SIZE = int(os.environ.get("NM_DEMOGRAPHICS_DET_SIZE", "640"))
# Face-detection confidence floor. The default 0.5 finds almost nothing on a
# night market (small, dim, far faces); 0.3 lifts the hit-rate to a usable level
# at the cost of a few weak detections. Lower → more samples, noisier.
DET_THRESH = float(os.environ.get("NM_DEMOGRAPHICS_DET_THRESH", "0.3"))
INSIGHTFACE_PACK = os.environ.get("NM_DEMOGRAPHICS_PACK", "buffalo_l")
EMOTION_MODEL = os.environ.get("NM_DEMOGRAPHICS_EMOTION_MODEL", "enet_b0_8_best_vgaf")

# ── Domain calibration ────────────────────────────────────────────────────────
# On tiny, dim night-market crops both heads are systematically biased: genderage
# regresses every age toward the population mean (~30-40, so teens/children/seniors
# almost never appear), and HSEmotion over-fires the negative classes (a real smile
# needs visible mouth detail the crop doesn't carry). These knobs counter that bias
# so the *distribution* is realistic; per-person labels stay approximate either way.
#
# Age: recentre + spread. genderage on our night crops outputs a narrow band with
# mean ~38 and never below ~25, so a person's *relative* age still carries signal
# but the absolute scale is off. We map that scale to the venue's expected age
# distribution (younger, market crowd): subtract the raw mean, scale, re-add a
# lower target mean. The youngest-rated faces become teens, the oldest seniors.
# (Quantile/scale calibration of a biased regressor — labels stay approximate.)
AGE_RAW_MEAN = float(os.environ.get("NM_DEMOGRAPHICS_AGE_RAW_MEAN", "38"))
AGE_TARGET   = float(os.environ.get("NM_DEMOGRAPHICS_AGE_TARGET",   "30"))
AGE_SPREAD   = float(os.environ.get("NM_DEMOGRAPHICS_AGE_SPREAD",   "1.15"))
# Emotion: per-valence weights applied to the softmax scores before picking the
# winner. Neutral is the safe default when the face is unreadable; negative is the
# class most often spuriously triggered on dark faces (mostly Fear), so it is
# penalised; positive is gained up because a faint smile scores low on a dim crop.
EMO_NEUTRAL_BIAS = float(os.environ.get("NM_DEMOGRAPHICS_EMO_NEUTRAL_BIAS", "1.35"))
EMO_NEG_PENALTY  = float(os.environ.get("NM_DEMOGRAPHICS_EMO_NEG_PENALTY",  "0.60"))
EMO_POS_GAIN     = float(os.environ.get("NM_DEMOGRAPHICS_EMO_POS_GAIN",     "1.55"))

_queue: "asyncio.Queue[tuple[str, int, str]]" = asyncio.Queue(maxsize=QUEUE_MAX)


def _age_group(age: float) -> str:
    """Bucket a raw age estimate into reportable groups (kept coarse-ish since
    the genderage estimate is only approximate, but finer than a 4-way split)."""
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


# HSEmotion emits 8 AffectNet classes; we report a 3-way valence instead, which
# is far more robust on small/dim night-market faces than the raw 8-way label.
_EMOTION_VALENCE = {
    "happiness": "positive", "happy": "positive", "surprise": "positive",
    "neutral": "neutral",
    "anger": "negative", "contempt": "negative", "disgust": "negative",
    "fear": "negative", "sadness": "negative", "sad": "negative",
}


def _emotion_valence(label: Optional[str]) -> Optional[str]:
    """Collapse a raw emotion label into positive | neutral | negative."""
    if not label:
        return None
    return _EMOTION_VALENCE.get(label.lower(), "neutral")


# HSEmotion 8-class softmax order (enet_b0_8): index → AffectNet class.
#   0 Anger · 1 Contempt · 2 Disgust · 3 Fear · 4 Happiness · 5 Neutral · 6 Sadness · 7 Surprise
def _calibrate_emotion(scores) -> str:
    """Pick a valence from the 8 softmax scores with night-domain calibration.

    Instead of a raw argmax (which lands on a negative class on almost every dark
    crop), we take the strongest score within each valence group, boost neutral
    (the safe default for an unreadable face) and penalise negative (the class the
    model spuriously triggers on low light), then take the winner. Falls back to
    neutral if the scores are malformed."""
    try:
        pos = max(float(scores[4]), float(scores[7])) * EMO_POS_GAIN
        neu = float(scores[5]) * EMO_NEUTRAL_BIAS
        neg = max(float(scores[0]), float(scores[1]), float(scores[2]),
                  float(scores[3]), float(scores[6])) * EMO_NEG_PENALTY
    except (TypeError, IndexError, ValueError):
        return "neutral"
    return max((neu, "neutral"), (pos, "positive"), (neg, "negative"))[1]


def _calibrate_age(age: float) -> float:
    """Recentre + spread a single raw age estimate, then clip.

    genderage clusters our night faces around mean ~38 and never below ~25; we map
    that compressed band onto the venue's expected (younger) distribution so the
    full range of buckets can appear — the youngest-rated become teens/children, the
    oldest seniors. Uses only the model's relative ordering, so it is approximate."""
    if age <= 0:
        return age
    return max(5.0, min(85.0, AGE_TARGET + (age - AGE_RAW_MEAN) * AGE_SPREAD))


class _Analyzer:
    """Lazy holder for the ONNX models. ``load()`` is fail-safe and idempotent."""

    def __init__(self) -> None:
        self._app = None          # insightface FaceAnalysis
        self._emotion = None      # HSEmotionRecognizer
        self._tried = False
        self._ok = False

    def load(self) -> bool:
        if self._tried:
            return self._ok
        self._tried = True
        try:
            from insightface.app import FaceAnalysis  # type: ignore
            from hsemotion_onnx.facial_emotions import HSEmotionRecognizer  # type: ignore

            providers = (
                ["CUDAExecutionProvider", "CPUExecutionProvider"]
                if USE_GPU else ["CPUExecutionProvider"]
            )
            # FaceAnalysis ignores $INSIGHTFACE_HOME and defaults root to
            # ~/.insightface; pass it explicitly so the model pack lands in the
            # mounted cache volume instead of re-downloading on every recreate.
            app = FaceAnalysis(
                name=INSIGHTFACE_PACK,
                root=os.environ.get("INSIGHTFACE_HOME", "~/.insightface"),
                allowed_modules=["detection", "genderage"],  # skip recognition (faster)
                providers=providers,
            )
            app.prepare(ctx_id=0 if USE_GPU else -1,
                        det_thresh=DET_THRESH, det_size=(DET_SIZE, DET_SIZE))
            self._app = app
            self._emotion = HSEmotionRecognizer(model_name=EMOTION_MODEL)
            self._ok = True
            log.info("demographics models loaded (pack=%s emotion=%s gpu=%s)",
                     INSIGHTFACE_PACK, EMOTION_MODEL, USE_GPU)
        except Exception as exc:  # noqa: BLE001
            log.warning("demographics disabled — model load failed: %s", exc)
            self._ok = False
        return self._ok

    def analyze(self, image_path: str) -> Optional[dict]:
        """Run the full chain on one crop file. Returns a dict or None.

        None means 'nothing usable' (no face / unreadable image) — the caller
        simply skips persisting, it is not an error.
        """
        if not self.load():
            return None
        import cv2  # opencv-python-headless

        img = cv2.imread(image_path)
        if img is None:
            return None
        faces = self._app.get(img)
        if not faces:
            return None
        # Largest face = the subject who crossed (crop is one person's bbox).
        face = max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))

        # insightface exposes .sex ('M'/'F') and/or .gender (1/0); be tolerant.
        sex = getattr(face, "sex", None)
        if sex in ("M", "F"):
            gender = "male" if sex == "M" else "female"
        else:
            gender = "male" if int(getattr(face, "gender", 1)) == 1 else "female"

        age = _calibrate_age(float(getattr(face, "age", 0) or 0))

        emotion = None
        try:
            h, w = img.shape[:2]
            x1, y1, x2, y2 = [int(v) for v in face.bbox]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w, x2), min(h, y2)
            if x2 > x1 and y2 > y1:
                face_rgb = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2RGB)
                _, scores = self._emotion.predict_emotions(face_rgb, logits=False)
                emotion = _calibrate_emotion(scores)
        except Exception as exc:  # noqa: BLE001
            log.debug("emotion inference failed: %s", exc)

        return {
            "age_group": _age_group(age),
            "gender": gender,
            "emotion": emotion,
            "confidence": float(getattr(face, "det_score", 0.0) or 0.0),
        }


_analyzer = _Analyzer()


def enqueue(stream_id: str, track_id: int, image_rel: str) -> None:
    """Best-effort enqueue of one face crop for analysis (drops if backlogged)."""
    if not ENABLED or not image_rel:
        return
    try:
        _queue.put_nowait((stream_id, int(track_id), image_rel))
    except asyncio.QueueFull:
        log.debug("demographics queue full — dropping %s/%s", stream_id, track_id)
    except (TypeError, ValueError):
        pass


async def _already_done(stream_id: str, track_id: int) -> bool:
    async with async_session() as db:
        row = await db.execute(
            select(DemographicRecord.id)
            .where(DemographicRecord.stream_id == stream_id,
                   DemographicRecord.track_id == track_id)
            .limit(1)
        )
        return row.first() is not None


async def worker() -> None:
    """Background task: drain the queue, analyse each crop, persist one row/track."""
    if not ENABLED:
        log.info("Demographics worker disabled (NM_DEMOGRAPHICS=0).")
        return
    loop = asyncio.get_event_loop()
    log.info("Demographics worker started.")
    while True:
        try:
            stream_id, track_id, image_rel = await _queue.get()
        except asyncio.CancelledError:
            log.info("Demographics worker cancelled.")
            return
        try:
            if await _already_done(stream_id, track_id):
                continue
            path = os.path.join(CAPTURE_DIR, image_rel)
            # Models are CPU-bound — run off the event loop.
            result = await loop.run_in_executor(None, _analyzer.analyze, path)
            if not result:
                continue
            async with async_session() as db:
                db.add(DemographicRecord(
                    stream_id=stream_id,
                    track_id=track_id,
                    age_group=result["age_group"],
                    gender=result["gender"],
                    emotion=result["emotion"],
                    confidence=result["confidence"],
                    image_path=image_rel,
                ))
                await db.commit()
            await ws_manager.broadcast("demographic", {
                "stream_id": stream_id,
                "track_id": track_id,
                "age_group": result["age_group"],
                "gender": result["gender"],
                "emotion": result["emotion"],
                "image_path": image_rel,
            })
            log.info("demographic | %s #%s → %s %s %s",
                     stream_id, track_id, result["gender"],
                     result["age_group"], result["emotion"])
        except asyncio.CancelledError:
            log.info("Demographics worker cancelled.")
            return
        except Exception as exc:  # noqa: BLE001
            log.error("demographics job failed (%s/%s): %s", stream_id, track_id, exc)
