# Night Market Analytics

Real-time, on-site people/vehicle counting and crowd analytics for night
markets. One NVIDIA DeepStream pipeline detects, tracks and counts across
several cameras on an edge machine; counts flow through MQTT to a FastAPI
backend, into PostgreSQL, and out to a React dashboard over WebSocket. All
video is processed locally — only compact events leave the pipeline.

Built as a graduation thesis at the School of Information and Communications
Technology, Hanoi University of Science and Technology.

## Stack

DeepStream (TensorRT, YOLO26 / RT-DETR, ByteTrack / NvDCF) → MQTT (Mosquitto)
→ FastAPI + PostgreSQL → React, with live video served via MediaMTX
(WebRTC / HLS). Demographics (age/gender/emotion) run off the GPU hot path in
the backend (InsightFace + HSEmotion).

## Quick start

```bash
cp .env.example .env
docker compose up -d
```

Web app: http://localhost:3000 · API: http://localhost:8000

First-time setup (building the TensorRT engines and custom parser), the full
architecture, and operational notes live in [`CLAUDE.md`](CLAUDE.md).

## Tests

The counting core is pure Python and runs without a GPU:

```bash
python -m pytest deepstream_app/tests backend/tests -v
```

See [`TESTING.md`](TESTING.md) for the full test plan, including GPU/live-camera checks.

## License

First-party code in this repository is released under the MIT License. NVIDIA
DeepStream and TensorRT are used under the NVIDIA Software License Agreement
bundled with the base image; third-party models retain their original licenses.
