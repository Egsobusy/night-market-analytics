# Night Market Analytics

End-to-end crowd analytics for an urban night market.
A single NVIDIA DeepStream 7.1 pipeline runs YOLO26 detection, ByteTrack /
NvDCF tracking, and a secondary age/gender classifier on RTSP or MP4 sources;
emits per-object metadata over MQTT; persists it to PostgreSQL through an
async FastAPI consumer; and renders three live React dashboards.

The pipeline is **zero-copy on the GPU** from H.264 NAL units through
detection, tracking, classification, OSD overlay, and re-encode — frames
never traverse the PCIe bus or hit the CPU until the encoded RTSP egress.

---

## 1 · System architecture

```
                ┌────────────────────────────────────────────────────────────────┐
                │                       HOST (Windows + WSL2)                   │
                │                                                                │
   MP4 / RTSP   │   ┌──────────────────────────────────────────────────────┐    │
   ───────────► │   │                  deepstream  (NVIDIA GPU)            │    │
                │   │  uridecodebin → nvstreammux → nvinfer(PGIE,YOLO26)   │    │
                │   │     → nvtracker(ByteTrack|NvDCF) → nvinfer(SGIE)     │    │
                │   │     → nvvideoconvert → nvdsosd ──► (pad probe)       │    │
                │   │                                  │                   │    │
                │   │              ┌───────────────────┴──────────┐        │    │
                │   │   tee ───► A │ nvvideoconvert → nvv4l2h264  │        │    │
                │   │              │  → rtph264pay → rtspclientsink├──────┐│    │
                │   │              └──────────────────────────────┘       ││    │
                │   │              │ nvmsgconv → nvmsgbroker (MQTT)──────┐ ││    │
                │   │           B  └─────────────────────────────────────│ ││    │
                │   └────────────────────────────────────────────────────│─││────┤
                │                                                        │ ││    │
                │   ┌──────────┐  ┌──────────┐  ┌─────────────────┐     │ ││    │
                │   │ mosquitto│◄─┤ deepstream MQTT publishers    │◄────┘ ││    │
                │   │  :1883   │  └──────────┘                            ││    │
                │   │  :9001 ws│                                          ││    │
                │   └────┬─────┘                                          ││    │
                │        │  night-market/analytics                        ││    │
                │        │  night-market/events/{in,out}                  ││    │
                │        │  night-market/heatmap                          ││    │
                │        ▼                                                ││    │
                │   ┌──────────────────┐    ┌──────────────────┐          ││    │
                │   │   backend        │    │   mediamtx       │◄─────────┘│    │
                │   │   FastAPI :8000  │    │  RTSP   :8554    │           │    │
                │   │   ─ aiomqtt      │    │  HLS    :8888    │           │    │
                │   │   ─ SQLAlchemy   │    │  WebRTC :8889    │           │    │
                │   │   ─ WebSocket /ws│    │  SRT    :8890    │           │    │
                │   └────────┬─────────┘    └────────┬─────────┘           │    │
                │            │ asyncpg               │ HLS / WebRTC        │    │
                │            ▼                       ▼                     │    │
                │   ┌──────────────────┐    ┌──────────────────┐           │    │
                │   │  postgres :5432  │    │  frontend :3000  │◄──────────┘    │
                │   │  tracking_events │    │  React + Recharts│                │
                │   │  demographic_…   │    │  HLS.js player   │                │
                │   │  zone_counts     │    │  Canvas heatmap  │                │
                │   └──────────────────┘    └──────────────────┘                │
                │                                                                │
                └────────────────────────────────────────────────────────────────┘
```

### 1.1 Zero-copy GPU metadata path

All buffers inside the DeepStream pipeline are `NvBufSurface` references
allocated in unified device memory.  No element copies pixels to host
memory until the H.264 encoder produces a CPU-side packet for RTSP egress.

| Stage                       | Memory layout              | Lives on |
| --------------------------- | -------------------------- | -------- |
| `uridecodebin` → NVDEC      | `NvBufSurface (NV12)`      | GPU      |
| `nvstreammux`               | Batched `NvBufSurface`     | GPU      |
| `nvinfer` (PGIE — YOLO26)   | TensorRT FP16 engine       | GPU      |
| `nvtracker`                 | DCF / Byte association     | GPU      |
| `nvinfer` (SGIE — Age/Gender) | TensorRT FP16 engine     | GPU      |
| `nvvideoconvert`            | CUDA colour-conv kernel    | GPU      |
| `nvdsosd` (`process-mode=0`) | OSD render                | GPU/CPU‡ |
| **Pad probe**               | `NvDsBatchMeta` view       | CPU read-only on metadata, **never on pixels** |
| `nvv4l2h264enc`             | NVENC bitstream            | GPU → CPU once at encode |
| `rtspclientsink`            | RTP packetiser             | CPU |

