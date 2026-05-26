from datetime import datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy import func, text
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import DemographicRecord, TrackingEvent, ZoneCount
from schemas import DemographicSummary, DwellPoint, HourlyTraffic, ZoneSummary

router = APIRouter()


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


# ── Traffic ───────────────────────────────────────────────────────────────────

@router.get("/traffic/hourly", response_model=List[HourlyTraffic])
async def hourly_traffic(
    hours: int = 24,
    db: AsyncSession = Depends(get_session),
):
    """Distinct track counts bucketed by hour for entries and exits."""
    since = _now_utc() - timedelta(hours=hours)
    result = await db.execute(
        text("""
            SELECT
                date_trunc('hour', event_time)                                              AS hour,
                COUNT(DISTINCT track_id) FILTER (WHERE event_type = 'entry')               AS entries,
                COUNT(DISTINCT track_id) FILTER (WHERE event_type = 'exit')                AS exits
            FROM tracking_events
            WHERE event_time >= :since
            GROUP BY 1
            ORDER BY 1
        """),
        {"since": since},
    )
    return [HourlyTraffic(hour=r.hour, entries=r.entries or 0, exits=r.exits or 0)
            for r in result.fetchall()]


@router.get("/traffic/timeline")
async def traffic_timeline(
    minutes: int = 60,
    db: AsyncSession = Depends(get_session),
):
    """Per-minute IN/OUT counts for the rolling line chart."""
    since = _now_utc() - timedelta(minutes=minutes)
    result = await db.execute(
        text("""
            SELECT
                date_trunc('minute', event_time)                                            AS ts,
                COUNT(*) FILTER (WHERE event_type = 'entry')                               AS in_count,
                COUNT(*) FILTER (WHERE event_type = 'exit')                                AS out_count
            FROM tracking_events
            WHERE event_time >= :since
            GROUP BY 1
            ORDER BY 1
        """),
        {"since": since},
    )
    return [{"ts": r.ts, "in": r.in_count or 0, "out": r.out_count or 0}
            for r in result.fetchall()]


# ── Demographics ──────────────────────────────────────────────────────────────

@router.get("/demographics/summary", response_model=DemographicSummary)
async def demographics_summary(
    hours: int = 24,
    db: AsyncSession = Depends(get_session),
):
    """Best-confidence demographic label per unique track → gender + age breakdown."""
    since = _now_utc() - timedelta(hours=hours)
    result = await db.execute(
        text("""
            SELECT gender, age_group, COUNT(*) AS cnt
            FROM (
                SELECT DISTINCT ON (stream_id, track_id)
                    stream_id, track_id, gender, age_group
                FROM demographic_records
                WHERE event_time >= :since AND (gender IS NOT NULL OR age_group IS NOT NULL)
                ORDER BY stream_id, track_id, confidence DESC NULLS LAST
            ) best
            GROUP BY gender, age_group
        """),
        {"since": since},
    )
    rows   = result.fetchall()
    gender: dict[str, int] = {}
    age:    dict[str, int] = {}
    for r in rows:
        if r.gender:
            gender[r.gender] = gender.get(r.gender, 0) + r.cnt
        if r.age_group:
            age[r.age_group] = age.get(r.age_group, 0) + r.cnt
    return DemographicSummary(gender=gender, age_groups=age)


# ── Zone counts ───────────────────────────────────────────────────────────────

@router.get("/zones", response_model=List[ZoneSummary])
async def zone_counts(
    hours: int = 24,
    db: AsyncSession = Depends(get_session),
):
    since = _now_utc() - timedelta(hours=hours)
    result = await db.execute(
        text("""
            SELECT zone_id, direction, SUM(count) AS total
            FROM zone_counts
            WHERE recorded_at >= :since
            GROUP BY zone_id, direction
            ORDER BY zone_id, direction
        """),
        {"since": since},
    )
    return [ZoneSummary(zone_id=r.zone_id, direction=r.direction or "", total=r.total or 0)
            for r in result.fetchall()]


# ── Dwell time (scatter source) ───────────────────────────────────────────────

@router.get("/analytics/dwell", response_model=List[DwellPoint])
async def dwell_times(
    hours: int = 24,
    limit: int = 500,
    db: AsyncSession = Depends(get_session),
):
    """
    Compute dwell duration per track by joining earliest entry to latest exit.
    Joined with demographic_records for cluster labelling.
    """
    since = _now_utc() - timedelta(hours=hours)
    result = await db.execute(
        text("""
            SELECT
                te.track_id,
                te.stream_id,
                EXTRACT(EPOCH FROM (MAX(te.event_time) - MIN(te.event_time))) AS dwell_secs,
                dr.age_group,
                dr.gender
            FROM tracking_events te
            LEFT JOIN LATERAL (
                SELECT age_group, gender
                FROM demographic_records dr2
                WHERE dr2.stream_id = te.stream_id AND dr2.track_id = te.track_id
                ORDER BY confidence DESC NULLS LAST
                LIMIT 1
            ) dr ON true
            WHERE te.event_time >= :since
              AND te.event_type IN ('entry', 'exit')
            GROUP BY te.track_id, te.stream_id, dr.age_group, dr.gender
            HAVING MAX(te.event_time) > MIN(te.event_time)
            ORDER BY dwell_secs DESC
            LIMIT :limit
        """),
        {"since": since, "limit": limit},
    )
    return [
        DwellPoint(
            track_id=r.track_id, stream_id=r.stream_id,
            age_group=r.age_group, gender=r.gender,
            dwell_secs=float(r.dwell_secs),
        )
        for r in result.fetchall()
    ]


# ── Peak volumes radar (mock external factors) ────────────────────────────────

@router.get("/analytics/peaks")
async def peak_radar(db: AsyncSession = Depends(get_session)):
    """
    Returns peak crowd counts per hour-slot alongside placeholder external
    factor scores. Replace mock values with real weather/event data.
    """
    result = await db.execute(
        text("""
            SELECT
                EXTRACT(HOUR FROM event_time)   AS hour_slot,
                COUNT(DISTINCT track_id)         AS peak_count
            FROM tracking_events
            WHERE event_time >= NOW() - INTERVAL '7 days'
            GROUP BY 1
            ORDER BY 1
        """)
    )
    rows = result.fetchall()
    MOCK_FACTORS = {
        # hour: { weather_score, event_score }
        18: (0.8, 0.5), 19: (0.7, 0.9), 20: (0.6, 1.0),
        21: (0.5, 0.8), 22: (0.4, 0.6), 23: (0.3, 0.3),
    }
    return [
        {
            "hour":          int(r.hour_slot),
            "crowd":         int(r.peak_count),
            "weather_score": MOCK_FACTORS.get(int(r.hour_slot), (0.5, 0.5))[0],
            "event_score":   MOCK_FACTORS.get(int(r.hour_slot), (0.5, 0.5))[1],
        }
        for r in rows
    ]
