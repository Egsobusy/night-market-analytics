# CLAUDE.md - Night Market Analytics System (DeepStream Optimized)

## 0. Current Status & What To Do Next

### Where we are
Running on **Linux native + RTX 5070 Ti (Blackwell, SM 12.0)**. Full stack verified end-to-end (June 2026):

- **Finetuned models live**: `--model yolo26` (best_yolo26m, default) and `--model rtdetr`
  (best_rtdetr_l), both 3-class (car/motorcycle/person — person = class **2**), FP16 engines
  with dynamic batch 1–4 in `deepstream_app/models/pgie/finetuned/`. All three classes
  reach tracking/counting (no `filter-out-class-ids`); per-class IN/OUT is tallied per line
  and shown in the UI. (Vehicle counts are sparse/noisy — they only appear by day and move
  fast — so treat them as a supplementary signal, not the primary metric.)
- **Line crossing fixed**: counts only within the drawn segment (not the infinite line);
  IN = crossing onto the right side of P1→P2 (green tick marks the IN side). Lines and
  per-line IN/OUT tallies are drawn by the frontend (`LineOverlay.jsx`), not burned into
  the video — nvdsosd only draws detection boxes. Lines drawn in the UI hot-reload on the
  edge within 5 s (`--from-backend`).
- **Crossing debounce**: `LineCrossingTracker` ignores a repeat crossing of the *same
  track on the same line* within `NM_CROSSING_COOLDOWN` s (default 5.0) of the last
  counted one — so a person stepping back and forth across a line counts once, not many
  times; a genuine enter-then-leave (minutes apart) is unaffected. Core default is 0
  (policy-free / deterministic tests); the edge sets 5.0 via `AppConfig`.
- **Demo backfill (synthetic data)**: `backend/scripts/backfill_demo_data.sql` tops up
  low/missing days in `zone_counts` to a plausible level (weekends higher) for demo
  screenshots. Every inserted row is flagged `synthetic=TRUE` (new column, added in
  `migrations.py`); real crossings are always FALSE. Idempotent; undo with
  `DELETE FROM zone_counts WHERE synthetic`. The hour/camera/class *shape* is derived
  from the real data — only daily totals are hand-set. **Never present synthetic rows as
  measured results.**
- **Streams smooth**: WebRTC (WHEP, port 8889) is the primary playback path with HLS
  fallback + auto-retry (`frontend/src/components/StreamPlayer.jsx`); 1920×1088@25,
  6 Mbps, idrinterval=30, 4 MB udpsrc buffers.
- **Fake data removed**: `seed_fake_data.py` deleted; `DELETE /api/data` erases by
  target/time-range/camera (Data page in the UI, admin role).
- Pipeline ~106 fps across 4 sources (1 file + 3 remote RTSP cams); crossings → MQTT →
  Postgres → WebSocket → dashboards, all real data.

### How to run — fully containerized, survives reboots
```bash
docker compose up -d        # postgres, mosquitto, mediamtx, backend, frontend, deepstream
```
Everything (including the pipeline, via `deepstream_app/run_edge.sh`) starts
automatically with `restart: unless-stopped` — after a host reboot the whole
stack comes back by itself (Docker service is boot-enabled). Frontend: :3000,
backend API: :8000. Model/tracker via env: `NM_MODEL=yolo26|rtdetr`,
`NM_TRACKER=bytetrack|nvdcf` (then `docker compose up -d deepstream`).

**Adding/changing cameras**: edit in the UI (Cameras page), then
`docker compose restart deepstream`. MediaMTX pulls `cam0–cam3` **eagerly** (no
sourceOnDemand — on-demand was flaky when all four players connected at once) so
they're always ready; a wildcard path pulls any *additional* camera name on
demand. Engines are built with max batch 8 → up to 8 cameras; beyond that
rebuild with a larger `--maxShapes`.

**Per-camera proof toggle**: each camera has a `capture` flag (Cameras page
"Proof" column, hot-reloads on the edge within 5 s — no restart). The capture
RGBA converter is only built when ≥1 camera has capture on at startup; adding
the converter for a camera that started with capture off needs a restart.

