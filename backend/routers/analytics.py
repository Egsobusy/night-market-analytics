from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, text
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import DemographicRecord, TrackingEvent, ZoneCount
from schemas import DemographicSummary, DwellPoint, HourlyTraffic, ZoneSummary

router = APIRouter()


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _window(
    hours: int,
    start: Optional[datetime],
    end: Optional[datetime],
) -> tuple[datetime, datetime]:
    """Resolve time window from explicit start/end or rolling hours."""
    t_end = end if end else _now_utc()
    t_start = start if start else (t_end - timedelta(hours=hours))
    return t_start, t_end


# ── Traffic ───────────────────────────────────────────────────────────────────

@router.get("/traffic/hourly", response_model=List[HourlyTraffic])
async def hourly_traffic(
    hours: int = 24,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    result = await db.execute(
        text(f"""
            SELECT
                date_trunc('hour', recorded_at)                       AS hour,
                COALESCE(SUM(count) FILTER (WHERE direction = 'in'),  0) AS entries,
                COALESCE(SUM(count) FILTER (WHERE direction = 'out'), 0) AS exits
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end
            {stream_filter}
            GROUP BY 1
            ORDER BY 1
        """),
        {"start": t_start, "end": t_end, "stream_id": stream_id},
    )
    return [HourlyTraffic(hour=r.hour, entries=r.entries or 0, exits=r.exits or 0)
            for r in result.fetchall()]


@router.get("/traffic/timeline")
async def traffic_timeline(
    minutes: int = 60,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    t_start, t_end = _window(minutes // 60 or 1, start, end)
    if not start and not end:
        t_start = _now_utc() - timedelta(minutes=minutes)
        t_end = _now_utc()
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    result = await db.execute(
        text(f"""
            SELECT
                date_trunc('minute', recorded_at)                     AS ts,
                COALESCE(SUM(count) FILTER (WHERE direction = 'in'),  0) AS in_count,
                COALESCE(SUM(count) FILTER (WHERE direction = 'out'), 0) AS out_count
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end
            {stream_filter}
            GROUP BY 1
            ORDER BY 1
        """),
        {"start": t_start, "end": t_end, "stream_id": stream_id},
    )
    return [{"ts": r.ts, "in": r.in_count or 0, "out": r.out_count or 0}
            for r in result.fetchall()]


@router.get("/traffic/summary")
async def traffic_summary(
    hours: int = 24,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    db: AsyncSession = Depends(get_session),
):
    """Per-camera IN/OUT totals (with per-class breakdown) for the window —
    seeds the live dashboard counters so they survive a page reload."""
    t_start, t_end = _window(hours, start, end)
    result = await db.execute(
        text("""
            SELECT
                stream_id,
                COALESCE(obj_class, 'person')                          AS obj_class,
                COALESCE(SUM(count) FILTER (WHERE direction = 'in'),  0) AS in_count,
                COALESCE(SUM(count) FILTER (WHERE direction = 'out'), 0) AS out_count
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end
            GROUP BY stream_id, COALESCE(obj_class, 'person')
            ORDER BY stream_id
        """),
        {"start": t_start, "end": t_end},
    )
    per_cam: dict[str, dict] = {}
    for r in result.fetchall():
        cam = per_cam.setdefault(r.stream_id, {"stream_id": r.stream_id, "in": 0, "out": 0, "by_class": {}})
        cam["in"]  += r.in_count or 0
        cam["out"] += r.out_count or 0
        cam["by_class"][r.obj_class] = {"in": r.in_count or 0, "out": r.out_count or 0}
    return list(per_cam.values())


# ── Demographics ──────────────────────────────────────────────────────────────

@router.get("/demographics/summary", response_model=DemographicSummary)
async def demographics_summary(
    hours: int = 24,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    result = await db.execute(
        text(f"""
            SELECT gender, age_group, COUNT(*) AS cnt
            FROM (
                SELECT DISTINCT ON (stream_id, track_id)
                    stream_id, track_id, gender, age_group
                FROM demographic_records
                WHERE event_time >= :start AND event_time <= :end
                  AND (gender IS NOT NULL OR age_group IS NOT NULL)
                  {stream_filter}
                ORDER BY stream_id, track_id, confidence DESC NULLS LAST
            ) best
            GROUP BY gender, age_group
        """),
        {"start": t_start, "end": t_end, "stream_id": stream_id},
    )
    rows = result.fetchall()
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
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    result = await db.execute(
        text(f"""
            SELECT zone_id, direction, SUM(count) AS total
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end
            {stream_filter}
            GROUP BY zone_id, direction
            ORDER BY zone_id, direction
        """),
        {"start": t_start, "end": t_end, "stream_id": stream_id},
    )
    return [ZoneSummary(zone_id=r.zone_id, direction=r.direction or "", total=r.total or 0)
            for r in result.fetchall()]


# ── Dwell time (scatter source) ───────────────────────────────────────────────

@router.get("/analytics/dwell", response_model=List[DwellPoint])
async def dwell_times(
    hours: int = 24,
    limit: int = 500,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND te.stream_id = :stream_id" if stream_id else ""
    result = await db.execute(
        text(f"""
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
            WHERE te.event_time >= :start AND te.event_time <= :end
            {stream_filter}
            GROUP BY te.track_id, te.stream_id, dr.age_group, dr.gender
            HAVING MAX(te.event_time) > MIN(te.event_time)
            ORDER BY dwell_secs DESC
            LIMIT :limit
        """),
        {"start": t_start, "end": t_end, "limit": limit, "stream_id": stream_id},
    )
    return [
        DwellPoint(
            track_id=r.track_id, stream_id=r.stream_id,
            age_group=r.age_group, gender=r.gender,
            dwell_secs=float(r.dwell_secs),
        )
        for r in result.fetchall()
    ]


# ── Peak hours (distinct tracked people per hour-of-day, last 7 days) ─────────

@router.get("/analytics/peaks")
async def peak_hours(
    stream_id: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    result = await db.execute(
        text(f"""
            SELECT
                EXTRACT(HOUR FROM event_time)   AS hour_slot,
                COUNT(DISTINCT track_id)         AS peak_count
            FROM tracking_events
            WHERE event_time >= NOW() - INTERVAL '7 days'
            {stream_filter}
            GROUP BY 1
            ORDER BY 1
        """),
        {"stream_id": stream_id},
    )
    return [
        {"hour": int(r.hour_slot), "crowd": int(r.peak_count)}
        for r in result.fetchall()
    ]