‡ The OSD renders into the same `NvBufSurface` it received; the
metadata it walks (bounding boxes, track IDs, classifier attributes)
is the *only* thing the pad probe touches from Python — pixel data
never leaves VRAM until the encoder.

### 1.2 Two-channel MQTT telemetry

| Channel              | Producer                 | Topic                          | QoS | Schema                                                                       |
| -------------------- | ------------------------ | ------------------------------ | --- | ---------------------------------------------------------------------------- |
| Per-object detection | `nvmsgconv → nvmsgbroker` | `night-market/analytics`       | 0   | `PAYLOAD_DEEPSTREAM_MINIMAL` (sensor, object, bbox, classifier attributes)   |
| Line crossing        | `paho-mqtt` from probe   | `night-market/events/{in,out}` | 1   | `{ line_id, direction, track_id, source_id, timestamp }`                     |
| Density heatmap      | `paho-mqtt` from probe   | `night-market/heatmap`         | 0   | `{ frame, timestamp, rows, cols, grid[36][64] }`                             |

The line-crossing and heatmap channels are emitted from the pad probe in
**Python** because they require state that DeepStream's stock analytics
plugin cannot express (custom directed-vector cross product, per-track
sign-flip history, decaying density grid).

---

## 2 · Project tree

```
night-market-analytics/
├── README.md                              ← (this file)
├── docker-compose.yml                     ← 4 services on night-market-net
├── .env.example                           ← POSTGRES_*, NVIDIA_VISIBLE_DEVICES
│
├── docker/
│   ├── deepstream/Dockerfile              ← FROM nvcr.io/nvidia/deepstream:7.1-gc-triton-devel
│   ├── mosquitto/mosquitto.conf           ← listeners 1883 (MQTT) + 9001 (WS)
│   ├── postgres/init.sql                  ← creates tracking_events, demographic_records, zone_counts
│   └── mediamtx/mediamtx.yml              ← RTSP:8554, HLS:8888 (LL-HLS), WebRTC:8889
│
├── deepstream_app/                        ← mounted at /app inside deepstream container
│   ├── main.py                            ← GStreamer pipeline + pad probe + MQTT publisher
│   ├── config_infer_primary.txt           ← nvinfer PGIE (YOLO26, FP16, cluster-mode=4)
│   ├── sgie_config.txt                    ← nvinfer SGIE (age/gender classifier)
│   ├── msgconv_config.txt                 ← per-sensor metadata for nvmsgconv
│   ├── config_lines.json                  ← virtual line-crossing definitions (normalised coords)
│   ├── tracker_configs/
│   │   ├── config_tracker_bytetrack.yml   ← two-pass IoU cascade (default)
│   │   └── config_tracker_nvdcf.yml       ← DCF + Kalman + IoU fallback
│   ├── nvdsinfer_custom/
│   │   ├── nvdsinfer_custom_impl_Yolo26.cpp ← custom bbox parser (NMS-free + classic heads)
│   │   └── Makefile                       ← builds libnvdsinfer_custom_impl_Yolo26.so
│   └── models/
│       ├── labels_coco80.txt              ← 80 COCO classes (pretrained YOLO26)
│       ├── labels_nightmarket.txt         ← single class: person (finetuned)
│       ├── pgie/{pretrained,finetuned}/   ← .engine + .cache (gitignored)
│       └── sgie/{pretrained,finetuned}/   ← age/gender engines (gitignored)
│
├── backend/                               ← runs on host: uvicorn backend.main:app
│   ├── requirements.txt
│   ├── database.py                        ← async engine + sessionmaker (asyncpg)
│   ├── models.py                          ← SQLAlchemy 2.0 Mapped classes
│   ├── schemas.py                         ← Pydantic v2 schemas
│   ├── websocket_manager.py               ← broadcast manager (asyncio.Lock)
│   ├── mqtt_consumer.py                   ← aiomqtt → DB + WS broadcast
│   ├── main.py                            ← FastAPI app, lifespan starts MQTT task
│   └── routers/
│       ├── analytics.py                   ← /api/traffic, /api/demographics, /api/zones, /api/analytics/*
│       └── websocket.py                   ← /ws
│
├── frontend/                              ← runs on host: npm run dev
│   ├── package.json                       ← React 18 + Vite 6 + Recharts + HLS.js
│   ├── vite.config.js                     ← proxies /api and /ws to :8000
│   ├── index.html
│   └── src/
│       ├── main.jsx
│       ├── App.jsx                        ← BrowserRouter + shared WS hook
│       ├── index.css                      ← dark theme tokens
│       ├── api/http.js                    ← axios client
│       ├── hooks/useWebSocket.js          ← auto-reconnect WS hook
│       ├── components/Navbar.jsx
│       └── pages/
│           ├── LiveDashboard.jsx          ← HLS player + IN/OUT terminal ticker
│           ├── BIDashboard.jsx            ← 6 Recharts panels (pie · stacked bar · dual-axis · scatter · radar)
│           └── SafetyDashboard.jsx        ← Canvas thermal heatmap with decay loop
│
└── dataset/                               ← bind-mounted into deepstream at /data/videos:ro
```