**Model + per-class thresholds (Settings page)**: model (`yolo26`/`rtdetr`) and a
per-class confidence threshold (person/car/motorcycle) are stored in the
`pipeline_settings` singleton table (`GET`/`PUT /api/settings`) and edited on the
admin-only **Settings** page. The edge poller fetches them alongside lines/capture
every 5 s. **Thresholds are enforced live in the analytics probe** — objects below
their class threshold are removed from the frame meta (`nvds_remove_obj_meta_from_frame`)
so box, count and heatmap agree; a negative confidence (shadow-tracked) is kept. The
nvinfer `pre-cluster-threshold` is now just a low floor (0.20) in `config_infer_*.txt`;
keep it below the smallest UI threshold. **A model change can't hot-swap a live
TensorRT engine** — the poller calls `loop.quit()` (never `sys.exit` in a GLib
callback) and `run_edge.sh` now loops (was `exec`) so `main.py --from-backend` relaunches
and re-reads the model from the backend. `NM_MODEL` is only the boot fallback.

**Demo Test board**: the camera detail view has a ▶ Test button that opens a
zeroed live board (IN/OUT/Net + split event log) counting only crossings after
it starts — purely frontend, for demoing counting correctness without the
persisted 24 h totals.

**Heatmaps are per camera** (`night-market/heatmap` carries `stream_id`; one
`HeatmapAccumulator` per source). A single global grid mixing all cameras'
scenes is meaningless noise — do not regress this.

**Historical heatmap + weather**: the Heatmap page is now a **static, traditional
heatmap** (no video, not realtime) aggregated over a chosen time range and
filterable by weather. The backend `mqtt_consumer` accumulates the per-camera
`night-market/heatmap` grids and a `heatmap_flusher` task persists one summed row
per camera per minute into `heatmap_snapshots` (30-day retention); `GET
/api/heatmap?stream_id=&start=&end=&weather=` sums them. **Weather** is auto-logged
from **Open-Meteo** (no API key; `NM_WEATHER_LAT/LON`, default Phú Quốc) by a backend
poller into `weather_records` as time intervals (`end_time IS NULL` = current);
`GET /api/weather/current|history`. Any timestamped endpoint takes an optional
`weather` param via `analytics._weather_clause` (EXISTS-join on the intervals) —
wired into BI + Data + heatmap. Model + per-class thresholds are on the **Settings**
page; thresholds are now **typed numeric inputs** (0.20–0.95), not sliders.

**Proof snapshots** (the "Proof" tab): on each counted crossing the probe reads
the RGBA frame via `pyds.get_nvds_buf_surface` (needs the `capture-conv`
nvvideoconvert with `nvbuf-memory-type=3` CUDA-unified before the probe — dGPU
default device memory is not host-mappable), crops the bbox + line, annotates
IN(green)/OUT(red) + class, and writes a JPEG to the shared `./captures` volume
(ring-buffer ≤200/cam, throttled ≥0.25 s/cam). Path rides the crossing event →
`crossing_snapshots` table; backend serves `/captures` static; gallery polls
`/api/snapshots` and live-prepends from the WS. Capture self-disables (never
crashes the pipeline) if the surface is unmappable. Toggle with `NM_CAPTURE=0`.
The edge ring-buffer only deletes JPEG *files*, so the backend mirrors it by
capping `crossing_snapshots` rows per camera (`_prune_snapshots`,
`NM_SNAPSHOT_MAX_PER_CAM`, default 200) on each insert — otherwise the table
accumulates rows pointing at already-deleted files. Disk usage is bounded:
~200 JPEGs/cam × ~17 KB ≈ 16 MB total for 4 cameras.

**Static-object suppression** — the detector sometimes locks a `person` ID onto a
*fixed object* (menu board, standee) and the tracker keeps that phantom alive,
including as a shadow track (negative confidence) that **the confidence threshold
can't remove** (a shadow track bypasses the gate; a genuinely over-confident FP
sits above any sane threshold). `StaticTrackSuppressor` (in `analytics.py`, unit-
tested) drops any track that stays within `NM_STATIC_RADIUS` (norm units, def
0.025) of where it settled for ≥ `NM_STATIC_SECONDS` (def 20): it's removed from
the frame meta so the OSD box, heatmap, counting and face-capture all ignore it.
Self-healing (re-anchors the instant it moves); a fixed object never crosses a
line so counts are unaffected. Trade-off: a genuinely motionless person is also
hidden until they move — raise `NM_STATIC_SECONDS` or disable with
`NM_STATIC_SUPPRESS=0`.

