-- Night Market Analytics — initial schema
-- Executed automatically by the postgres container on first start.

-- ─────────────────────────────────────────────────────────────────────────────
-- Per-frame object tracking events emitted by nvmsgbroker → MQTT → backend
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS tracking_events (
    id          BIGSERIAL    PRIMARY KEY,
    event_time  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    stream_id   VARCHAR(64)  NOT NULL,
    track_id    BIGINT       NOT NULL,
    -- 'entry' | 'exit' | 'position'
    event_type  VARCHAR(32)  NOT NULL,
    -- Normalised centroid coordinates (0.0 – 1.0)
    x           FLOAT,
    y           FLOAT,
    -- Raw bounding box in pixels
    bbox_left   FLOAT,
    bbox_top    FLOAT,
    bbox_width  FLOAT,
    bbox_height FLOAT
);

-- ─────────────────────────────────────────────────────────────────────────────
-- Secondary GIE (Age/Gender) output, one row per detected person crop
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS demographic_records (
    id          BIGSERIAL    PRIMARY KEY,
    event_time  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    stream_id   VARCHAR(64)  NOT NULL,
    track_id    BIGINT       NOT NULL,
    -- 'child' | 'young-adult' | 'adult' | 'senior'
    age_group   VARCHAR(32),
    -- 'male' | 'female'
    gender      VARCHAR(16),
    confidence  FLOAT
);

-- ─────────────────────────────────────────────────────────────────────────────
-- Aggregated zone IN/OUT counts (for the heatmap / BI dashboard)
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS zone_counts (
    id          BIGSERIAL    PRIMARY KEY,
    recorded_at TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    stream_id   VARCHAR(64)  NOT NULL,
    zone_id     VARCHAR(64)  NOT NULL,
    count       INTEGER      NOT NULL DEFAULT 0,
    -- 'in' | 'out'
    direction   VARCHAR(8)
);

-- ─────────────────────────────────────────────────────────────────────────────
-- Indexes for the time-series and per-track query patterns
-- ─────────────────────────────────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_tracking_time    ON tracking_events      (event_time  DESC);
CREATE INDEX IF NOT EXISTS idx_tracking_track   ON tracking_events      (stream_id, track_id);
CREATE INDEX IF NOT EXISTS idx_demo_time        ON demographic_records  (event_time  DESC);
CREATE INDEX IF NOT EXISTS idx_demo_track       ON demographic_records  (stream_id, track_id);
CREATE INDEX IF NOT EXISTS idx_zone_time        ON zone_counts          (recorded_at DESC, stream_id, zone_id);
