"""
Crossing snapshots — proof images of counted line crossings.

The edge writes annotated JPEG crops to the shared /captures volume and emits
the relative path on the crossing MQTT event; the consumer persists a row here.
This router lists them (newest first, filterable) for the gallery; the images
themselves are served as static files under /captures (see main.py).
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import CrossingSnapshot
from schemas import SnapshotOut

router = APIRouter()


@router.get("/snapshots", response_model=List[SnapshotOut])
async def list_snapshots(
    stream_id: Optional[str] = None,
    obj_class: Optional[str] = None,
    direction: Optional[str] = None,
    limit: int = Query(120, le=500),
    db: AsyncSession = Depends(get_session),
):
    """Newest crossing snapshots, optionally filtered by camera / class / direction."""
    stmt = select(CrossingSnapshot).order_by(CrossingSnapshot.event_time.desc())
    if stream_id:
        stmt = stmt.where(CrossingSnapshot.stream_id == stream_id)
    if obj_class:
        stmt = stmt.where(CrossingSnapshot.obj_class == obj_class)
    if direction:
        stmt = stmt.where(CrossingSnapshot.direction == direction)
    stmt = stmt.limit(limit)
    result = await db.execute(stmt)
    return result.scalars().all()


@router.delete("/snapshots")
async def clear_snapshots(
    stream_id: Optional[str] = None,
    before: Optional[datetime] = None,
    db: AsyncSession = Depends(get_session),
):
    """Delete snapshot rows (image files are pruned by the edge ring-buffer)."""
    stmt = delete(CrossingSnapshot)
    if stream_id:
        stmt = stmt.where(CrossingSnapshot.stream_id == stream_id)
    if before:
        stmt = stmt.where(CrossingSnapshot.event_time <= before)
    result = await db.execute(stmt)
    await db.commit()
    return {"deleted": result.rowcount or 0}