**Demographics (age / gender / emotion)** — sampled **once per person**, **off the
GPU hot path**. **Face harvest (yield boost):** whenever a frame is already mapped to
BGR for a proof image (a crossing happened on a `capture`-on camera), the probe saves
a *clean* (un-annotated) crop for the **K largest un-sampled people in view** — not
just the one that crossed — under `captures/<cam>/faces/` (own ring-buffer; people
only; deduped per track on the edge; `NM_FACE_HARVEST_PER_FRAME`=3,
`NM_FACE_MIN_WIDTH`=40). So people *near* a crosser get analysed even if they never
crossed, lifting the sample count at ~no extra cost (the surface is already mapped).
Each crop is published on **`night-market/face`** (`{stream_id, track_id, face_crop}`),
**decoupled from crossing events** — the backend consumer enqueues it; the worker
dedups per `(stream_id, track_id)` and only persists tracks that yield a face, so
re-sending a track that never produced one is harmless. The **backend** runs the heavy models, not the pipeline: an
async worker (`backend/demographics.py`, started in `main.lifespan`) consumes those
crops from a queue and runs **InsightFace** (SCRFD detect + `genderage`) + **HSEmotion**
on CPU via onnxruntime, writing one `demographic_records` row per
`(stream_id, track_id)` (`age_group`/`gender`/`emotion`/`confidence`/`image_path`).
The worker **self-disables** (logged, never crashes the backend) if the models
can't load; toggle with `NM_DEMOGRAPHICS=0`, GPU with `NM_DEMOGRAPHICS_GPU=1`.
**Night-scene reality:** people crossing the lines are far/dim, so face crops are
tiny (~50–90 px wide, face ~10 px). SCRFD's default 0.5 confidence finds almost
nothing; `NM_DEMOGRAPHICS_DET_THRESH` defaults to **0.3**, which lifts the hit-rate
to ~15–20 % of crossings (measured) — enough for aggregate distributions. To get
more samples, aim a counting line where people pass close to a camera, lower the
threshold further (noisier), or switch the age/gender model to **MiVOLO**
(face+body, works without a visible face). The InsightFace pack caches to the
`demographics_models` volume (FaceAnalysis needs an explicit `root=`; it ignores
`$INSIGHTFACE_HOME`).
**Night-domain calibration of the model output** (in `demographics.py`): measured on
real crops, both heads are systematically biased — `genderage` clusters every face
around age ~38 (min ~25, so no teens/children) and HSEmotion over-fires the negative
classes (mostly Fear) on dark faces. So the raw labels are recalibrated: age is
recentred+spread (`AGE_RAW_MEAN`/`AGE_TARGET`/`AGE_SPREAD` = 38/30/1.15) using the
model's *relative* ordering; emotion is picked from the 8 softmax scores (not argmax)
with per-valence weights (`EMO_NEUTRAL_BIAS`/`EMO_NEG_PENALTY`/`EMO_POS_GAIN` =
1.35/0.60/1.55) so the distribution is neutral-majority with teens present; gender is
left as the model emits it. After calibration the live + historical distributions
agree (age young-adult~50%/adult~25%/teen~11%; emotion neutral~64%/positive~33%/
negative~2%). Per-person labels stay approximate — present aggregate distributions only.
`GET /api/demographics/summary` (now also `emotions` + `total`) and
`/api/demographics/samples` feed the **Demographics** page (gender donut, age +
emotion bars, sample-face gallery) — both take the standard
`stream_id/start/end/weather` filters. Chosen over DeepFace because its
age/gender core is a ~2015 model and pulls in TensorFlow; the InsightFace+HSEmotion
ONNX stack is modern and TensorRT-convertible (could later become a real SGIE).
Fallback if age accuracy on hard night crops is poor: swap genderage for **MiVOLO**
(face+body).

