"""
Weather API — current weather and the recorded interval history.

Records are written automatically by the Open-Meteo poller (backend/weather.py).
The current weather is the single row with end_time IS NULL.
"""

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import WeatherRecord
from schemas import WeatherOut

router = APIRouter()


@router.get("/weather/current", response_model=Optional[WeatherOut])
async def current_weather(db: AsyncSession = Depends(get_session)):
    """The open interval (end_time IS NULL), or null if nothing recorded yet."""
    row = (
        await db.execute(
            select(WeatherRecord)
            .where(WeatherRecord.end_time.is_(None))
            .order_by(WeatherRecord.start_time.desc())
        )
    ).scalars().first()
    return row


@router.get("/weather/history", response_model=List[WeatherOut])
async def weather_history(
    hours: int = 168,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    limit: int = 200,
    db: AsyncSession = Depends(get_session),
):
    """Recorded weather intervals, most recent first."""
    stmt = select(WeatherRecord)
    if start is None and end is None:
        start = datetime.now(timezone.utc) - timedelta(hours=hours)
    if start is not None:
        stmt = stmt.where(WeatherRecord.start_time >= start)
    if end is not None:
        stmt = stmt.where(WeatherRecord.start_time <= end)
    stmt = stmt.order_by(WeatherRecord.start_time.desc()).limit(limit)
    return (await db.execute(stmt)).scalars().all()
