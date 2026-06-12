# Test Plan — Night Market Analytics

**Project**: Night Market Analytics  
**Environment**: Windows 11 + WSL2 + RTX 5070 Ti  
**Date**: 2026-05-27

---

## 1 · Scope

This plan covers functional validation of the full pipeline from video
ingestion through MQTT telemetry, database persistence, REST API, WebSocket
broadcast, and all three React dashboards. Performance benchmarking and
multi-camera load tests are out of scope for this initial round.

---

## 2 · Environment checklist

Complete these before running any test cases.

| # | Check | Command | Expected |
|---|-------|---------|----------|
| E1 | WSL2 GPU passthrough | `nvidia-smi` (inside WSL2) | RTX 5070 Ti shown, driver ≥ 572 |
| E2 | NVIDIA Container Toolkit | `docker run --rm --gpus all nvidia/cuda:12.0-base-ubuntu22.04 nvidia-smi` | GPU visible inside container |
| E3 | Docker Compose v2 | `docker compose version` | v2.x |
| E4 | Python 3.11 on host | `python --version` | 3.11.x |
| E5 | Node 20 on host | `node --version` | v20.x |
| E6 | Test MP4 exists | `ls dataset/` | at least one `.mp4` file |
| E7 | `.env` file exists | `cat .env` | `POSTGRES_*` and `NVIDIA_VISIBLE_DEVICES` set |

---

## 3 · Test cases

### 3.1 Infrastructure (TC-INF)

**TC-INF-01 — Compose stack starts cleanly**

```bash
docker compose up -d postgres mosquitto mediamtx
docker compose ps
```

Pass: all three containers show `running` or `healthy`.

---

**TC-INF-02 — PostgreSQL schema initialised**

```bash
docker exec -it postgres psql -U admin -d night_market \
  -c "\dt" \
  -c "SELECT column_name, data_type FROM information_schema.columns WHERE table_name='tracking_events' ORDER BY ordinal_position;"
```

Pass: tables `tracking_events`, `demographic_records`, `zone_counts` present with correct columns.

---

**TC-INF-03 — Mosquitto reachable from host**

```bash
# Publish with retain flag (-r), then subscribe after
docker exec -it mosquitto mosquitto_pub -t test -m "ping" -r
docker exec -it mosquitto mosquitto_sub -t test -C 1
```

Pass: subscriber receives `ping`.

---

**TC-INF-04 — MediaMTX API alive**

```bash
curl http://localhost:9997/v3/paths/list
```

Pass: JSON response with `items` array.

---

### 3.2 DeepStream pipeline (TC-DS)

**TC-DS-00 — DeepStream container starts**

Run this once before any other TC-DS tests. Requires postgres, mosquitto, and mediamtx to already be healthy (TC-INF-01 passed).

```bash
docker compose up -d --build deepstream
docker compose ps deepstream
```

Pass: container shows `running`. Build may take a few minutes on first run.

---

**TC-DS-01 — Custom parser .so compiles**

```bash
docker exec -it deepstream bash -c "cd /app/nvdsinfer_custom && make"
```

Pass: `libnvdsinfer_custom_impl_Yolo26.so` produced with no errors.

---

**TC-DS-02 — TensorRT engine builds (FP16)**

```bash
docker exec -it deepstream bash -c "
  trtexec \
    --onnx=models/pgie/pretrained/yolo26n.onnx \
    --saveEngine=models/pgie/pretrained/yolo26n_b1_gpu0_fp16.engine \
    --fp16 \
    --minShapes=images:1x3x1088x1920 \
    --optShapes=images:1x3x1088x1920 \
    --maxShapes=images:1x3x1088x1920 \
    2>&1 | tail -20
"
```

Pass: `[TRT] Engine built in X.Xs` and `.engine` file exists.  
Note: takes 10–20 min on first run.

---

**TC-DS-03 — Pipeline starts on MP4 file**

```bash
docker exec -it deepstream python3 /app/main.py \
  --source file:///data/videos/walking.mp4 \
  --tracker bytetrack \
  --no-rtsp
```

Pass: log shows `Pipeline PLAYING`, then per-frame detection logs appear. No GStreamer errors.

---

**TC-DS-04 — Line-crossing events emitted to MQTT**

In a second terminal, subscribe before starting the pipeline:

```bash
docker exec -it mosquitto mosquitto_sub -t "night-market/events/#" -v
```

Then run TC-DS-03.

Pass: `night-market/events/in` and `night-market/events/out` messages appear, each containing `line_id`, `direction`, `track_id`, `timestamp`.

---

**TC-DS-05 — Heatmap frames emitted to MQTT**

```bash
docker exec -it mosquitto mosquitto_sub -t "night-market/heatmap" -v -C 3
```

Run TC-DS-03 in parallel.

Pass: 3 JSON payloads received, each with `rows=36`, `cols=64`, `grid` array, within 30 s of pipeline start (published every 30 frames at ~30 fps).

---

**TC-DS-06 — Analytics payloads emitted via nvmsgbroker**

```bash
docker exec -it mosquitto mosquitto_sub -t "night-market/analytics" -v -C 5
```

Pass: 5 DeepStream MINIMAL schema JSON payloads received with `sensor`, `object`, `bbox` keys.

---

**TC-DS-07 — Pipeline starts on RTSP source** *(skip if no camera available)*

```bash
docker exec -it deepstream python3 /app/main.py \
  --source rtsp://<camera-ip>:<port>/stream \
  --tracker nvdcf \
  --stream-name cam0
```

Pass: pipeline reaches PLAYING, live frames visible at `rtsp://localhost:8554/cam0`.

---

**TC-DS-08 — RTSP egress to MediaMTX**

