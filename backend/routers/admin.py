"""
Data administration — selective erasure of analytics data.

DELETE /api/data lets an operator wipe tracking/zone/demographic rows,
optionally restricted by time window and/or camera (stream_id).  Camera
configuration (cameras / camera_lines) is never touched here.
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import DemographicRecord, TrackingEvent, ZoneCount

router = APIRouter()

# target name -> (model, timestamp column name)
_TARGETS = {
    "tracking":     (TrackingEvent,     "event_time"),
    "zones":        (ZoneCount,         "recorded_at"),
    "demographics": (DemographicRecord, "event_time"),
}


@router.delete("/data")
async def erase_data(
    target: str = Query("all", description="all | tracking | zones | demographics"),
    start: Optional[datetime] = Query(None, description="Delete rows at/after this time"),
    end: Optional[datetime] = Query(None, description="Delete rows at/before this time"),
    stream_id: Optional[str] = Query(None, description="Restrict to one camera"),
    weather: Optional[str] = Query(None, description="Restrict to rows recorded during this weather type"),
    db: AsyncSession = Depends(get_session),
):
    """Erase analytics rows matching the filters. Returns deleted counts per table."""
    if target != "all" and target not in _TARGETS:
        raise HTTPException(status_code=422, detail=f"Unknown target '{target}'")

    # Naive datetimes silently match nothing against timestamptz columns —
    # treat them as UTC so ?end=2026-06-12T18:00:00 behaves as expected.
    if start is not None and start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end is not None and end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)

    selected = _TARGETS if target == "all" else {target: _TARGETS[target]}
    deleted: dict[str, int] = {}

    for name, (model, ts_col_name) in selected.items():
        stmt = delete(model)
        ts_col = getattr(model, ts_col_name)
        if start is not None:
            stmt = stmt.where(ts_col >= start)
        if end is not None:
            stmt = stmt.where(ts_col <= end)
        if stream_id:
            stmt = stmt.where(model.stream_id == stream_id)
        if weather:
            tbl = model.__tablename__
            stmt = stmt.where(text(
                f"EXISTS (SELECT 1 FROM weather_records wr WHERE wr.weather_type = :weather "
                f"AND {tbl}.{ts_col_name} >= wr.start_time "
                f"AND (wr.end_time IS NULL OR {tbl}.{ts_col_name} < wr.end_time))"
            ).bindparams(weather=weather))
        result = await db.execute(stmt)
        deleted[name] = result.rowcount or 0

    await db.commit()
    return {"deleted": deleted, "filters": {
        "target": target,
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "stream_id": stream_id,
        "weather": weather,
    }}
