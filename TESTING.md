# Testing Guide — Night Market Analytics

Layers, cheapest first. Layers 1–2 need no GPU; Layer 1b needs Docker (real
Mosquitto + Postgres) but no GPU; Layer 3 is the GPU video bring-up; Layer 4 is
the live RTSP camera.

> **Status:** Layers 1, 1b, 2 are automated and currently green (44 unit checks
> + 9 integration checks). Layers 3–4 require the DeepStream SDK + GPU and are
> run on the deployment host.

---

## Layer 1 — Unit tests (no GPU, no Docker)

All correctness-sensitive logic lives in pyds-free modules so it can be tested
deterministically on a laptop.

```bash
pip install -r requirements-dev.txt
python -m pytest deepstream_app/tests backend/tests -v
```

| Suite | File | Covers |
|-------|------|--------|
| Edge analytics | `deepstream_app/tests/test_analytics.py` | line-crossing direction, no-double-count, on-line guard, **occlusion-tolerant eviction**, **windowed heatmap reset**, bounded state, stats |
| Proof captures | `deepstream_app/tests/test_captures.py` | throttle, ring-buffer pruning, relative path storage |
| Backend parsers | `backend/tests/test_parsers.py` | nested/flat sensor shapes, **resolution-independent centroid**, missing-field defaults, crossing in/out |

These encode the Phase-1 correctness fixes — a regression here fails CI before
anything touches a GPU.

---

## Layer 1b — Backend integration test (real Mosquitto + Postgres, no GPU)

Exercises the entire non-GPU half end-to-end with real infrastructure, driven by
a mock-DeepStream MQTT publisher:

```
MQTT publish → mqtt_consumer → parsers (Pydantic) → PostgreSQL
                            └─→ WebSocket broadcast → client
REST API reflects the ingested data.
```

```bash
# 1. infra
docker compose up -d postgres mosquitto mediamtx
# 2. backend (Windows: use the launcher so aiomqtt gets the selector event loop)
python scripts/run_backend.py          # Linux/WSL: cd backend && uvicorn main:app --port 8000
# 3. drive it
python scripts/integration_test.py     # exit 0 = all checks passed
```

Asserts: crossing counts in `/api/zones`, demographics aggregation, traffic
timeline, and **all three WebSocket broadcast types** — including that the
heatmap broadcast is the grid array the frontend expects.

> **Windows note:** `aiomqtt` needs the selector event loop; the default Proactor
> loop raises `NotImplementedError: add_reader`. `scripts/run_backend.py` sets the
> right policy. On Linux/WSL this is a non-issue.

---

## Layer 2 — Static checks

```bash
python -m py_compile deepstream_app/main.py deepstream_app/analytics.py \
    deepstream_app/config.py backend/parsers.py backend/mqtt_consumer.py
```

`main.py` imports `pyds`/`Gst` (only present in the DeepStream container), so it
cannot be *imported* off-box — but `py_compile` validates its syntax anywhere.

---

## Layer 3 — End-to-end video bring-up (GPU host)

Goal: a populated dashboard from `dataset/walking.mp4`, no camera hardware.

### 3.0 Prerequisites — known environment gotchas

- **`pyds` is not in the base image.** The `7.1-gc-triton-devel` image ships the
  DeepStream GStreamer plugins but **not** the Python bindings. The Dockerfile
  now installs the matching wheel (DS 7.1 → pyds 1.2.0); rebuild with
  `docker compose build deepstream`. Verify: `docker exec deepstream python3 -c "import pyds"`.
- **Blackwell GPUs (RTX 50xx, sm_120).** DeepStream 7.1 (Aug 2024) predates
  Blackwell; `trtexec` may fail to build an engine for sm_120. If engine build
  errors on a 50-series card, you need a newer DeepStream image (7.2+/8.0) once
  available. `NVIDIA_DISABLE_REQUIRE=1` (already set) only bypasses the startup
  SM check, not TensorRT codegen.

