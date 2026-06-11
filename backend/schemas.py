from datetime import datetime
from typing import Any, List, Optional
from pydantic import BaseModel, ConfigDict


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
    confidence: Optional[float] = None


class ZoneCountCreate(BaseModel):
    stream_id: str
    zone_id:   str
    count:     int = 1
    direction: Optional[str] = None


# ── Outbound (API responses) ──────────────────────────────────────────────────

class HourlyTraffic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    hour:    datetime
    entries: int
    exits:   int


class DemographicSummary(BaseModel):
    gender:     dict[str, int]
    age_groups: dict[str, int]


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


# ── WebSocket broadcast envelope ─────────────────────────────────────────────

class WSMessage(BaseModel):
    type:    str   # "analytics" | "crossing" | "heatmap"
    data:    Any