---

## 3 · Prerequisites

| Component                | Version                    | Notes                                                       |
| ------------------------ | -------------------------- | ----------------------------------------------------------- |
| NVIDIA GPU               | Compute capability ≥ 6.1   | Tested on Ampere / Ada                                      |
| NVIDIA driver            | ≥ 535                      | WSL2 driver on Windows host                                 |
| NVIDIA Container Toolkit | latest                     | `nvidia-ctk` registered with Docker                         |
| Docker / Compose         | 24+ / v2                   | `docker compose` (no hyphen)                                |
| Python                   | 3.11                       | host backend                                                |
| Node                     | 20 LTS                     | host frontend                                               |
| WSL2 distribution        | Ubuntu 22.04               | required for the DeepStream container on Windows hosts      |

---

## 4 · One-time setup

```powershell
# 1. Clone and prepare environment
git clone https://github.com/Egsobusy/night-market-analytics.git
cd night-market-analytics
Copy-Item .env.example .env

# 2. Place a test video (any .mp4) into ./dataset
mkdir -Force dataset
# e.g. Copy-Item C:\path\to\crowd.mp4 dataset\sample.mp4

# 3. Bring the infrastructure up
docker compose up -d postgres mosquitto mediamtx
docker compose up -d --build deepstream
```

**Compile the TensorRT engine** (one-time per GPU; cached afterwards):

```bash
docker exec -it deepstream bash
cd /app

# 4a. Build the YOLO26 custom parser .so
cd nvdsinfer_custom && make && cd ..

# 4b. Export the ONNX (only needed once)
python3 -c "from ultralytics import YOLO; YOLO('yolo26n.pt').export(format='onnx', dynamic=False, simplify=True)"
mv yolo26n.onnx models/pgie/pretrained/

# 4c. Build the FP16 engine
trtexec --onnx=models/pgie/pretrained/yolo26n.onnx \
        --saveEngine=models/pgie/pretrained/yolo26n_b1_gpu0_fp16.engine \
        --fp16 \
        --minShapes=images:1x3x1088x1920 \
        --optShapes=images:1x3x1088x1920 \
        --maxShapes=images:1x3x1088x1920
```

**Backend + frontend** (run on the host alongside the containers):

```powershell
# Terminal 1 — backend
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:POSTGRES_HOST="localhost"
$env:MQTT_BROKER_HOST="localhost"
uvicorn main:app --host 0.0.0.0 --port 8000 --reload

# Terminal 2 — frontend
cd frontend
npm install
npm run dev   # http://localhost:3000
```

---

## 5 · Deployment execution

### 5.1 Run the pipeline on a local MP4 file (looping)

```bash
# inside the deepstream container
docker exec -it deepstream bash

# Loop a file forever using GStreamer's multifilesrc-style URI, or simply
# replay the file in a watch-loop:
python3 /app/main.py \
    --source file:///data/videos/sample.mp4 \
    --tracker bytetrack \
    --stream-name cam0
```

To make the file replay on EOS, wrap the launch in a shell loop:

```bash
while true; do
    python3 /app/main.py \
        --source file:///data/videos/sample.mp4 \
        --tracker bytetrack \
        --stream-name cam0
    echo "EOS — restarting in 1 s"
    sleep 1
done
```

The processed feed is republished as RTSP at
`rtsp://localhost:8554/cam0` and as low-latency HLS at
`http://localhost:8888/cam0/index.m3u8` — both surface in the React Live
Dashboard.

### 5.2 Run the pipeline on a live RTSP camera