### 3.0b Pipeline wiring smoke-test (no engine, no GPU inference)

Catches GStreamer wiring bugs (element/pad/link) before you invest in the engine:

```bash
docker exec -it deepstream python3 /scripts/pipeline_smoke.py
```

Builds the pipeline for 1 and 3 sources (and with RTSP egress) and tears it down
without entering PLAYING — so it needs no TensorRT engine. All cases should PASS.

### 3.1 Build the TensorRT engine (one-time per GPU)

The repo ships PyTorch weights (`models/best_yolo26m.pt`), not engines. Export
ONNX → build a **dynamic-batch** FP16 engine so one engine serves 1–3 cameras:

```bash
docker compose up -d postgres mosquitto mediamtx
docker compose up -d --build deepstream
docker exec -it deepstream bash

cd /app/nvdsinfer_custom && make && cd ..          # custom YOLO parser .so
python3 -c "from ultralytics import YOLO; YOLO('models/best_yolo26m.pt').export(format='onnx', dynamic=True, simplify=True)"
mv models/best_yolo26m.onnx models/pgie/finetuned/

trtexec --onnx=models/pgie/finetuned/best_yolo26m.onnx \
        --saveEngine=models/pgie/finetuned/best_yolo26m_b3_gpu0_fp16.engine \
        --fp16 \
        --minShapes=images:1x3x1088x1920 \
        --optShapes=images:3x3x1088x1920 \
        --maxShapes=images:3x3x1088x1920
```

Point `config_infer_primary.txt` `model-engine-file` at the built engine (and
flip to the finetuned `num-detected-classes=1` / `labels_nightmarket.txt` block).

### 3.2 Bring up the stack (correct order)

```bash
docker compose up -d postgres mosquitto mediamtx   # infra first
# backend (host)
cd backend && uvicorn main:app --host 0.0.0.0 --port 8000 --reload
# frontend (host)
cd frontend && npm install && npm run dev          # http://localhost:3000
```

### 3.3 Run the pipeline on the looping file

```bash
docker exec -it deepstream bash
while true; do
  python3 /app/main.py --source file:///data/videos/walking.mp4 \
      --tracker bytetrack --stream-name cam0
  echo "EOS — restarting"; sleep 1
done
```

### 3.4 Verify layer by layer (don't trust the dashboard first)

| # | Layer | Check | Pass criterion |
|---|-------|-------|----------------|
| 1 | Pipeline | `docker logs deepstream` | reaches `Pipeline PLAYING`; periodic `stats | fps=…` lines; `crossing | …` on crossings |
| 2 | MQTT | `mosquitto_sub -t 'night-market/#' -v` | all three channels publish |
| 3 | DB | `psql … -c 'select count(*) from tracking_events;'` | row counts grow |
| 4 | API | `curl localhost:8000/api/traffic/timeline` | non-empty JSON |
| 5 | Frontend | open `:3000` | HLS plays `cam0`; IN/OUT ticker moves; BI charts populate; heatmap renders |

### 3.5 Targeted correctness checks (validate the Phase-1 fixes live)

- **Heatmap windowing:** loop 20–30 min — the map tracks *current* crowd and
  does **not** saturate to all-red. (Pre-fix it latched red within minutes.)
- **Occlusion counting:** pick a clip where someone passes behind an object
  while crossing a line — counted exactly once; logs show no evict during the gap.
- **Line placement:** edit `config_lines.json` so a line sits across the real
  walking path; confirm IN/OUT increments match a manual count.

### 3.6 Benchmark mode (for the evaluation chapter)

```bash
# headless — isolates inference throughput from encode/RTSP egress
python3 /app/main.py --source file:///data/videos/walking.mp4 --no-rtsp
```

Read FPS / objects-per-frame from the periodic `stats |` log lines. Repeat with
2 and 3 `--source` copies of the file to produce a camera-count scaling table.

---

## Layer 4 — Live RTSP camera

