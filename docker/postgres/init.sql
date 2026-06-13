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
    direction   VARCHAR(8),
    -- 'person' | 'car' | 'motorcycle'
    obj_class   VARCHAR(16)
);

-- ─────────────────────────────────────────────────────────────────────────────
-- Camera registry — source of truth for the edge pipeline
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS cameras (
    id          BIGSERIAL    PRIMARY KEY,
    name        VARCHAR(64)  UNIQUE NOT NULL,
    uri         TEXT         NOT NULL,
    type        VARCHAR(8)   NOT NULL DEFAULT 'rtsp',
    enabled     BOOLEAN      NOT NULL DEFAULT TRUE,
    capture     BOOLEAN      NOT NULL DEFAULT TRUE,
    sort_order  INTEGER      NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- ─────────────────────────────────────────────────────────────────────────────
-- Virtual in/out lines per camera (normalized [0,1] coords)
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS camera_lines (
    id          BIGSERIAL    PRIMARY KEY,
    camera_id   BIGINT       NOT NULL REFERENCES cameras(id) ON DELETE CASCADE,
    line_id     VARCHAR(64)  NOT NULL,
    x1          DOUBLE PRECISION NOT NULL,
    y1          DOUBLE PRECISION NOT NULL,
    x2          DOUBLE PRECISION NOT NULL,
    y2          DOUBLE PRECISION NOT NULL,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (camera_id, line_id)
);

-- ─────────────────────────────────────────────────────────────────────────────
-- Proof snapshots — one annotated crop per captured line crossing
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS crossing_snapshots (
    id          BIGSERIAL    PRIMARY KEY,
    event_time  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    stream_id   VARCHAR(64)  NOT NULL,
    line_id     VARCHAR(64)  NOT NULL,
    direction   VARCHAR(8),
    obj_class   VARCHAR(16),
    track_id    BIGINT,
    image_path  TEXT         NOT NULL
);

-- ─────────────────────────────────────────────────────────────────────────────
-- Indexes for the time-series and per-track query patterns
-- ─────────────────────────────────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_tracking_time    ON tracking_events      (event_time  DESC);
CREATE INDEX IF NOT EXISTS idx_tracking_track   ON tracking_events      (stream_id, track_id);
CREATE INDEX IF NOT EXISTS idx_demo_time        ON demographic_records  (event_time  DESC);
CREATE INDEX IF NOT EXISTS idx_demo_track       ON demographic_records  (stream_id, track_id);
CREATE INDEX IF NOT EXISTS idx_zone_time        ON zone_counts          (recorded_at DESC, stream_id, zone_id);
CREATE INDEX IF NOT EXISTS idx_camera_lines_cam ON camera_lines         (camera_id);
CREATE INDEX IF NOT EXISTS idx_snapshot_time    ON crossing_snapshots   (event_time DESC, stream_id);