```bash
docker exec -it deepstream python3 /app/main.py \
  --source file:///data/videos/walking.mp4 \
  --tracker bytetrack \
  --stream-name cam0
```

Open in VLC: `rtsp://localhost:8554/cam0`

Pass: annotated video stream visible with bounding boxes and track IDs.

---

**TC-DS-09 — ByteTrack vs NvDCF tracker switch**

Run TC-DS-03 once with `--tracker bytetrack`, once with `--tracker nvdcf`.

Pass: both complete without error; NvDCF log shows DCF-related initialisation lines.

---

### 3.3 FastAPI backend (TC-API)

**TC-API-01 — Backend starts**

```bash
cd backend
uvicorn main:app --port 8000 --reload
```

Pass: `Application startup complete.` in logs, MQTT consumer connects: `MQTT subscribed → night-market/#`.

---

**TC-API-02 — Health endpoint**

```bash
curl http://localhost:8000/health
```

Pass: `{"status":"ok"}`

---

**TC-API-03 — Data ingestion (run after TC-DS-03 with pipeline live)**

```bash
# Wait 60 s for data to accumulate, then:
curl "http://localhost:8000/api/traffic/hourly" | python -m json.tool
curl "http://localhost:8000/api/traffic/timeline?minutes=5" | python -m json.tool
curl "http://localhost:8000/api/demographics/summary" | python -m json.tool
curl "http://localhost:8000/api/zones" | python -m json.tool
curl "http://localhost:8000/api/analytics/dwell" | python -m json.tool
curl "http://localhost:8000/api/analytics/peaks" | python -m json.tool
```

Pass: all return non-empty JSON arrays or objects (not `[]` / `{}`).

---

**TC-API-04 — WebSocket connection and message receipt**

Open browser DevTools console on `http://localhost:3000`, then run:

```js
const ws = new WebSocket("ws://localhost:8000/ws");
ws.onmessage = e => console.log(JSON.parse(e.data));
```

While the pipeline is running.

Pass: `{type: "crossing", data: {...}}` and `{type: "heatmap", data: {...}}` messages appear within 30 s.

---

### 3.4 React frontend (TC-FE)

Start frontend: `cd frontend && npm run dev` → open `http://localhost:3000`

---

**TC-FE-01 — Live Dashboard loads**

Navigate to `/`.

Pass:
- Navbar shows green "Live" dot (WS connected)
- HLS video player present (may show spinner until DeepStream publishes to MediaMTX)
- "Total IN", "Total OUT", "Net Occupancy" stat cards rendered at 0

---

**TC-FE-02 — Live Dashboard ticker updates**

With pipeline running and line-crossing events flowing.

Pass: event rows appear in the ticker log (timestamp · IN/OUT badge · line name · source), counter increments in real time.

---

**TC-FE-03 — HLS player plays stream**

With pipeline running and `--stream-name cam0`.

Pass: annotated video plays in the browser at `http://localhost:8888/cam0/index.m3u8` embedded in the player.

---

**TC-FE-04 — BI Dashboard charts render**

Navigate to `/bi`.

Pass: all 6 panels visible — Gender Pie, Age Group Pie, Hourly Stacked Bar, Per-Minute Line, Dwell Scatter, Peak Radar. None show a blank or error state (data may be sparse on short test videos; partial data is acceptable).

---

**TC-FE-05 — Safety Dashboard heatmap updates**

Navigate to `/safety`.

Pass:
- Canvas fills the viewport with dark background
- Coloured cells appear and decay over time as heatmap frames arrive
- Peak and Σ density counters update

---

**TC-FE-06 — Navigation between pages**

Click all three nav links in sequence.

Pass: route changes without page reload; WS status dot remains green throughout.

---

## 4 · Known limitations for this test round

| Item | Notes |
|------|-------|
| No trained SGIE model | `demographic_records` table will be empty; Pie charts will show no data. Not a bug — requires a compiled age/gender engine. |
| MP4 file ends → EOS | Pipeline exits on EOS. Use the shell restart loop from README §5.1 for sustained testing. |
| RTX 5070 Ti (Blackwell) | If `trtexec` fails with `Unsupported SM`, verify TensorRT version inside container: `python3 -c "import tensorrt; print(tensorrt.__version__)"`. Needs TRT 10+. |
| HLS latency ~3 s | Expected — LL-HLS still buffers 3 segments before first play. |

---

## 5 · Pass / fail summary sheet

| TC | Name | Status | Notes |
|----|------|--------|-------|
| E1–E7 | Environment checks | | |
| INF-01 | Compose stack starts | | |
| INF-02 | DB schema | | |
| INF-03 | Mosquitto reachable | | |
| INF-04 | MediaMTX API | | |
| DS-00 | DeepStream container starts | | |
| DS-01 | Parser .so compiles | | |
| DS-02 | TRT engine builds | | |
| DS-03 | Pipeline on MP4 | | |
| DS-04 | Crossing → MQTT | | |
| DS-05 | Heatmap → MQTT | | |
| DS-06 | Analytics nvmsgbroker | | |
| DS-07 | Pipeline on RTSP | | |
| DS-08 | RTSP → MediaMTX | | |
| DS-09 | Tracker switch | | |
| API-01 | Backend starts | | |
| API-02 | Health endpoint | | |
| API-03 | Data endpoints non-empty | | |
| API-04 | WebSocket messages | | |
| FE-01 | Live Dashboard loads | | |
| FE-02 | Ticker updates | | |
| FE-03 | HLS player | | |
| FE-04 | BI charts render | | |
| FE-05 | Heatmap canvas | | |
| FE-06 | Navigation | | |
