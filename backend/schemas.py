from datetime import datetime
from typing import Any, List, Optional
from pydantic import BaseModel, ConfigDict, field_validator


# ── Inbound (MQTT-parsed, written to DB) ─────────────────────────────────────

class TrackingEventCreate(BaseModel):
    stream_id:   str
    track_id:    int
    event_type:  str
    x:           Optional[float] = None
    y:           Optional[float] = None
    bbox_left:   Optional[float] = None
    bbox_top:    Optional[float] = None
    bbox_width:  Optional[float] = None
    bbox_height: Optional[float] = None


class DemographicCreate(BaseModel):
    stream_id:  str
    track_id:   int
    age_group:  Optional[str]   = None
    gender:     Optional[str]   = None
    emotion:    Optional[str]   = None
    confidence: Optional[float] = None
    image_path: Optional[str]   = None


class ZoneCountCreate(BaseModel):
    stream_id: str
    zone_id:   str
    count:     int = 1
    direction: Optional[str] = None
    obj_class: Optional[str] = None


# ── Outbound (API responses) ──────────────────────────────────────────────────

class HourlyTraffic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    hour:    datetime
    entries: int
    exits:   int


class DemographicSummary(BaseModel):
    gender:     dict[str, int]
    age_groups: dict[str, int]
    emotions:   dict[str, int] = {}
    total:      int = 0


class DemographicSample(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id:         int
    event_time: datetime
    stream_id:  str
    track_id:   int
    age_group:  Optional[str]
    gender:     Optional[str]
    emotion:    Optional[str]
    image_path: Optional[str]


class ZoneSummary(BaseModel):
    zone_id:   str
    direction: str
    total:     int


class DwellPoint(BaseModel):
    track_id:    int
    stream_id:   str
    age_group:   Optional[str]
    gender:      Optional[str]
    dwell_secs:  float


class SnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id:         int
    event_time: datetime
    stream_id:  str
    line_id:    str
    direction:  Optional[str]
    obj_class:  Optional[str]
    track_id:   Optional[int]
    image_path: str


# ── WebSocket broadcast envelope ─────────────────────────────────────────────

class WSMessage(BaseModel):
    type:    str   # "analytics" | "crossing" | "heatmap"
    data:    Any


# ── Camera management ─────────────────────────────────────────────────────────

class CameraLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id:      int
    line_id: str
    x1:      float
    y1:      float
    x2:      float
    y2:      float


class CameraLineIn(BaseModel):
    line_id: str
    x1:      float
    y1:      float
    x2:      float
    y2:      float

    @field_validator("x1", "y1", "x2", "y2")
    @classmethod
    def _coord_range(cls, v: float) -> float:
        if not (0.0 <= v <= 1.0):
            raise ValueError("coordinates must be in [0, 1]")
        return v


class CameraCreate(BaseModel):
    name:       str
    uri:        str
    enabled:    bool = True
    capture:    bool = True
    sort_order: int  = 0


class CameraUpdate(BaseModel):
    name:       Optional[str]  = None
    uri:        Optional[str]  = None
    enabled:    Optional[bool] = None
    capture:    Optional[bool] = None
    sort_order: Optional[int]  = None


class CameraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id:         int
    name:       str
    uri:        str
    type:       str
    enabled:    bool
    capture:    bool = True
    sort_order: int
    created_at: datetime
    lines:      List[CameraLineOut] = []


# ── Pipeline settings (model + per-class thresholds) ─────────────────────────

_MODELS = {"yolo26", "rtdetr"}


class SettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    model:          str
    thr_person:     float
    thr_car:        float
    thr_motorcycle: float
    updated_at:     datetime


class SettingsUpdate(BaseModel):
    model:          Optional[str]   = None
    thr_person:     Optional[float] = None
    thr_car:        Optional[float] = None
    thr_motorcycle: Optional[float] = None

    @field_validator("model")
    @classmethod
    def _known_model(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in _MODELS:
            raise ValueError(f"model must be one of {sorted(_MODELS)}")
        return v

    @field_validator("thr_person", "thr_car", "thr_motorcycle")
    @classmethod
    def _threshold_range(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and not (0.0 <= v <= 1.0):
            raise ValueError("threshold must be in [0, 1]")
        return v


# ── Weather ──────────────────────────────────────────────────────────────────

WEATHER_TYPES = ("Clear", "Cloudy", "Rain", "Storm")


class WeatherOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id:            int
    weather_type:  str
    start_time:    datetime
    end_time:      Optional[datetime]
    temperature_c: Optional[float]
    weather_code:  Optional[int]
    source:        str


# ── Heatmap (aggregated history) ─────────────────────────────────────────────

class HeatmapOut(BaseModel):
    rows:    int
    cols:    int
    grid:    List[List[float]]
    max:     float
    samples: int
