from datetime import datetime
from typing import List
from sqlalchemy import BigInteger, Boolean, Float, ForeignKey, Integer, String, Text, DateTime, UniqueConstraint, func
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
    confidence: Mapped[float | None] = mapped_column(Float)


class ZoneCount(Base):
    __tablename__ = "zone_counts"

    id:          Mapped[int]      = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    stream_id:   Mapped[str]      = mapped_column(String(64), nullable=False)
    zone_id:     Mapped[str]      = mapped_column(String(64), nullable=False)
    count:       Mapped[int]      = mapped_column(Integer, default=0)
    direction:   Mapped[str | None] = mapped_column(String(8))   # in|out
    obj_class:   Mapped[str | None] = mapped_column(String(16))  # person|car|motorcycle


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
