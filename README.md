# Night Market Analytics

Real-time, on-site people counting and crowd analytics for night markets and
outdoor entertainment areas. A single NVIDIA DeepStream pipeline detects, tracks
and counts people across several cameras on one edge machine; the counts flow
through MQTT to a FastAPI backend, into PostgreSQL, and out to a React web
application over WebSocket. **All video is processed locally — only compact
events leave the pipeline.**

Built as a graduation thesis at the School of Information and Communications
Technology, Hanoi University of Science and Technology.

---

## Highlights

- **Edge, real-time, multi-camera** — ~100 fps across 4 cameras on a single GPU.
- **Finetuned detectors** — YOLO26-m (default, mAP@0.5 92.8 %) and RT-DETR-L
  (89.1 %), trained on a self-collected night-market dataset (3 classes:
  person · motorcycle · car). Interchangeable at runtime.
- **Segment-accurate directional counting** — a crossing is counted only when a
  person traverses the *drawn* line segment, with a consistent in/out direction
  and a per-track debounce against double-counting.
- **Hot-reloadable** — counting lines, detector, per-class thresholds and proof
  capture change on the running pipeline (≤ 5 s) without interrupting the streams.
- **Live + historical dashboards** — live monitoring, BI charts, calendar
  heatmap, weather-correlated traffic, comparison, short-term forecast,
  dwell-time, demographics, reports (CSV) and verifiable proof snapshots.
- **Off-hot-path demographics** — age / gender / emotion estimated on the backend
  (InsightFace + HSEmotion) without slowing the GPU pipeline.

---

## Architecture

```
 Cameras (RTSP / file)
        │
        ▼
 ┌──────────────────────────────────────────────┐
 │  deepstream  (NVIDIA GPU, one batched pass)    │
 │  nvstreammux → nvinfer (YOLO26 / RT-DETR,      │
 │  TensorRT FP16) → nvtracker (ByteTrack/NvDCF)  │
 │  → analytics pad-probe → nvstreamdemux →       │
 │    per-camera OSD → UDP/RTSP egress            │
 └───────────────┬───────────────┬────────────────┘
   crossings,    │               │  processed video
   heatmap,      │               ▼
   face crops    │        mediamtx  (RTSP 8554 · HLS 8888 · WebRTC 8889)
   (paho-mqtt)   │               │
                 ▼               │
            mosquitto  (MQTT 1883)
                 │               │
                 ▼               │
 ┌───────────────────────────┐   │
 │  backend  (FastAPI :8000)  │   │
 │  ─ MQTT consumer → DB      │   │
 │  ─ demographics worker     │   │  (InsightFace + HSEmotion, CPU)
 │  ─ weather poller          │   │
 │  ─ REST + WebSocket /ws    │   │
 └──────────┬─────────────────┘   │
            │ asyncpg              │
            ▼                      ▼
   postgres (:5432)        frontend  (React, :3000)
                           live video + dashboards
```

Analytics (crossings, density heatmap, harvested face crops) are published
directly from the Python pad-probe with `paho-mqtt`; the heavy demographic
models run as an asynchronous worker in the backend, never on the GPU hot path.

---

## Tech stack

| Layer        | Technology                                                        |
| ------------ | ----------------------------------------------------------------- |
| Vision       | NVIDIA DeepStream 7.1 · TensorRT (FP16) · GStreamer · pyds        |
| Detection    | YOLO26-m / RT-DETR-L (Ultralytics, finetuned) · ByteTrack / NvDCF |
| Demographics | InsightFace (SCRFD + genderage) · HSEmotion · onnxruntime         |
| Messaging    | MQTT (Eclipse Mosquitto)                                          |
| Backend      | FastAPI · SQLAlchemy 2.0 (async, asyncpg) · PostgreSQL            |
| Streaming    | MediaMTX (WebRTC / HLS / RTSP)                                    |
| Frontend     | React 18 · Vite · Recharts                                        |
| Packaging    | Docker Compose                                                    |

---

## Repository layout

```
night-market-analytics/
├── docker-compose.yml          ← 6 services (postgres, mosquitto, mediamtx,
│                                  backend, frontend, deepstream)
├── docker/                     ← per-service Dockerfiles + init.sql + configs
├── deepstream_app/             ← edge pipeline (mounted into the container)
│   ├── main.py                 ← GStreamer pipeline + analytics probe + MQTT
│   ├── analytics.py            ← framework-independent counting core (unit-tested)
│   ├── config.py               ← env-driven configuration
│   ├── config_infer_*.txt      ← nvinfer configs (YOLO26, RT-DETR)
│   ├── tracker_configs/        ← ByteTrack / NvDCF
│   ├── nvdsinfer_custom/        ← custom TensorRT output parser (C++)
│   └── tests/                  ← pytest for the counting core (no GPU needed)
├── backend/                    ← FastAPI app
│   ├── main.py · mqtt_consumer.py · demographics.py · models.py · schemas.py
│   └── routers/                ← analytics, settings, cameras, snapshots, …
├── frontend/                   ← React + Vite single-page app
│   └── src/pages/              ← Live, BI, Analytics, Comparison, Forecast,
│                                 Heatmap, Demographics, Reports, Proof, admin
└── scripts/                    ← helper scripts (start_pipeline.sh, …)
```

