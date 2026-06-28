import os
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import DemographicRecord, HeatmapSnapshot, TrackingEvent, ZoneCount
from schemas import (
    DemographicSample, DemographicSummary, DwellPoint, HeatmapOut, HourlyTraffic, ZoneSummary,
)

router = APIRouter()

HEATMAP_ROWS = int(os.environ.get("NM_HEATMAP_ROWS", "36"))
HEATMAP_COLS = int(os.environ.get("NM_HEATMAP_COLS", "64"))
# Local timezone for hour-of-day / weekday bucketing (data is stored in UTC).
# Phú Quốc is UTC+7; override with NM_TZ (an IANA name).
LOCAL_TZ = os.environ.get("NM_TZ", "Asia/Ho_Chi_Minh")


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
            SELECT gender, age_group, emotion, COUNT(*) AS cnt
            FROM (
                SELECT DISTINCT ON (stream_id, track_id)
                    stream_id, track_id, gender, age_group, emotion
                FROM demographic_records
                WHERE event_time >= :start AND event_time <= :end
                  AND (gender IS NOT NULL OR age_group IS NOT NULL OR emotion IS NOT NULL)
                  {stream_filter}
                  {weather_filter}
                ORDER BY stream_id, track_id, confidence DESC NULLS LAST
            ) best
            GROUP BY gender, age_group, emotion
        """),
        {"start": t_start, "end": t_end, "stream_id": stream_id, "weather": weather},
    )
    rows = result.fetchall()
    gender:   dict[str, int] = {}
    age:      dict[str, int] = {}
    emotions: dict[str, int] = {}
    total = 0
    for r in rows:
        total += r.cnt
        if r.gender:
            gender[r.gender] = gender.get(r.gender, 0) + r.cnt
        if r.age_group:
            age[r.age_group] = age.get(r.age_group, 0) + r.cnt
        if r.emotion:
            emotions[r.emotion] = emotions.get(r.emotion, 0) + r.cnt
    return DemographicSummary(gender=gender, age_groups=age, emotions=emotions, total=total)


@router.get("/demographics/samples", response_model=List[DemographicSample])
async def demographics_samples(
    hours: int = 24,
    limit: int = 40,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    """Most recent labelled face crops — example evidence for the dashboard."""
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    weather_filter = _weather_clause(weather, "event_time")
    result = await db.execute(
        text(f"""
            SELECT id, event_time, stream_id, track_id, age_group, gender, emotion, image_path
            FROM demographic_records
            WHERE event_time >= :start AND event_time <= :end
              AND image_path IS NOT NULL
              {stream_filter}
              {weather_filter}
            ORDER BY event_time DESC, id DESC
            LIMIT :limit
        """),
        {"start": t_start, "end": t_end, "limit": limit, "stream_id": stream_id, "weather": weather},
    )
    return [
        DemographicSample(
            id=r.id, event_time=r.event_time, stream_id=r.stream_id, track_id=r.track_id,
            age_group=r.age_group, gender=r.gender, emotion=r.emotion, image_path=r.image_path,
        )
        for r in result.fetchall()
    ]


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


# ── Calendar heatmap (footfall by weekday × hour-of-day, local time) ──────────

@router.get("/analytics/calendar")
async def calendar_heatmap(
    hours: int = 24 * 30,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    weather: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    """IN crossings bucketed by local weekday (0=Sun … 6=Sat) × hour-of-day.

    Returns a 7×24 matrix, ready to render as a calendar heatmap. Hour and
    weekday are computed in ``LOCAL_TZ`` (data is stored UTC) so the peak lands
    on the real evening, not a UTC-shifted hour."""
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    weather_filter = _weather_clause(weather, "recorded_at")
    result = await db.execute(
        text(f"""
            SELECT
                EXTRACT(DOW  FROM recorded_at AT TIME ZONE :tz)::int AS dow,
                EXTRACT(HOUR FROM recorded_at AT TIME ZONE :tz)::int AS hr,
                COALESCE(SUM(count) FILTER (WHERE direction = 'in'), 0) AS ins
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end
            {stream_filter}
            {weather_filter}
            GROUP BY 1, 2
        """),
        {"tz": LOCAL_TZ, "start": t_start, "end": t_end,
         "stream_id": stream_id, "weather": weather},
    )
    matrix = [[0 for _ in range(24)] for _ in range(7)]
    peak = 0
    for r in result.fetchall():
        if r.dow is None or r.hr is None:
            continue
        v = int(r.ins or 0)
        matrix[r.dow][r.hr] = v
        peak = max(peak, v)
    return {
        "tz": LOCAL_TZ,
        "matrix": matrix,
        "max": peak,
        "dow_labels": ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
    }


# ── Dwell-time histogram ──────────────────────────────────────────────────────

_DWELL_BUCKETS = ["<30s", "30–60s", "1–2m", "2–5m", "5–10m", "10m+"]


@router.get("/analytics/dwell-histogram")
async def dwell_histogram(
    hours: int = 24 * 7,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    max_dwell: int = 1800,
    db: AsyncSession = Depends(get_session),
):
    """Distribution of how long each tracked person stayed in view.

    Dwell = (last − first) ``tracking_events`` timestamp per (stream, track).
    Returns counts per duration bucket plus mean/median seconds — a real-pipeline
    metric (tracking_events, not the synthetic crossing data).

    ``max_dwell`` (default 1800 s = 30 min) caps the value: a track ID that
    persists across pipeline restarts or sits on a static object would otherwise
    span hours/days and ruin the mean. Genuine shopper dwell is seconds–minutes."""
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    params = {"start": t_start, "end": t_end, "stream_id": stream_id, "max_dwell": max_dwell}
    # One CTE of per-track dwell seconds, reused by both the histogram and the
    # mean/median (kept as separate aggregates so the stats are over raw tracks,
    # not over the collapsed buckets). The HAVING caps ID-reuse / static-object
    # artifacts so the distribution reflects real shopper dwell.
    dwell_cte = f"""
        WITH d AS (
            SELECT EXTRACT(EPOCH FROM (MAX(event_time) - MIN(event_time))) AS secs
            FROM tracking_events
            WHERE event_time >= :start AND event_time <= :end {stream_filter}
            GROUP BY stream_id, track_id
            HAVING MAX(event_time) > MIN(event_time)
               AND EXTRACT(EPOCH FROM (MAX(event_time) - MIN(event_time))) <= :max_dwell
        )
    """
    hist = await db.execute(
        text(dwell_cte + """
            SELECT
                CASE
                    WHEN secs <  30 THEN '<30s'
                    WHEN secs <  60 THEN '30–60s'
                    WHEN secs < 120 THEN '1–2m'
                    WHEN secs < 300 THEN '2–5m'
                    WHEN secs < 600 THEN '5–10m'
                    ELSE '10m+'
                END AS bucket,
                COUNT(*) AS n
            FROM d
            GROUP BY bucket
        """),
        params,
    )
    counts: dict[str, int] = {b: 0 for b in _DWELL_BUCKETS}
    for r in hist.fetchall():
        counts[r.bucket] = r.n
    stat = await db.execute(
        text(dwell_cte + """
            SELECT AVG(secs) AS avg_secs,
                   PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY secs) AS median_secs
            FROM d
        """),
        params,
    )
    srow = stat.first()
    avg = float(srow.avg_secs or 0.0) if srow else 0.0
    med = float(srow.median_secs or 0.0) if srow else 0.0
    total = sum(counts.values())
    return {
        "buckets": [{"bucket": b, "count": counts.get(b, 0)} for b in _DWELL_BUCKETS],
        "avg_secs": round(avg, 1),
        "median_secs": round(med, 1),
        "total_tracks": total,
    }


# ── Forecast (historical-average baseline) ────────────────────────────────────

_DOW_LABELS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


@router.get("/analytics/forecast")
async def forecast(
    weekday: Optional[int] = None,
    stream_id: Optional[str] = None,
    lookback_days: int = 60,
    db: AsyncSession = Depends(get_session),
):
    """Predicted hourly IN curve for a weekday, as the historical mean per
    (weekday, hour-of-day) with a ±1σ band — a seasonal-naïve baseline forecast.

    ``weekday`` is 0=Sun … 6=Sat (defaults to today, local time). Hours are local
    (``NM_TZ``)."""
    if weekday is None:
        # Today's weekday in local time. Postgres DOW: 0=Sun.
        wd_row = await db.execute(
            text("SELECT EXTRACT(DOW FROM now() AT TIME ZONE :tz)::int AS dow"),
            {"tz": LOCAL_TZ},
        )
        weekday = int(wd_row.scalar() or 0)
    weekday = max(0, min(6, weekday))
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    result = await db.execute(
        text(f"""
            WITH per_day_hour AS (
                SELECT
                    date_trunc('day',  recorded_at AT TIME ZONE :tz)        AS d,
                    EXTRACT(HOUR FROM  recorded_at AT TIME ZONE :tz)::int    AS hr,
                    EXTRACT(DOW  FROM  recorded_at AT TIME ZONE :tz)::int    AS dow,
                    SUM(count) FILTER (WHERE direction = 'in')               AS ins
                FROM zone_counts
                WHERE recorded_at >= now() - make_interval(days => :lookback)
                {stream_filter}
                GROUP BY 1, 2, 3
            )
            SELECT hr,
                   AVG(ins)::float    AS pred,
                   COALESCE(STDDEV_POP(ins), 0)::float AS sd,
                   COUNT(*)           AS samples
            FROM per_day_hour
            WHERE dow = :dow
            GROUP BY hr
            ORDER BY hr
        """),
        {"tz": LOCAL_TZ, "dow": weekday, "lookback": lookback_days, "stream_id": stream_id},
    )
    by_hr = {int(r.hr): r for r in result.fetchall()}
    hours_out = []
    total = 0.0
    for h in range(24):
        r = by_hr.get(h)
        pred = float(r.pred) if r else 0.0
        sd = float(r.sd) if r else 0.0
        total += pred
        hours_out.append({
            "hour": h,
            "predicted": round(pred),
            "lo": round(max(0.0, pred - sd)),
            "hi": round(pred + sd),
            "samples": int(r.samples) if r else 0,
        })
    return {
        "weekday": weekday,
        "dow_label": _DOW_LABELS[weekday],
        "hours": hours_out,
        "total_predicted": round(total),
    }


# ── Comparison (selectable dimension) ─────────────────────────────────────────

# Non-weather grouping expressions (validated against this whitelist — never user SQL).
# All bucket in LOCAL_TZ (data is UTC). Order lists give a stable display order.
_COMPARE_DIMS = {
    "weekday": (
        "CASE WHEN EXTRACT(DOW FROM recorded_at AT TIME ZONE :tz) IN (0,6) "
        "THEN 'Weekend' ELSE 'Weekday' END",
        ["Weekday", "Weekend"],
    ),
    "dow": (
        "trim(to_char(recorded_at AT TIME ZONE :tz, 'Dy'))",
        ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    ),
    "timeofday": (
        "CASE "
        "WHEN EXTRACT(HOUR FROM recorded_at AT TIME ZONE :tz) BETWEEN 6 AND 11 THEN 'Morning' "
        "WHEN EXTRACT(HOUR FROM recorded_at AT TIME ZONE :tz) BETWEEN 12 AND 17 THEN 'Afternoon' "
        "WHEN EXTRACT(HOUR FROM recorded_at AT TIME ZONE :tz) BETWEEN 18 AND 22 THEN 'Evening' "
        "ELSE 'Late night' END",
        ["Morning", "Afternoon", "Evening", "Late night"],
    ),
}


@router.get("/analytics/compare")
async def compare(
    dimension: str = "weekday",
    hours: int = 24 * 30,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    """Compare footfall across the buckets of one dimension.

    ``dimension`` ∈ weekday | dow | timeofday | weather. Each group reports total
    IN/OUT, the number of active hours it covered, and IN **per active hour** so
    groups of different duration compare fairly (a weekday count dwarfs a weekend
    count simply because there are more weekdays — the per-hour rate corrects it)."""
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND stream_id = :stream_id" if stream_id else ""
    params = {"tz": LOCAL_TZ, "start": t_start, "end": t_end, "stream_id": stream_id}

    if dimension == "weather":
        sf = "AND zc.stream_id = :stream_id" if stream_id else ""
        sql = f"""
            SELECT wr.weather_type AS grp,
                   COALESCE(SUM(zc.count) FILTER (WHERE zc.direction='in'),  0) AS ins,
                   COALESCE(SUM(zc.count) FILTER (WHERE zc.direction='out'), 0) AS outs,
                   COUNT(DISTINCT date_trunc('hour', zc.recorded_at))           AS active_hours
            FROM zone_counts zc
            JOIN weather_records wr
              ON zc.recorded_at >= wr.start_time
             AND (wr.end_time IS NULL OR zc.recorded_at < wr.end_time)
            WHERE zc.recorded_at >= :start AND zc.recorded_at <= :end {sf}
            GROUP BY wr.weather_type
        """
        order: list = []
    else:
        grp_expr, order = _COMPARE_DIMS.get(dimension, _COMPARE_DIMS["weekday"])
        if dimension not in _COMPARE_DIMS:
            dimension = "weekday"
        sql = f"""
            SELECT {grp_expr} AS grp,
                   COALESCE(SUM(count) FILTER (WHERE direction='in'),  0) AS ins,
                   COALESCE(SUM(count) FILTER (WHERE direction='out'), 0) AS outs,
                   COUNT(DISTINCT date_trunc('hour', recorded_at))         AS active_hours
            FROM zone_counts
            WHERE recorded_at >= :start AND recorded_at <= :end {stream_filter}
            GROUP BY grp
        """

    rows = (await db.execute(text(sql), params)).fetchall()
    groups = []
    for r in rows:
        hrs = int(r.active_hours or 0)
        groups.append({
            "group": r.grp,
            "in": int(r.ins or 0),
            "out": int(r.outs or 0),
            "active_hours": hrs,
            "in_per_hour": round((r.ins or 0) / hrs, 1) if hrs else 0.0,
        })
    # Stable display order where we have one; weather/unknown fall back to IN desc.
    if order:
        idx = {name: i for i, name in enumerate(order)}
        groups.sort(key=lambda g: idx.get(g["group"], 999))
    else:
        groups.sort(key=lambda g: g["in"], reverse=True)
    return {"dimension": dimension, "groups": groups}


# ── Footfall vs weather ───────────────────────────────────────────────────────

@router.get("/analytics/weather-traffic")
async def weather_traffic(
    hours: int = 24 * 30,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    stream_id: Optional[str] = None,
    db: AsyncSession = Depends(get_session),
):
    """IN / OUT totals grouped by the weather that held at the time, plus the
    number of active hours per weather so the UI can show a fair per-hour rate
    (different weather types cover very different amounts of time)."""
    t_start, t_end = _window(hours, start, end)
    stream_filter = "AND zc.stream_id = :stream_id" if stream_id else ""
    result = await db.execute(
        text(f"""
            SELECT
                wr.weather_type AS weather,
                COALESCE(SUM(zc.count) FILTER (WHERE zc.direction = 'in'),  0) AS ins,
                COALESCE(SUM(zc.count) FILTER (WHERE zc.direction = 'out'), 0) AS outs,
                COUNT(DISTINCT date_trunc('hour', zc.recorded_at))              AS active_hours
            FROM zone_counts zc
            JOIN weather_records wr
              ON zc.recorded_at >= wr.start_time
             AND (wr.end_time IS NULL OR zc.recorded_at < wr.end_time)
            WHERE zc.recorded_at >= :start AND zc.recorded_at <= :end
            {stream_filter}
            GROUP BY wr.weather_type
            ORDER BY ins DESC
        """),
        {"start": t_start, "end": t_end, "stream_id": stream_id},
    )
    rows = []
    for r in result.fetchall():
        hrs = int(r.active_hours or 0)
        rows.append({
            "weather": r.weather,
            "in": int(r.ins or 0),
            "out": int(r.outs or 0),
            "active_hours": hrs,
            "in_per_hour": round((r.ins or 0) / hrs, 1) if hrs else 0.0,
        })
    return rows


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