```bash
docker exec -it deepstream bash

python3 /app/main.py \
    --source rtsp://192.168.1.42:554/Streaming/Channels/101 \
    --tracker nvdcf \
    --stream-name cam0
```

`nvdcf` is recommended for live cameras with mild motion blur or
occlusion; `bytetrack` is the default for high-throughput dense scenes.

### 5.3 Multiple sources (single batched pipeline)

Repeat `--source` (and optionally `--stream-name`) — **one** process batches all
cameras through a single `nvstreammux` (batch-size = camera count) and one GPU
context, then splits them back out per camera with `nvstreamdemux` for separate
RTSP egress paths:

```bash
python3 /app/main.py \
    --source rtsp://cam-A/stream --stream-name cam0 \
    --source rtsp://cam-B/stream --stream-name cam1 \
    --tracker nvdcf
```

This is preferred over one-process-per-camera: it shares a single inference and
tracking pass across streams instead of N independent pipelines with batch-size 1.

> **Engine requirement:** the TensorRT engine must be built with a dynamic batch
> whose `maxShapes` batch ≥ the number of cameras (see §4c / `TESTING.md`).
> `main.py` sets `nvinfer batch-size` to the `--source` count at runtime.

The Mosquitto broker, FastAPI consumer, and React frontend multiplex all sources
automatically — every payload carries the originating `source_id` / `sensor.id`
set in `msgconv_config.txt`.

### 5.4 Model & detection thresholds (UI — applied live)

The detection **model** and a **per-class confidence threshold** are controlled from
the **Settings** page in the dashboard (sidebar → *Management → Settings*, admin only).
The backend stores them as the single source of truth and the edge pipeline picks them
up automatically — no env-var edit, no manual `docker compose restart`.

| Control                       | How it applies                                                                                   |
| ----------------------------- | ------------------------------------------------------------------------------------------------ |
| **Per-class threshold** (person / car / motorcycle) | **Live, within ~5 s.** The analytics probe drops any detection below its class threshold — the box, count and heatmap all disappear together. Lower = higher recall (more boxes); higher = higher precision. Range 0.20–0.95. |
| **Model** (`yolo26` ↔ `rtdetr`) | **Automatic reload (~30–45 s).** A TensorRT engine can't be hot-swapped on a running pipeline, so saving a model change cleanly relaunches the edge (`run_edge.sh` loop) which re-reads the model on startup. Streams reconnect after TRT warmup. |

Turning it **on/off**:

- The threshold gate is *on* whenever a threshold > 0 is set (the default). To
  effectively disable it for a class, drag its slider to the minimum (0.20) — only the
  nvinfer floor then applies.
- `NM_MODEL=yolo26|rtdetr` in `docker-compose.yml` is now only a **boot fallback**, used
  when the backend has no settings row yet or is unreachable at startup. The Settings
  page overrides it once the backend is reachable.
- The raw thresholds also exist in `deepstream_app/config_infer_*.txt` as a low floor
  (`pre-cluster-threshold=0.20`); keep that floor below the smallest UI threshold so the
  UI stays authoritative.

Equivalent via the API:

```bash
curl localhost:8000/api/settings                                   # current settings
curl -X PUT localhost:8000/api/settings \
     -H 'Content-Type: application/json' \
     -d '{"model":"rtdetr","thr_person":0.5}'                      # apply
```

### 5.5 Stop and tear down

```powershell
# Stop the pipeline (inside the container)
# Ctrl-C in the python3 terminal — pad probe and MQTT client shut down cleanly.

# Tear down the stack
docker compose down              # keep volumes
docker compose down -v           # also wipe postgres/mosquitto data
```

---

## 6 · CLI reference

```
python3 main.py [-h]
                --source URI [--source URI ...]
                [--stream-name NAME ...]
                [--tracker {bytetrack,nvdcf}]
                [--no-rtsp]
                [--lines PATH]
```

| Flag             | Default                       | Description                                                                |
| ---------------- | ----------------------------- | -------------------------------------------------------------------------- |
| `--source`       | *(required, repeatable)*      | `file:///` or `rtsp://` URI. Repeat once per camera; all are batched.      |
| `--stream-name`  | `cam0, cam1, …`               | RTSP egress path per source: `rtsp://mediamtx:8554/<name>`. Repeat to match.|
| `--tracker`      | `bytetrack`                   | Selects `tracker_configs/config_tracker_<name>.yml`                        |
| `--no-rtsp`      | `False`                       | Replace RTSP egress with `fakesink` (benchmarking)                         |
| `--lines`        | `config_lines.json`           | Override the virtual-line definition file                                  |

