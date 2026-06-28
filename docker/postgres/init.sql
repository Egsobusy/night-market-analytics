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
-- Demographics — one row per person (track), produced by the backend worker
-- (InsightFace SCRFD + genderage, HSEmotion) from the clean face crop the edge
-- saves on each counted crossing.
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
    -- 'happy' | 'neutral' | 'sad' | 'surprise' | 'anger' | 'fear' | 'disgust' | 'contempt'
    emotion     VARCHAR(16),
    confidence  FLOAT,
    -- face crop path relative to /captures (e.g. cam0/faces/...jpg)
    image_path  TEXT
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
-- Pipeline settings — singleton row (id=1) the edge polls for model + thresholds
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pipeline_settings (
    id               INTEGER      PRIMARY KEY DEFAULT 1,
    -- 'yolo26' | 'rtdetr'
    model            VARCHAR(16)  NOT NULL DEFAULT 'yolo26',
    -- per-class confidence gate enforced live in the analytics probe [0..1]
    thr_person       DOUBLE PRECISION NOT NULL DEFAULT 0.45,
    thr_car          DOUBLE PRECISION NOT NULL DEFAULT 0.40,
    thr_motorcycle   DOUBLE PRECISION NOT NULL DEFAULT 0.40,
    updated_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT pipeline_settings_singleton CHECK (id = 1)
);

INSERT INTO pipeline_settings (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

-- ─────────────────────────────────────────────────────────────────────────────
-- Weather log — one row per interval a weather type held. end_time IS NULL marks
-- the current (open) interval. Auto-recorded from Open-Meteo by the backend.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS weather_records (
    id            BIGSERIAL    PRIMARY KEY,
    -- 'Clear' | 'Cloudy' | 'Rain' | 'Storm'
    weather_type  VARCHAR(16)  NOT NULL,
    start_time    TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    end_time      TIMESTAMPTZ,                       -- NULL = ongoing
    temperature_c DOUBLE PRECISION,
    weather_code  INTEGER,                           -- raw WMO code
    source        VARCHAR(8)   NOT NULL DEFAULT 'api',
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_weather_start ON weather_records (start_time DESC);
CREATE INDEX IF NOT EXISTS idx_weather_open  ON weather_records (end_time) WHERE end_time IS NULL;

-- ─────────────────────────────────────────────────────────────────────────────
-- Heatmap history — one row per camera per ~minute bucket of summed density,
-- so the heatmap page can aggregate over an arbitrary time range / weather.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS heatmap_snapshots (
    id           BIGSERIAL    PRIMARY KEY,
    stream_id    VARCHAR(64)  NOT NULL,
    bucket_start TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    rows         INTEGER      NOT NULL,
    cols         INTEGER      NOT NULL,
    grid         JSONB        NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_heatmap_stream_time ON heatmap_snapshots (stream_id, bucket_start DESC);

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
