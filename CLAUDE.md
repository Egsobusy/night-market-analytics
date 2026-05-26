# CLAUDE.md - Night Market Analytics System (DeepStream Optimized)

## 1. System Architecture & Complete Pipeline
- **Video Input**: Local MP4 files or Live RTSP Streams managed via MediaMTX.
- **AI Processing (NVIDIA DeepStream Pipeline)**:
  - `nvstreammux`: Batching multiple video streams together.
  - `nvinfer` (Primary GIE): Runs YOLO26/RT-DETR compiled as a TensorRT INT8/FP16 `.engine` for people detection.
  - `nvmultiobjecttracker`: Low-level tracking using native **ByteTrack** (`libnvds_nvmultiobjecttracker.so`).
  - `nvinfer` (Secondary GIE): Secondary model for Age/Gender classification on detected pedestrian crops.
  - `nvds_osd`: Draws bounding boxes, tracking IDs, user lines, and heatmaps on VRAM.
  - `nvmsgbroker`: Sends real-time metadata (IN/OUT event, demographics, coordinates) via MQTT/Kafka to FastAPI.
- **Backend (FastAPI)**: Receives MQTT/Kafka events -> Saves to PostgreSQL -> Broadcasts via WebSockets.
- **Frontend (ReactJS)**: Live Monitoring Dashboard (RTSP Stream), BI Dashboard (Charts), and Operations Dashboard (Dynamic Canvas Heatmap).

## 2. Directory Structure to Initialize
- `deepstream_app/` : Contains C/C++ or Python DeepStream source, configs (`pgie_config.txt`, `sgie_config.txt`, `tracker_config.yml`).
- `backend/` : FastAPI app, database models, and MQTT/Kafka consumers.
- `frontend/` : ReactJS visualization dashboards.
- `docker/` : Dockerfiles (DeepStream development container requires NVIDIA Container Toolkit).

## 3. Core Automation Commands
- Run DeepStream Pipeline: `deepstream-app -c deepstream_app/source_config.txt`
- Start Backend: `uvicorn backend.main:app --reload`