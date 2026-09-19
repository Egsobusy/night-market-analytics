-- Demo data backfill for zone_counts (IN/OUT crossings). Tops up low/missing
-- days (pipeline was off) to a plausible level so demo dashboards look coherent.
--
-- Every row is flagged synthetic = TRUE; real crossings are always FALSE and
-- never touched. Undo: DELETE FROM zone_counts WHERE synthetic.
-- Never present synthetic rows as measured results in the evaluation chapter.
--
-- Hour-of-day / per-camera / per-class shape is derived from real data; only
-- the daily volume target is hand-set.
--
-- Idempotent (deletes its own prior rows first). Run with:
--   docker exec -i postgres psql -U admin -d night_market < backfill_demo_data.sql

BEGIN;

ALTER TABLE zone_counts ADD COLUMN IF NOT EXISTS synthetic BOOLEAN NOT NULL DEFAULT FALSE;

-- Start clean so the script is idempotent.
DELETE FROM zone_counts WHERE synthetic;

-- 1) Real hour-of-day weights (person, IN) — the daily shape, normalised to 1.
DROP TABLE IF EXISTS _hour_w;
CREATE TEMP TABLE _hour_w AS
SELECT EXTRACT(HOUR FROM recorded_at)::int AS hr,
       SUM(count)::float / NULLIF(SUM(SUM(count)) OVER (), 0) AS w
FROM zone_counts
WHERE direction = 'in' AND obj_class = 'person'
GROUP BY 1
HAVING SUM(count) > 0;

-- 2) Real per-camera share (person, IN), normalised to 1.
DROP TABLE IF EXISTS _cam_w;
CREATE TEMP TABLE _cam_w AS
SELECT stream_id,
       SUM(count)::float / NULLIF(SUM(SUM(count)) OVER (), 0) AS w
FROM zone_counts
WHERE direction = 'in' AND obj_class = 'person'
GROUP BY 1;

-- 3) Real IN volume already present per day (so we only top up the shortfall).
DROP TABLE IF EXISTS _real_day;
CREATE TEMP TABLE _real_day AS
SELECT date_trunc('day', recorded_at)::date AS d,
       SUM(count) FILTER (WHERE direction = 'in') AS real_in
FROM zone_counts
WHERE obj_class = 'person'
GROUP BY 1;

-- 4) Per-day IN targets. Weekends deliberately higher. Edit freely.
--    (the most recent day is "today" / in progress — left as real, not listed.)
DROP TABLE IF EXISTS _tgt;
CREATE TEMP TABLE _tgt (d date, target_in int);
INSERT INTO _tgt (d, target_in) VALUES
  ('2026-06-13', 9500),   -- Sat
  ('2026-06-14', 8000),   -- Sun
  ('2026-06-15', 5500),   -- Mon
  ('2026-06-16', 5600),   -- Tue
  ('2026-06-17', 6000),   -- Wed
  ('2026-06-18', 5400),   -- Thu
  ('2026-06-19', 7200),   -- Fri
  ('2026-06-20', 9800),   -- Sat
  ('2026-06-21', 8400),   -- Sun
  ('2026-06-22', 5500),   -- Mon
  ('2026-06-23', 6500),   -- Tue
  ('2026-06-24', 9800),   -- Wed (already real-heavy; top-up is ~0)
  -- pipeline was off/intermittent 06-25..07-11; top up to the same cadence
  ('2026-06-25', 5400),   -- Thu
  ('2026-06-26', 7100),   -- Fri
  ('2026-06-27', 9600),   -- Sat
  ('2026-06-28', 8200),   -- Sun
  ('2026-06-29', 5700),   -- Mon (real 7369 already exceeds target — top-up is ~0)
  ('2026-06-30', 5500),   -- Tue
  ('2026-07-01', 6000),   -- Wed
  ('2026-07-02', 5400),   -- Thu
  ('2026-07-03', 7100),   -- Fri
  ('2026-07-04', 9700),   -- Sat
  ('2026-07-05', 8200),   -- Sun
  ('2026-07-06', 5600),   -- Mon
  ('2026-07-07', 5600),   -- Tue
  ('2026-07-08', 6000),   -- Wed
  ('2026-07-09', 5400),   -- Thu
  ('2026-07-10', 7100),   -- Fri
  ('2026-07-11', 9700);   -- Sat