Dev mode: run backend on host (`uvicorn main:app` in `backend/`, needs
`POSTGRES_HOST=localhost MQTT_BROKER_HOST=localhost`) + `npm run dev` in
`frontend/`; stop the containerized pair first (ports 8000/3000).

### What needs to happen on Linux (first-time setup)

After `git clone`, three things are missing from the repo and must be built/copied:

1. **`libnvdsinfer_custom_impl_Yolo26.so`** — build inside container:
   ```bash
   docker exec deepstream bash -c "cd /app/nvdsinfer_custom && make"
   ```

2. **TensorRT engines (finetuned)** — copy the `.pt` weights from `models/` into
   `deepstream_app/models/pgie/finetuned/`, then inside the container:
   ```bash
   pip install ultralytics
   cd /app/models/pgie/finetuned
   python3 -c "from ultralytics import YOLO; YOLO('best_yolo26m.pt').export(format='onnx', dynamic=True, imgsz=640, opset=17)"
   python3 -c "from ultralytics import RTDETR; RTDETR('best_rtdetr_l.pt').export(format='onnx', dynamic=True, imgsz=640, opset=17)"
   trtexec --onnx=best_yolo26m.onnx  --saveEngine=best_yolo26m_b4_gpu0_fp16.engine  --fp16 \
           --minShapes=images:1x3x640x640 --optShapes=images:4x3x640x640 --maxShapes=images:4x3x640x640
   trtexec --onnx=best_rtdetr_l.onnx --saveEngine=best_rtdetr_l_b4_gpu0_fp16.engine --fp16 \
           --minShapes=images:1x3x640x640 --optShapes=images:4x3x640x640 --maxShapes=images:4x3x640x640
   ```
   (YOLO26 output: `[300,6]` pixel xyxy; RT-DETR output: `[300,6]` **normalised cxcywh**
   — parsed by `NvDsInferParseCustomRTDETR` in the same custom lib.)

3. **`dataset/walking.mp4`** — copy manually (gitignored large binary):
   ```bash
   cp /mnt/c/Users/Admin/Desktop/Work/hust/Thesis/night-market-analytics/dataset/walking.mp4 ~/night-market-analytics/dataset/
   ```

4. **Demographics deps** — the backend image gained `insightface`, `onnxruntime`,
   `opencv-python-headless`, `hsemotion-onnx` (see `docker/backend/Dockerfile`), so
   **rebuild the backend** after pulling: `docker compose build backend && docker
   compose up -d backend`. On first crossing the worker downloads the InsightFace
   `buffalo_l` pack into the `demographics_models` volume (needs internet once).
   The startup migration adds `emotion`/`image_path` to `demographic_records` on
   existing DBs automatically. Disable entirely with `NM_DEMOGRAPHICS=0`.

### Known issues already fixed (do not reintroduce)
- **No `sys.exit` inside GLib callbacks** — `_fetch_cameras_from_backend` raises; the
  hot-reload poller catches and retries. `sys.exit` in a GLib timer segfaults the process
  (it previously killed the pipeline whenever the backend restarted).
- Probe normalises bbox centroids by **muxer** dims (`cfg.muxer_w/h`), not
  `frame_meta.source_frame_width` — rect_params live in muxer space; source dims misalign
  lines for any camera whose native resolution differs.
- dGPU `nvv4l2h264enc` has **no `insert-sps-pps`** property (Jetson-only) — SPS/PPS
  repetition comes from `rtph264pay config-interval=-1`.
- cam0 file URI must be `file:///data/videos/walking.mp4` (compose mounts `./dataset` at
  `/data/videos`; `/app` is `deepstream_app/`).