Runtime tuning is via environment variables (see `deepstream_app/config.py`):
`NM_MUXER_W/H`, `NM_HEATMAP_ROWS/COLS/INTERVAL`, `NM_EVICT_GRACE_FRAMES`,
`NM_MAX_TRACK_STATE`, `NM_STATS_INTERVAL_S`, `NM_ENC_BITRATE`.

---

## 7 · Data model

| Table                  | Written by                          | Read by                                                                   |
| ---------------------- | ----------------------------------- | ------------------------------------------------------------------------- |
| `tracking_events`      | `nvmsgconv` payloads via FastAPI    | `/api/analytics/dwell` (uses MIN/MAX `event_time` per `(stream, track)`)  |
| `demographic_records`  | SGIE attributes in `nvmsgconv`      | `/api/demographics/summary`, joined into `/api/analytics/dwell`           |
| `zone_counts`          | `night-market/events/{in,out}`      | `/api/traffic/hourly`, `/api/traffic/timeline`, `/api/zones`              |

Heatmap grids **are** persisted: the backend sums the per-camera
`night-market/heatmap` deltas into one `heatmap_snapshots` row per camera
per minute (30-day retention). The Heatmap page is a static, historical view —
`GET /api/heatmap?stream_id=&start=&end=&weather=` aggregates a chosen range,
optionally restricted to a weather type.

**Weather** is auto-recorded from Open-Meteo (free, no API key — set the market
location with `NM_WEATHER_LAT` / `NM_WEATHER_LON`, default Phú Quốc). The backend
poller logs each weather type as a time interval in `weather_records`
(`end_time IS NULL` = current); `GET /api/weather/current` and
`/api/weather/history` expose them, and most analytics endpoints accept an
optional `weather=` filter (used by the Heatmap, BI and Data pages).

---

## 8 · REST + WebSocket surface

| Method | Path                          | Description                                                            |
| ------ | ----------------------------- | ---------------------------------------------------------------------- |
| GET    | `/health`                     | Liveness probe                                                         |
| GET    | `/api/traffic/hourly`         | Hourly IN/OUT counts from `zone_counts` (param: `hours`, default 24)   |
| GET    | `/api/traffic/timeline`       | Per-minute IN/OUT (param: `minutes`, default 60)                       |
| GET    | `/api/demographics/summary`   | Best-confidence gender + age aggregates per unique track               |
| GET    | `/api/zones`                  | Aggregated counts by `(zone_id, direction)`                            |
| GET    | `/api/analytics/dwell`        | Per-track dwell duration, joined with best demographic                 |
| GET    | `/api/analytics/peaks`        | Hourly peak crowd counts + placeholder weather/event factors           |
| WS     | `/ws`                         | Typed envelopes: `{type: "analytics" \| "crossing" \| "heatmap", data}` |

---

## 9 · Troubleshooting

| Symptom                                                   | Cause / Fix                                                                                                |
| --------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| `Could not create element 'nvtracker'`                    | DeepStream plugin path not exported. Inside container: `export GST_PLUGIN_PATH=/opt/nvidia/deepstream/deepstream/lib/gst-plugins:$GST_PLUGIN_PATH` |
| `Pipeline failed to enter PLAYING state` on RTSP source   | Camera URI unreachable from the container. Test with `gst-launch-1.0 rtspsrc location=... ! fakesink`.     |
| `model-engine-file not found`                             | Compile the `.engine` first (see §4). Engine is GPU-specific — rebuild on each host.                       |
| HLS player shows black frame                              | MediaMTX needs ~3 segments before serving. Wait 3 s after pipeline reaches PLAYING.                        |
| `aiomqtt.MqttError: [Errno 111] Connection refused`       | Mosquitto not up yet, or `MQTT_BROKER_HOST` env var points at wrong target. Backend retries every 5 s.     |
| `psql: error: no pg_hba.conf entry`                       | Custom `POSTGRES_USER` in `.env` but `init.sql` already ran with the default. Wipe with `docker compose down -v` and bring back up. |
| Empty Recharts panels                                     | No tracking data yet, or schemas drifted. Confirm `docker logs deepstream` shows `crossing |` lines.       |

---

## 10 · Licensing

NVIDIA DeepStream is redistributed under the NVIDIA Software License
Agreement bundled with the base image.  All first-party code in this
repository is released under the MIT License unless a directory
contains its own `LICENSE` file.