---

## Running it

> The system targets **Linux with an NVIDIA GPU**. It was developed and verified
> on Ubuntu with an RTX 5070 Ti, but runs on any reasonably recent NVIDIA GPU.

### Prerequisites

| Component                | Requirement                                            |
| ------------------------ | ------------------------------------------------------ |
| NVIDIA GPU + driver      | Recent GPU; driver new enough for DeepStream 7.1 / TRT |
| NVIDIA Container Toolkit | `nvidia-ctk` registered with Docker                    |
| Docker + Compose v2      | `docker compose` (no hyphen)                           |
| Internet (first run)     | Pulls base images and the InsightFace model pack once  |

### 1 · Start the stack

```bash
cp .env.example .env
docker compose up -d        # postgres, mosquitto, mediamtx, backend, frontend, deepstream
```

Every service is set to `restart: unless-stopped`, so the whole stack — including
the pipeline — comes back by itself after a reboot. The web app is then at
**http://localhost:3000** and the API at **http://localhost:8000**.

### 2 · First-time setup (one-off, per machine)

Three artifacts are not committed to the repository and must be produced once:

**a. Build the custom TensorRT output parser**

```bash
docker exec deepstream bash -c "cd /app/nvdsinfer_custom && make"
```

**b. Build the detector engines** — place the trained weights
(`best_yolo26m.pt`, `best_rtdetr_l.pt`) in `deepstream_app/models/pgie/finetuned/`,
then inside the container:

```bash
pip install ultralytics
cd /app/models/pgie/finetuned
python3 -c "from ultralytics import YOLO;  YOLO('best_yolo26m.pt').export(format='onnx', dynamic=True, imgsz=640, opset=17)"
python3 -c "from ultralytics import RTDETR; RTDETR('best_rtdetr_l.pt').export(format='onnx', dynamic=True, imgsz=640, opset=17)"
trtexec --onnx=best_yolo26m.onnx  --saveEngine=best_yolo26m_b4_gpu0_fp16.engine  --fp16 \
        --minShapes=images:1x3x640x640 --optShapes=images:4x3x640x640 --maxShapes=images:4x3x640x640
trtexec --onnx=best_rtdetr_l.onnx --saveEngine=best_rtdetr_l_b4_gpu0_fp16.engine --fp16 \
        --minShapes=images:1x3x640x640 --optShapes=images:4x3x640x640 --maxShapes=images:4x3x640x640
```

The engine is GPU-specific and cached afterwards.

**c. Provide a test video** (optional, for the file source `cam0`):

```bash
cp /path/to/walking.mp4 dataset/
```

### 3 · Add cameras and counting lines

Open the web app → **Cameras** to register RTSP sources, then **Line Editor** to
draw counting lines on each camera (they hot-reload onto the pipeline within a
few seconds). The **Settings** page (admin) selects the detector and per-class
confidence thresholds.

### Configuration

Most behaviour is controlled from the UI; the rest via environment variables in
`docker-compose.yml`, e.g. `NM_MODEL=yolo26|rtdetr`, `NM_TRACKER=bytetrack|nvdcf`,
`NM_DEMOGRAPHICS=0|1`, `NM_WEATHER_LAT` / `NM_WEATHER_LON`. See
`deepstream_app/config.py` for the full list.

### Tests

The counting core is pure Python and runs without a GPU:

```bash
python -m pytest deepstream_app/tests backend/tests -v
```

---

## What is included in this archive

This archive contains the **source code and configuration** only. To keep it
small, the following are deliberately excluded and must be obtained separately:

- **Trained model weights** (`*.pt`) and the compiled **TensorRT engines**
  (`*.engine`, `*.onnx`) — rebuild as in step 2, or download from the link the
  author provides alongside the submission.
- **Third-party libraries** (Python `venv`, Node `node_modules`) — installed
  automatically from `requirements.txt` / `package.json` and the Docker images.
- **Runtime data** — the test video, captured proof images and the database.

The system is not expected to run from this archive alone; the steps above
describe how to reconstruct a runnable deployment.

---

## License

First-party code in this repository is released under the MIT License. NVIDIA
DeepStream and TensorRT are used under the NVIDIA Software License Agreement
bundled with the base image; the third-party models retain their original
licenses.