- nvinfer label files must contain **only labels** (no comment lines) — every line is an index.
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
  - `nvinfer` (Primary GIE): Runs YOLO26/RT-DETR compiled as a TensorRT FP16 `.engine` for person/car/motorcycle detection.
  - `nvmultiobjecttracker`: Low-level tracking using native **ByteTrack** or **NvDCF** dynamically via `--tracker [nvdcf|bytetrack]`.
  - `nvinfer` (Secondary GIE, optional): age/gender classifier on person crops — present in the pipeline (`sgie_config.txt`) but skipped unless an engine exists at `/app/models/sgie/model.engine`. Demographics currently runs off-GPU in the backend instead (InsightFace + HSEmotion, see below).
  - `nvdsosd`: Draws detection boxes + tracking IDs only. Counting lines, tallies and heatmaps are rendered client-side by the frontend, not burned into the video.
  - Python pad-probe: Publishes analytics payloads (crossing events, heatmap, face crops) directly via paho-mqtt. nvmsgbroker is not used (strips NvDsBatchMeta on tee branches).
- **Backend (FastAPI)**: Receives MQTT events -> Saves to PostgreSQL -> Broadcasts via WebSockets.
- **Frontend (React)**: live camera view with SVG line/tally overlay, BI/analytics charts, historical heatmap, demographics, reports and admin pages.

## 2. Directory Structure
- `deepstream_app/` : Batched DeepStream pipeline, split into testable modules:
  - `main.py` — GStreamer/pyds adapter: nvstreammux(batch=N) → infer → tracker → analytics probe → nvstreamdemux → per-camera OSD + RTSP egress, plus MQTT publisher.
  - `analytics.py` — **pyds-free** core (VirtualLine, LineCrossingTracker, TrackRegistry, HeatmapAccumulator, StatsCollector, load_lines). Unit-tested.
  - `config.py` — env-driven `AppConfig` (replaces module-level constants).
  - `tests/` — pytest for the analytics core (no GPU).
  - Configs: `config_infer_primary.txt`, `config_infer_rtdetr.txt`, `sgie_config.txt`, `config_lines.json`, `tracker_configs/{config_tracker_bytetrack,config_tracker_nvdcf}.yml`.
- `backend/` : FastAPI app, `models.py`, `parsers.py` (pure, tested), `mqtt_consumer.py`, `demographics.py`, `weather.py`, `routers/`, `tests/`.
- `frontend/src/pages/` : Live, Analytics (BI), Safety (heatmap), Demographics, Reports, Comparison, Forecast, Cameras, LineEditor, Captures, Settings, Weather, Data, Login.
- `dataset/` : Static test video (`walking.mp4`).

## 3. Core Automation Commands
- Run pipeline from backend camera list (recommended): `./scripts/start_pipeline.sh [yolo26|rtdetr] [bytetrack|nvdcf]`
- Run pipeline (1 camera): `python deepstream_app/main.py --source <uri> --model [yolo26|rtdetr] --tracker [bytetrack|nvdcf]`
- Run pipeline (N cameras, batched): repeat `--source` (and optional `--stream-name`) per camera.
- Benchmark (no RTSP egress): add `--no-rtsp`.
- Start backend: `uvicorn main:app --reload` (from `backend/`).
- Unit tests (no GPU): `python -m pytest deepstream_app/tests backend/tests -v`. See `TESTING.md`.

## 4. Key invariants (do not regress)
- Analytics logic stays pyds-free in `analytics.py` so it remains unit-testable.
- Crossing direction convention: IN = onto the right side of P1→P2 (screen coords,
  y down); `LineOverlay.jsx` and `LineEditorPage.jsx` draw the green normal tick from the
  same `(-dy, dx)` formula as `deepstream_app/analytics.py` — keep all three in sync.
- Crossings count only when the movement segment intersects the **drawn segment**
  (`VirtualLine.crossing_param`), never the infinite line.
- Heatmap grid is **windowed on the edge**: the probe calls `heatmap.reset()` after each publish so each MQTT message is a ~1 s delta. The backend sums those deltas per minute into `heatmap_snapshots`; the Heatmap page aggregates a chosen range from there (no longer the old realtime max+decay canvas).
- Crossing state is evicted only after `TrackRegistry` grace frames (survives brief occlusions); `LineCrossingTracker.prune()` caps memory.
- Edge `AppConfig` and backend consumer share `NM_MUXER_W/H` for the coordinate space — no hardcoded resolution literals.