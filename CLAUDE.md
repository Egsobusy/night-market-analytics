# CLAUDE.md - Night Market Analytics System (DeepStream Optimized)

## 0. Current Status & What To Do Next

### Where we are
Running on **Linux native + RTX 5070 Ti (Blackwell, SM 12.0)**. Layers 1/1b/2 and the GPU pipeline are all working.

**Test results (Layer 3 end-to-end):**
- Layers 1, 1b, 2 — **pass**
- Pipeline enters PLAYING, ~1450 fps after TRT warmup — **pass**
- TC-DS-04: `night-market/events` (crossing IN/OUT) — **pass**
- TC-DS-05: `night-market/heatmap` (36×64 windowed grid) — **pass**
- TC-DS-06: `night-market/analytics` (per-object payloads) — **pass**
- TC-DS-08: RTSP egress — **not yet tested** (see fix below)
- DB row count, API endpoints, Frontend — **not yet verified**

### What to do next
1. Rebuild + restart (main.py changed):
   ```bash
   docker compose build deepstream && docker compose restart mediamtx deepstream
   ```
2. Run pipeline and test TC-DS-08 — after ~45s TRT warmup, open VLC:
   ```
   vlc rtsp://localhost:8554/cam0
   ```
3. Check DB while pipeline runs:
   ```bash
   docker exec postgres psql -U admin -d night_market -c 'select count(*) from tracking_events;'
   ```
4. Check API: `curl http://localhost:8000/api/traffic/timeline`
5. Start frontend: `nvm install 20 && cd frontend && npm install && npm run dev` → open `http://localhost:3000`

### What needs to happen on Linux (first-time setup)

After `git clone`, three things are missing from the repo and must be built/copied:

1. **`libnvdsinfer_custom_impl_Yolo26.so`** — build inside container:
   ```bash
   docker exec deepstream bash -c "cd /app/nvdsinfer_custom && make"
   ```

2. **TensorRT engine** — export YOLO26 to ONNX, then compile:
   ```bash
   # Inside container
   pip install ultralytics
   python3 -c "from ultralytics import YOLO; YOLO('yolo26n.pt').export(format='onnx')"
   # Then run trtexec as documented in TESTING.md §3.1
   ```

3. **`dataset/walking.mp4`** — copy manually (gitignored large binary):
   ```bash
   cp /mnt/c/Users/Admin/Desktop/Work/hust/Thesis/night-market-analytics/dataset/walking.mp4 ~/night-market-analytics/dataset/
   ```

### Known issues already fixed (do not reintroduce)
- `input-blob-name` and `async-mode` removed from `config_infer_primary.txt` (DS 7.1 rejects them).
- `nvurisrcbin` used for all sources (file:// and rtsp://) — do not revert to manual decode chain.
- `**/*.so` in `.gitignore` — compiled binaries must be built on the target machine.
- `NVIDIA_DISABLE_REQUIRE: "1"` in `docker-compose.yml` — required for Blackwell SM 12.0.
- TRT 10.8 installed via pip in `docker/deepstream/Dockerfile` — DS 7.1 ships TRT 10.3 which cannot compile for SM 12.0.
- **nvmsgbroker removed** — tee branch + GstBaseTransform COW copy strips NvDsBatchMeta; nvmsgconv produced empty payloads. Analytics now published directly from the Python probe via paho (`night-market/analytics`).
- **rtspclientsink removed** — MediaMTX's gortsplib has a hardcoded 60s RTSP session timeout; during TRT warmup (45s) the publish session was dropped and the flush propagated back through the pipeline, stalling the probe. Replaced with `udpsink` (fire-and-forget, never blocks) + `GstRtspServer` on port 8556. MediaMTX now pulls from `rtsp://deepstream:8556/<name>` and re-serves on 8554.

### Commit message rules (user preference)
- Lowercase, no trailing period, short and clear, English, no co-author line.

## 1. System Architecture & Complete Pipeline
- **Video Input**: Local MP4 files or Live RTSP Streams managed via MediaMTX.
- **AI Processing (NVIDIA DeepStream Pipeline)**:
  - `nvstreammux`: Batching multiple video streams together.
  - `nvinfer` (Primary GIE): Runs YOLO26/RT-DETR compiled as a TensorRT INT8/FP16 `.engine` for people detection.
  - `nvmultiobjecttracker`: Low-level tracking using native **ByteTrack** (`libnvds_nvmultiobjecttracker.so`) or **NvDCF** dynamically via `--tracker [nvdcf|bytetrack]`.
  - `nvinfer` (Secondary GIE): Secondary model for Age/Gender classification on detected pedestrian crops.
  - `nvds_osd`: Draws bounding boxes, tracking IDs, user lines, and heatmaps on VRAM.
  - Python pad-probe: Publishes analytics payloads (crossing events, heatmap, per-object) directly via paho-mqtt. nvmsgbroker is not used (strips NvDsBatchMeta on tee branches).
- **Backend (FastAPI)**: Receives MQTT events -> Saves to PostgreSQL -> Broadcasts via WebSockets.
- **Frontend (ReactJS)**: Live Monitoring Dashboard (RTSP Stream), BI Dashboard (Charts), and Operations Dashboard (Dynamic Canvas Heatmap).

## 2. Directory Structure
- `deepstream_app/` : Batched DeepStream pipeline, split into testable modules:
  - `main.py` — GStreamer/pyds adapter: nvstreammux(batch=N) → infer → tracker → analytics probe → nvstreamdemux → per-camera OSD + RTSP egress, plus MQTT publisher.
  - `analytics.py` — **pyds-free** core (VirtualLine, LineCrossingTracker, TrackRegistry, HeatmapAccumulator, StatsCollector, load_lines). Unit-tested.
  - `config.py` — env-driven `AppConfig` (replaces module-level constants).
  - `tests/` — pytest for the analytics core (no GPU).
  - Configs: `config_infer_primary.txt`, `sgie_config.txt`, `msgconv_config.txt`, `config_lines.json`, `tracker_configs/{config_tracker_bytetrack,config_tracker_nvdcf}.yml`.
- `backend/` : FastAPI app, `models.py`, `parsers.py` (pure, tested), `mqtt_consumer.py`, `tests/`.
- `frontend/` : ReactJS dashboards (LiveDashboard, BIDashboard, SafetyDashboard).
- `dataset/` : Static test video (`walking.mp4`).

## 3. Core Automation Commands
- Run pipeline (1 camera): `python deepstream_app/main.py --source <uri> --tracker [bytetrack|nvdcf]`
- Run pipeline (N cameras, batched): repeat `--source` (and optional `--stream-name`) per camera.
- Benchmark (no RTSP egress): add `--no-rtsp`.
- Start backend: `uvicorn main:app --reload` (from `backend/`).
- Unit tests (no GPU): `python -m pytest deepstream_app/tests backend/tests -v`. See `TESTING.md`.

## 4. Key invariants (do not regress)
- Analytics logic stays pyds-free in `analytics.py` so it remains unit-testable.
- Heatmap grid is **windowed**: probe calls `heatmap.reset()` after each publish (frontend does max+decay; a cumulative grid saturates).
- Crossing state is evicted only after `TrackRegistry` grace frames (survives brief occlusions); `LineCrossingTracker.prune()` caps memory.
- Edge `AppConfig` and backend consumer share `NM_MUXER_W/H` for the coordinate space — no hardcoded resolution literals.