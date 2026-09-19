-- Demo weather backfill for weather_records (per-day dominant weather).
-- The real Open-Meteo poller only has a few thin, noisy weeks of coverage,
-- which gives an implausible weather mix for demo dashboards — this fills a
-- full day-by-day timeline (Cloudy/Rain dominant, Clear/Storm rare) instead.
--
-- Every row is flagged source = 'backfill'; real polled rows stay source =
-- 'api' and are never touched. Queries that filter by weather prefer
-- 'backfill' over 'api' when both cover a timestamp (see _weather_clause).
-- Undo: DELETE FROM weather_records WHERE source = 'backfill'.
-- Never present this as measured weather in the evaluation chapter.
--
-- Idempotent (deletes its own prior rows first). Run with:
--   docker exec -i postgres psql -U admin -d night_market < backfill_weather_data.sql

BEGIN;

DELETE FROM weather_records WHERE source = 'backfill';

SELECT setseed(0.4177);

-- One row per UTC day, same demo period as backfill_demo_data.sql; the most
-- recent day is left to the real poller. 2026-06-18 gets a short 4h Storm
-- window (else Clear) to keep Storm present but small.
INSERT INTO weather_records (weather_type, start_time, end_time, source) VALUES
  ('Storm', '2026-06-18 00:00:00'::timestamp AT TIME ZONE 'UTC',
            '2026-06-18 04:00:00'::timestamp AT TIME ZONE 'UTC', 'backfill'),
  ('Clear', '2026-06-18 04:00:00'::timestamp AT TIME ZONE 'UTC',
            '2026-06-19 00:00:00'::timestamp AT TIME ZONE 'UTC', 'backfill');

-- The other 29 days: Clear 7, Rain 6, Cloudy 16 (rank order shuffled by a
-- fixed-seed random draw, so re-runs are reproducible).
INSERT INTO weather_records (weather_type, start_time, end_time, source)
SELECT
    CASE WHEN rk <= 7 THEN 'Clear' WHEN rk <= 13 THEN 'Rain' ELSE 'Cloudy' END,
    d::timestamp AT TIME ZONE 'UTC',
    (d + 1)::timestamp AT TIME ZONE 'UTC',
    'backfill'
FROM (
    SELECT d::date AS d,
           row_number() OVER (ORDER BY random()) AS rk
    FROM generate_series('2026-06-13'::date, '2026-07-12'::date, '1 day') AS d
    WHERE d::date <> '2026-06-18'
) picks;

COMMIT;

-- Report what we did.
SELECT weather_type, COUNT(*) AS days,
       MIN(start_time) AS first_day, MAX(start_time) AS last_day
FROM weather_records
WHERE source = 'backfill'
GROUP BY weather_type
ORDER BY days DESC;
