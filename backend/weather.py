"""
Weather recorder — polls Open-Meteo (free, no API key) and logs the current
weather as time intervals in ``weather_records``.

The current weather is the single row with ``end_time IS NULL``. When the
category changes we close that interval (end_time = now) and open a new one, so
any timestamped analytics can later be filtered by "which weather held then".
"""

import asyncio
import logging
import os
from datetime import datetime, timezone

import httpx
from sqlalchemy import select

from database import async_session
from models import WeatherRecord

log = logging.getLogger("weather")

LAT = float(os.environ.get("NM_WEATHER_LAT", "10.2270"))   # default: Phú Quốc
LON = float(os.environ.get("NM_WEATHER_LON", "103.9670"))
POLL_MIN = int(os.environ.get("NM_WEATHER_POLL_MIN", "10"))
API_URL = "https://api.open-meteo.com/v1/forecast"


def classify(code: int) -> str:
    """Map a WMO weather code → one of the 4 categories."""
    if code in (0, 1):
        return "Clear"
    if code in (2, 3, 45, 48):
        return "Cloudy"
    if code in (95, 96, 99):
        return "Storm"
    # 51–67 drizzle/rain, 71–77 snow, 80–86 showers → Rain
    if 51 <= code <= 86:
        return "Rain"
    return "Cloudy"  # safe default for any unmapped code


async def _fetch_current() -> tuple[str, float, int] | None:
    """Return (category, temperature_c, weather_code) or None on failure."""
    params = {
        "latitude": LAT,
        "longitude": LON,
        "current": "temperature_2m,weather_code",
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(API_URL, params=params)
            resp.raise_for_status()
            cur = resp.json()["current"]
        code = int(cur["weather_code"])
        return classify(code), float(cur["temperature_2m"]), code
    except Exception as exc:  # noqa: BLE001
        log.warning("Open-Meteo fetch failed: %s", exc)
        return None


async def _record(category: str, temp: float, code: int) -> None:
    async with async_session() as db:
        open_rec = (
            await db.execute(
                select(WeatherRecord)
                .where(WeatherRecord.end_time.is_(None))
                .order_by(WeatherRecord.start_time.desc())
            )
        ).scalars().first()

        if open_rec is None:
            db.add(WeatherRecord(weather_type=category, temperature_c=temp, weather_code=code))
            log.info("weather: opened %s (%.1f°C)", category, temp)
        elif open_rec.weather_type != category:
            open_rec.end_time = datetime.now(timezone.utc)
            db.add(WeatherRecord(weather_type=category, temperature_c=temp, weather_code=code))
            log.info("weather: %s → %s (%.1f°C)", open_rec.weather_type, category, temp)
        else:
            # Same category — keep the interval open, refresh the readings.
            open_rec.temperature_c = temp
            open_rec.weather_code = code
        await db.commit()


async def poll() -> None:
    """Background task: fetch + record weather every POLL_MIN minutes."""
    log.info("Weather poller started (%.4f,%.4f every %dm)", LAT, LON, POLL_MIN)
    while True:
        result = await _fetch_current()
        if result is not None:
            try:
                await _record(*result)
            except Exception as exc:  # noqa: BLE001
                log.error("weather record failed: %s", exc)
        try:
            await asyncio.sleep(POLL_MIN * 60)
        except asyncio.CancelledError:
            log.info("Weather poller cancelled.")
            return
