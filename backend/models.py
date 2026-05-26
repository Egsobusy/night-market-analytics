from datetime import datetime
from sqlalchemy import BigInteger, Float, Integer, String, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column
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