Reuses Layer 3; the deltas are **liveness, latency, and reconnection**. The edge
now uses `nvurisrcbin` (hardware decode + built-in RTSP reconnect) for every
source, so live ingest needs no code changes — just point `--source` at a camera.

### 4.0 (Recommended first) Simulate a camera from the test video

Validate the entire RTSP code path **without** a real camera by re-streaming
`walking.mp4` to MediaMTX over RTSP, then pointing the pipeline at it:

```bash
# Push the file to MediaMTX as an RTSP stream (host needs ffmpeg; loops forever)
ffmpeg -re -stream_loop -1 -i dataset/walking.mp4 -c copy -f rtsp \
       rtsp://localhost:8554/teststream

# Run the pipeline against the simulated camera
docker exec -it deepstream python3 /app/main.py \
    --source rtsp://mediamtx:8554/teststream --stream-name cam0 --tracker nvdcf
```

If this works, the `nvurisrcbin` path, reconnect config, and live-source muxing
are all exercised — the only thing a real camera adds is the network.

### 4.1 Validate the real camera independently first

Before touching the pipeline, prove the URL decodes and note its properties:

```bash
ffprobe -rtsp_transport tcp "rtsp://<USER>:<PASS>@<CAM-IP>:554/<PATH>"
# or: gst-launch-1.0 rtspsrc location=... ! fakesink
```

Record resolution / FPS / codec. Settle credentials and transport (TCP is the
default here and is robust on lossy Wi-Fi).

### 4.2 Run the pipeline on the live camera

```bash
docker exec -it deepstream python3 /app/main.py \
    --source "rtsp://<USER>:<PASS>@<CAM-IP>:554/<PATH>" \
    --stream-name cam0 --tracker nvdcf
```

Tuning via env (see `deepstream_app/config.py`):
`NM_RTP_PROTOCOL=tcp|udp`, `NM_RTSP_LATENCY_MS`, `NM_RTSP_RECONNECT_INTERVAL_S`.

| Check | Pass criterion |
|-------|----------------|
| Liveness | `Pipeline PLAYING`; `stats | fps=…` matches camera FPS |
| Latency | glass-to-glass via WebRTC (`:8889/cam0`) is acceptable (HLS adds seconds — prefer WebRTC for the live demo) |
| Reconnect | unplug/replug the camera (or block it ~15 s): pipeline recovers on its own (no restart), logs show reconnect, other cameras keep running |
| Stall recovery | `NM_RTSP_RECONNECT_INTERVAL_S` forces a reconnect on a silent stall (socket open, no RTP) |

### 4.3 Multiple live cameras (batched)

```bash
docker exec -it deepstream python3 /app/main.py \
    --source "rtsp://<CAM-A>" --stream-name cam0 \
    --source "rtsp://<CAM-B>" --stream-name cam1 \
    --tracker nvdcf
```

Verify per-`source_id` separation all the way to the dashboard, and that one
camera disconnecting does **not** stall the others (live-mode bus handling +
`nvurisrcbin` reconnect).

### 4.4 Soak test

Run all cameras for a multi-hour session. Watch the `stats |` lines for FPS
stability and the crossing-state size for leaks (bounded by `prune()` + grace
eviction). Confirm a mid-run disconnect self-recovers.

---

## What is and isn't covered

| Layer | Status |
|-------|--------|
| 1 · Unit (analytics + captures + parsers) | ✅ automated, green (44 checks) |
| 1b · Backend integration (real MQTT+DB+WS) | ✅ automated, green (9 checks) |
| 2 · Static syntax | ✅ green |
| 3 · GPU video bring-up | ⚙️ manual on GPU host (smoke-test automatable) |
| 4 · Live RTSP camera | ⚙️ manual with a camera (or simulated via §4.0) |

The DeepStream pipeline (`main.py`) requires the SDK + GPU + a working engine, so
its runtime cannot be exercised in CI — the §3.0b smoke-test is the closest
offline check (validates wiring without an engine).
