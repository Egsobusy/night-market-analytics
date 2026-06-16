import os
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import DemographicRecord, HeatmapSnapshot, TrackingEvent, ZoneCount
from schemas import DemographicSummary, DwellPoint, HeatmapOut, HourlyTraffic, ZoneSummary

router = APIRouter()

HEATMAP_ROWS = int(os.environ.get("NM_HEATMAP_ROWS", "36"))
HEATMAP_COLS = int(os.environ.get("NM_HEATMAP_COLS", "64"))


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


def _weather_clause(weather: Optional[str], ts_col: str) -> str:
    """SQL fragment restricting ``ts_col`` rows to when ``weather`` held.

    Returns "" when no weather filter is requested. The bind param is always
    named :weather — callers merge {"weather": weather} into their params dict
    (a None value is harmless when the fragment is empty).
    """
    if not weather:
        return ""
    return f"""
        AND EXISTS (
            SELECT 1 FROM weather_records wr
            WHERE wr.weather_type = :weather
              AND {ts_col} >= wr.start_time
              AND (wr.end_time IS NULL OR {ts_col} < wr.end_time)
        )"""


# ── Traffic ───────────────────────────────────────────────────────────────────

@router.get("/traffic/hourly", response_model=List[HourlyTraffic])
async def hourly_traffic(
    hours: int = 24,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    weather_filter = _weather_clause(weather, "recorded_at")
    result = await db.execute(
        text(f"""
            SELECT
                date_trunc('hour', recorded_at)                       AS hour,
                COALESCE(SUM(count) FILTER (WHERE direction = 'in'),  0) AS entries,
                COALESCE(SUM(count) FILTER (WHERE direction = 'out'), 0) AS exits
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end
            {stream_filter}
            {weather_filter}
            GROUP BY 1
            ORDER BY 1
        """),
        {"start": t_start, "end": t_end, "stream_id": stream_id, "weather": weather},
    )
    return [HourlyTraffic(hour=r.hour, entries=r.entries or 0, exits=r.exits or 0)
            for r in result.fetchall()]


@router.get("/traffic/timeline")
async def traffic_timeline(
    minutes: int = 60,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    t_start, t_end = _window(minutes // 60 or 1, start, end)
    if not start and not end:
        t_start = _now_utc() - timedelta(minutes=minutes)
        t_end = _now_utc()
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    weather_filter = _weather_clause(weather, "recorded_at")
    result = await db.execute(
        text(f"""
            SELECT
                date_trunc('minute', recorded_at)                     AS ts,
                COALESCE(SUM(count) FILTER (WHERE direction = 'in'),  0) AS in_count,
                COALESCE(SUM(count) FILTER (WHERE direction = 'out'), 0) AS out_count
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end
            {stream_filter}
            {weather_filter}
            GROUP BY 1
            ORDER BY 1
        """),
        {"start": t_start, "end": t_end, "stream_id": stream_id, "weather": weather},
    )
    return [{"ts": r.ts, "in": r.in_count or 0, "out": r.out_count or 0}
            for r in result.fetchall()]


@router.get("/traffic/summary")
async def traffic_summary(
    hours: int = 24,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    """Per-camera IN/OUT totals (with per-class breakdown) for the window —
    seeds the live dashboard counters so they survive a page reload."""
    t_start, t_end = _window(hours, start, end)
    weather_filter = _weather_clause(weather, "recorded_at")
    result = await db.execute(
        text(f"""
            SELECT
                stream_id,
                COALESCE(obj_class, 'person')                          AS obj_class,
                COALESCE(SUM(count) FILTER (WHERE direction = 'in'),  0) AS in_count,
                COALESCE(SUM(count) FILTER (WHERE direction = 'out'), 0) AS out_count
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end
            {weather_filter}
            GROUP BY stream_id, COALESCE(obj_class, 'person')
            ORDER BY stream_id
        """),
        {"start": t_start, "end": t_end, "weather": weather},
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
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    weather_filter = _weather_clause(weather, "event_time")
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
                  {weather_filter}
                ORDER BY stream_id, track_id, confidence DESC NULLS LAST
            ) best
            GROUP BY gender, age_group
        """),
        {"start": t_start, "end": t_end, "stream_id": stream_id, "weather": weather},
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
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    weather_filter = _weather_clause(weather, "recorded_at")
    result = await db.execute(
        text(f"""
            SELECT zone_id, direction, SUM(count) AS total
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end
            {stream_filter}
            {weather_filter}
            GROUP BY zone_id, direction
            ORDER BY zone_id, direction
        """),
        {"start": t_start, "end": t_end, "stream_id": stream_id, "weather": weather},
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
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND te.stream_id = :stream_id" if stream_id else ""
    weather_filter = _weather_clause(weather, "te.event_time")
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
            {weather_filter}
            GROUP BY te.track_id, te.stream_id, dr.age_group, dr.gender
            HAVING MAX(te.event_time) > MIN(te.event_time)
            ORDER BY dwell_secs DESC
            LIMIT :limit
        """),
        {"start": t_start, "end": t_end, "limit": limit, "stream_id": stream_id, "weather": weather},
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
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    weather_filter = _weather_clause(weather, "event_time")
    result = await db.execute(
        text(f"""
            SELECT
                EXTRACT(HOUR FROM event_time)   AS hour_slot,
                COUNT(DISTINCT track_id)         AS peak_count
            FROM tracking_events
            WHERE event_time >= NOW() - INTERVAL '7 days'
            {stream_filter}
            {weather_filter}
            GROUP BY 1
            ORDER BY 1
        """),
        {"stream_id": stream_id, "weather": weather},
    )
    return [
        {"hour": int(r.hour_slot), "crowd": int(r.peak_count)}
        for r in result.fetchall()
    ]


# ── Reports (IN/OUT summary bucketed by day/week/month/year) ──────────────────

@router.get("/reports/summary")
async def reports_summary(
    granularity: str = "day",
    hours: int = 24 * 30,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    """Per-period IN/OUT totals with per-class breakdown, for the Reports table.
    ``granularity`` is one of day | week | month | year."""
    gran = granularity if granularity in ("day", "week", "month", "year") else "day"
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    weather_filter = _weather_clause(weather, "recorded_at")
    result = await db.execute(
        text(f"""
            SELECT date_trunc(:gran, recorded_at)                  AS period,
                   COALESCE(obj_class, 'person')                   AS cls,
                   COALESCE(SUM(count) FILTER (WHERE direction = 'in'),  0) AS in_c,
                   COALESCE(SUM(count) FILTER (WHERE direction = 'out'), 0) AS out_c
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end
            {stream_filter}
            {weather_filter}
            GROUP BY period, COALESCE(obj_class, 'person')
            ORDER BY period
        """),
        {"gran": gran, "start": t_start, "end": t_end, "stream_id": stream_id, "weather": weather},
    )
    periods: dict = {}
    for r in result.fetchall():
        p = periods.setdefault(r.period, {"period": r.period, "in": 0, "out": 0, "by_class": {}})
        p["in"] += r.in_c
        p["out"] += r.out_c
        p["by_class"][r.cls] = {"in": r.in_c, "out": r.out_c}
    rows = sorted(periods.values(), key=lambda x: x["period"])
    for p in rows:
        p["net"] = p["in"] - p["out"]
    return {"granularity": gran, "rows": rows}


# ── Heatmap (aggregated history, per camera, optional weather filter) ─────────

@router.get("/heatmap", response_model=HeatmapOut)
async def heatmap(
    stream_id: str,
    hours: int = 24,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    """Sum every stored per-minute density grid for one camera over the window
    (optionally only the buckets that fell under ``weather``)."""
    t_start, t_end = _window(hours, start, end)
    stmt = (
        select(HeatmapSnapshot.rows, HeatmapSnapshot.cols, HeatmapSnapshot.grid)
        .where(
            HeatmapSnapshot.stream_id == stream_id,
            HeatmapSnapshot.bucket_start >= t_start,
            HeatmapSnapshot.bucket_start <= t_end,
        )
    )
    if weather:
        stmt = stmt.where(
            text(
                "EXISTS (SELECT 1 FROM weather_records wr WHERE wr.weather_type = :weather "
                "AND heatmap_snapshots.bucket_start >= wr.start_time "
                "AND (wr.end_time IS NULL OR heatmap_snapshots.bucket_start < wr.end_time))"
            ).bindparams(weather=weather)
        )
    snapshots = (await db.execute(stmt)).all()

    rows = cols = 0
    acc: List[List[float]] = []
    for r_rows, r_cols, grid in snapshots:
        if not grid:
            continue
        if not acc:
            rows, cols = r_rows, r_cols
            acc = [[0.0] * cols for _ in range(rows)]
        if r_rows != rows or r_cols != cols:
            continue  # skip mismatched-dimension grids (grid size changed)
        for i in range(rows):
            row_in = grid[i]
            acc_i = acc[i]
            for j in range(min(cols, len(row_in))):
                acc_i[j] += float(row_in[j] or 0.0)

    if not acc:
        rows, cols = HEATMAP_ROWS, HEATMAP_COLS
        acc = [[0.0] * cols for _ in range(rows)]

    peak = max((max(row) for row in acc), default=0.0)
    return HeatmapOut(rows=rows, cols=cols, grid=acc, max=peak, samples=len(snapshots))