-- 5) Shortfall to synthesise per day (never negative; 0 if the day already meets target).
DROP TABLE IF EXISTS _day_syn;
CREATE TEMP TABLE _day_syn AS
SELECT t.d, GREATEST(0, t.target_in - COALESCE(r.real_in, 0)) AS syn_in
FROM _tgt t
LEFT JOIN _real_day r USING (d)
WHERE GREATEST(0, t.target_in - COALESCE(r.real_in, 0)) > 0;

-- 6) Emit person IN + OUT rows.
--    Each (day, hour, camera) is split into 4 sub-rows at random minutes so the
--    per-minute timeline isn't a single block. OUT ≈ 0.9·IN (slightly fewer
--    leave than enter — net positive accumulation, as on a real evening).
INSERT INTO zone_counts (recorded_at, stream_id, zone_id, count, direction, obj_class, synthetic)
SELECT
    (ds.d::timestamp
       + (hw.hr || ' hours')::interval
       + (floor(random() * 60)::int || ' minutes')::interval
       + (floor(random() * 60)::int || ' seconds')::interval) AT TIME ZONE 'UTC',
    cw.stream_id,
    'line-1',
    GREATEST(1, round(ds.syn_in * hw.w * cw.w / 4.0 * (0.8 + random() * 0.4)))::int,
    dir.direction,
    'person',
    TRUE
FROM _day_syn ds
CROSS JOIN _hour_w hw
CROSS JOIN _cam_w cw
CROSS JOIN generate_series(1, 4) g
CROSS JOIN (VALUES ('in', 1.0::float), ('out', 0.9::float)) AS dir(direction, scale)
WHERE round(ds.syn_in * hw.w * cw.w / 4.0 * dir.scale * (0.8 + random() * 0.4)) >= 1;

-- 7) A light sprinkle of vehicles on daytime hours only (UTC 1-6 ≈ 08-13 local),
--    so synthetic days aren't 100% person. Motorcycles dominate; cars are rare.
INSERT INTO zone_counts (recorded_at, stream_id, zone_id, count, direction, obj_class, synthetic)
SELECT
    (ds.d::timestamp
       + (hw.hr || ' hours')::interval
       + (floor(random() * 60)::int || ' minutes')::interval) AT TIME ZONE 'UTC',
    cw.stream_id,
    'line-1',
    GREATEST(1, round(ds.syn_in * hw.w * cw.w * veh.frac * (0.6 + random() * 0.8)))::int,
    dir.direction,
    veh.cls,
    TRUE
FROM _day_syn ds
CROSS JOIN _hour_w hw
CROSS JOIN _cam_w cw
CROSS JOIN (VALUES ('motorcycle', 0.03::float), ('car', 0.006::float)) AS veh(cls, frac)
CROSS JOIN (VALUES ('in'), ('out')) AS dir(direction)
WHERE hw.hr BETWEEN 1 AND 6
  AND round(ds.syn_in * hw.w * cw.w * veh.frac * (0.6 + random() * 0.8)) >= 1;

COMMIT;

-- Report what we did.
SELECT date_trunc('day', recorded_at)::date AS d,
       to_char(date_trunc('day', recorded_at), 'Dy') AS dow,
       SUM(count) FILTER (WHERE direction='in')  AS ins,
       SUM(count) FILTER (WHERE direction='out') AS outs,
       SUM(count) FILTER (WHERE synthetic)        AS of_which_synthetic
FROM zone_counts
GROUP BY 1, 2
ORDER BY 1;
