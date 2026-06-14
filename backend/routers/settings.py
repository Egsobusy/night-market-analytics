"""
Pipeline settings — detector model + per-class confidence thresholds.

A single row (id=1) the edge polls every few seconds. Thresholds are applied
live in the analytics probe; a model change triggers an automatic pipeline
reload on the edge (a TensorRT engine cannot be hot-swapped).
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import PipelineSettings
from schemas import SettingsOut, SettingsUpdate

router = APIRouter()


async def _get_or_create(db: AsyncSession) -> PipelineSettings:
    """Fetch the singleton row, lazily creating it (deployments predating init.sql)."""
    row = await db.get(PipelineSettings, 1)
    if row is None:
        row = PipelineSettings(id=1)
        db.add(row)
        await db.commit()
        await db.refresh(row)
    return row


@router.get("/settings", response_model=SettingsOut)
async def get_settings(db: AsyncSession = Depends(get_session)):
    return await _get_or_create(db)


@router.put("/settings", response_model=SettingsOut)
async def update_settings(body: SettingsUpdate, db: AsyncSession = Depends(get_session)):
    row = await _get_or_create(db)
    if body.model is not None:
        row.model = body.model
    if body.thr_person is not None:
        row.thr_person = body.thr_person
    if body.thr_car is not None:
        row.thr_car = body.thr_car
    if body.thr_motorcycle is not None:
        row.thr_motorcycle = body.thr_motorcycle
    row.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(row)
    return row
