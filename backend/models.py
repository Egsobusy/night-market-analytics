from datetime import datetime
from typing import Any, List
from sqlalchemy import BigInteger, Boolean, Float, ForeignKey, Integer, String, Text, DateTime, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from database import Base


class TrackingEvent(Base):
    __tablename__ = "tracking_events"

    id:         Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    stream_id:  Mapped[str]      = mapped_column(String(64), nullable=False)
    track_id:   Mapped[int]      = mapped_column(BigInteger, nullable=False)
    event_type: Mapped[str]      = mapped_column(String(32), nullable=False)  # entry|exit|position
    x:          Mapped[float | None] = mapped_column(Float)
    y:          Mapped[float | None] = mapped_column(Float)
    bbox_left:  Mapped[float | None] = mapped_column(Float)
    bbox_top:   Mapped[float | None] = mapped_column(Float)
    bbox_width: Mapped[float | None] = mapped_column(Float)
    bbox_height:Mapped[float | None] = mapped_column(Float)


class DemographicRecord(Base):
    __tablename__ = "demographic_records"

    id:         Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    stream_id:  Mapped[str]      = mapped_column(String(64), nullable=False)
    track_id:   Mapped[int]      = mapped_column(BigInteger, nullable=False)
    age_group:  Mapped[str | None] = mapped_column(String(32))   # child|young-adult|adult|senior
    gender:     Mapped[str | None] = mapped_column(String(16))   # male|female
    emotion:    Mapped[str | None] = mapped_column(String(16))   # happy|neutral|sad|...
    confidence: Mapped[float | None] = mapped_column(Float)
    image_path: Mapped[str | None] = mapped_column(Text)         # face crop, relative to /captures
    # True only for rows from the demo backfill script; real worker output is False.
    synthetic: Mapped[bool]      = mapped_column(Boolean, default=False, server_default="false")


class ZoneCount(Base):
    __tablename__ = "zone_counts"

    id:          Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    stream_id:   Mapped[str]      = mapped_column(String(64), nullable=False)
    zone_id:     Mapped[str]      = mapped_column(String(64), nullable=False)
    count:       Mapped[int]      = mapped_column(Integer, default=0)
    direction:   Mapped[str | None] = mapped_column(String(8))   # in|out
    obj_class:   Mapped[str | None] = mapped_column(String(16))  # person|car|motorcycle
    # True only for rows inserted by the demo backfill script (scripts/backfill_demo_data.sql).
    # Genuine pipeline crossings are always False. Lets the synthetic demo data be
    # removed wholesale without touching real measurements.
    synthetic:   Mapped[bool]      = mapped_column(Boolean, default=False, server_default="false")


class CrossingSnapshot(Base):
    __tablename__ = "crossing_snapshots"

    id:         Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    stream_id:  Mapped[str]      = mapped_column(String(64), nullable=False)
    line_id:    Mapped[str]      = mapped_column(String(64), nullable=False)
    direction:  Mapped[str | None] = mapped_column(String(8))    # in|out
    obj_class:  Mapped[str | None] = mapped_column(String(16))   # person|car|motorcycle
    track_id:   Mapped[int | None] = mapped_column(BigInteger)
    image_path: Mapped[str]      = mapped_column(Text, nullable=False)  # relative to /captures


class Camera(Base):
    __tablename__ = "cameras"

    id:         Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name:       Mapped[str]      = mapped_column(String(64), unique=True, nullable=False)
    uri:        Mapped[str]      = mapped_column(Text, nullable=False)
    type:       Mapped[str]      = mapped_column(String(8), nullable=False, default="rtsp")
    enabled:    Mapped[bool]     = mapped_column(Boolean, nullable=False, default=True)
    capture:    Mapped[bool]     = mapped_column(Boolean, nullable=False, default=True)  # store proof snapshots
    sort_order: Mapped[int]      = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    lines:      Mapped[List["CameraLine"]] = relationship(
        "CameraLine", back_populates="camera", cascade="all, delete-orphan", lazy="selectin"
    )


class PipelineSettings(Base):
    """Singleton (id=1) edge configuration: detector model + per-class thresholds."""
    __tablename__ = "pipeline_settings"

    id:             Mapped[int]   = mapped_column(Integer, primary_key=True, default=1)
    model:          Mapped[str]   = mapped_column(String(16), nullable=False, default="yolo26")
    thr_person:     Mapped[float] = mapped_column(Float(53), nullable=False, default=0.45)
    thr_car:        Mapped[float] = mapped_column(Float(53), nullable=False, default=0.40)
    thr_motorcycle: Mapped[float] = mapped_column(Float(53), nullable=False, default=0.40)
    updated_at:     Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WeatherRecord(Base):
    """One interval a weather type held. end_time IS NULL = current (open)."""
    __tablename__ = "weather_records"

    id:            Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    weather_type:  Mapped[str]      = mapped_column(String(16), nullable=False)
    start_time:    Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    end_time:      Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    temperature_c: Mapped[float | None]    = mapped_column(Float(53))
    weather_code:  Mapped[int | None]      = mapped_column(Integer)
    source:        Mapped[str]      = mapped_column(String(8), nullable=False, default="api")
    created_at:    Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class HeatmapSnapshot(Base):
    """Per-camera per-minute summed density grid for the historical heatmap."""
    __tablename__ = "heatmap_snapshots"

    id:           Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    stream_id:    Mapped[str]      = mapped_column(String(64), nullable=False)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    rows:         Mapped[int]      = mapped_column(Integer, nullable=False)
    cols:         Mapped[int]      = mapped_column(Integer, nullable=False)
    grid:         Mapped[Any]      = mapped_column(JSONB, nullable=False)


class CameraLine(Base):
    __tablename__ = "camera_lines"
    __table_args__ = (UniqueConstraint("camera_id", "line_id"),)

    id:        Mapped[int]   = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    camera_id: Mapped[int]   = mapped_column(BigInteger, ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False)
    line_id:   Mapped[str]   = mapped_column(String(64), nullable=False)
    x1:        Mapped[float] = mapped_column(Float(53), nullable=False)
    y1:        Mapped[float] = mapped_column(Float(53), nullable=False)
    x2:        Mapped[float] = mapped_column(Float(53), nullable=False)
    y2:        Mapped[float] = mapped_column(Float(53), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    camera:    Mapped["Camera"] = relationship("Camera", back_populates="lines")
