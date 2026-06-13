"""
Crossing snapshots — proof images of counted line crossings.

The edge writes annotated JPEG crops to the shared /captures volume and emits
the relative path on the crossing MQTT event; the consumer persists a row here.
This router lists them (newest first, filterable) for the gallery, and deletes
them (DB row + the image file on disk). Images are served as static files under
/captures (see main.py).
"""

import os
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import CrossingSnapshot
from schemas import SnapshotOut

router = APIRouter()

CAPTURE_DIR = Path(os.environ.get("NM_CAPTURE_DIR", "/captures"))


def _unlink(image_path: str) -> None:
    """Best-effort delete of a snapshot file; ignores anything outside the dir."""
    if not image_path:
        return
    target = (CAPTURE_DIR / image_path).resolve()
    try:
        if CAPTURE_DIR.resolve() in target.parents and target.exists():
            target.unlink()
    except OSError:
        pass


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


@router.delete("/snapshots/{snapshot_id}")
async def delete_snapshot(snapshot_id: int, db: AsyncSession = Depends(get_session)):
    """Delete a single snapshot — its DB row and the image file."""
    snap = await db.get(CrossingSnapshot, snapshot_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    _unlink(snap.image_path)
    await db.delete(snap)
    await db.commit()
    return {"deleted": 1}


@router.delete("/snapshots")
async def clear_snapshots(
    stream_id: Optional[str] = None,
    obj_class: Optional[str] = None,
    direction: Optional[str] = None,
    before: Optional[datetime] = None,
    db: AsyncSession = Depends(get_session),
):
    """Delete snapshot rows AND their image files, filtered by camera/class/direction/time."""
    sel = select(CrossingSnapshot)
    conditions = []
    if stream_id:
        conditions.append(CrossingSnapshot.stream_id == stream_id)
    if obj_class:
        conditions.append(CrossingSnapshot.obj_class == obj_class)
    if direction:
        conditions.append(CrossingSnapshot.direction == direction)
    if before:
        conditions.append(CrossingSnapshot.event_time <= before)
    for c in conditions:
        sel = sel.where(c)

    rows = (await db.execute(sel)).scalars().all()
    for r in rows:
        _unlink(r.image_path)

    stmt = delete(CrossingSnapshot)
    for c in conditions:
        stmt = stmt.where(c)
    result = await db.execute(stmt)
    await db.commit()
    return {"deleted": result.rowcount or len(rows)}
