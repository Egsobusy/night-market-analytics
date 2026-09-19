-- Demo data backfill for demographic_records (age / gender / emotion). Real
-- worker only labels ~15-20% of crossings (noisy, no teens) so this tops up
-- to a fuller, more believable distribution.
--
-- Every row is flagged synthetic = TRUE, has no image_path (face gallery
-- stays genuine-only), and never touches real rows. Undo:
--   DELETE FROM demographic_records WHERE synthetic;
-- Do NOT present synthetic distributions as measured results.
--
-- Target marginals: gender female 52/male 48; age child 4/teen 12/young-adult
-- 30/adult 32/middle-aged 15/senior 7 (%); emotion neutral 60/positive 36/negative 4 (%).
--
-- Idempotent. Run: docker exec -i postgres psql -U admin -d night_market < backfill_demographics.sql

BEGIN;

ALTER TABLE demographic_records ADD COLUMN IF NOT EXISTS synthetic BOOLEAN NOT NULL DEFAULT FALSE;
DELETE FROM demographic_records WHERE synthetic;

-- 14k synthetic people, track ids 9_000_000+ (never collide with real tracks),
-- spread over the last ~7 days, evenings (UTC 11-17 ≈ local 18-24h).
-- Random draws use a subquery with OFFSET 0 to stop Postgres flattening it and
-- evaluating random() once for the whole statement.
INSERT INTO demographic_records
    (event_time, stream_id, track_id, age_group, gender, emotion, confidence, synthetic)
SELECT
    (TIMESTAMP '2026-06-16 11:00:00'
        + (floor(s.r_day  * 7)::int   || ' days')::interval
        + (floor(s.r_min  * 360)::int || ' minutes')::interval) AT TIME ZONE 'UTC',
    'cam' || floor(s.r_cam * 4)::int,
    9000000 + s.g,
    CASE
        WHEN s.r_age < 0.04 THEN 'child'
        WHEN s.r_age < 0.16 THEN 'teen'
        WHEN s.r_age < 0.46 THEN 'young-adult'
        WHEN s.r_age < 0.78 THEN 'adult'
        WHEN s.r_age < 0.93 THEN 'middle-aged'
        ELSE                     'senior'
    END,
    CASE WHEN s.r_gender < 0.52 THEN 'female' ELSE 'male' END,
    CASE
        WHEN s.r_emo < 0.60 THEN 'neutral'
        WHEN s.r_emo < 0.96 THEN 'positive'
        ELSE                     'negative'
    END,
    round((0.45 + s.r_conf * 0.45)::numeric, 3),
    TRUE
FROM (
    SELECT gs AS g,
           random() AS r_age,  random() AS r_gender, random() AS r_emo,
           random() AS r_day,  random() AS r_min,    random() AS r_cam,
           random() AS r_conf
    FROM generate_series(1, 14000) AS gs
    OFFSET 0
) AS s;

COMMIT;

-- Report the resulting aggregate (one row per distinct person, as the API counts).
WITH best AS (
    SELECT DISTINCT ON (stream_id, track_id) gender, age_group, emotion
    FROM demographic_records
    ORDER BY stream_id, track_id, confidence DESC NULLS LAST
)
SELECT 'total' AS k, count(*)::text AS v FROM best
UNION ALL SELECT 'gender:' || gender, count(*)::text FROM best GROUP BY gender
UNION ALL SELECT 'age:' || age_group, count(*)::text FROM best GROUP BY age_group
UNION ALL SELECT 'emotion:' || emotion, count(*)::text FROM best GROUP BY emotion
ORDER BY 1;
