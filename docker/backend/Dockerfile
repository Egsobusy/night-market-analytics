# FastAPI backend — MQTT consumer + REST + WebSocket + demographics worker
FROM python:3.11-slim

WORKDIR /app

# Build deps for insightface (compiles a C/Cython extension) + runtime libs for
# opencv-python-headless / onnxruntime (libglib, libgomp). build-essential is
# only needed at install time but the image stays simple keeping it.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential cmake \
        libglib2.0-0 libgomp1 libgl1 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ .

# InsightFace caches its downloaded model pack here; mount a volume to persist
# it across rebuilds (see docker-compose) so it isn't re-downloaded each start.
ENV INSIGHTFACE_HOME=/models/insightface

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
