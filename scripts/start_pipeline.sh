#!/usr/bin/env bash
# Start the DeepStream pipeline inside the running `deepstream` container,
# loading cameras + counting lines from the backend API.
#
# Usage:
#   ./scripts/start_pipeline.sh [yolo26|rtdetr] [bytetrack|nvdcf]
#
# Prereqs: docker compose stack up, backend running on the host (port 8000).
set -euo pipefail

MODEL="${1:-yolo26}"
TRACKER="${2:-bytetrack}"

# The backend runs on the host; the container reaches it via the bridge gateway.
GATEWAY=$(docker network inspect night-market-analytics_night-market-net \
          --format '{{(index .IPAM.Config 0).Gateway}}')

docker exec deepstream pkill -f "main.py" 2>/dev/null && sleep 2 || true

echo "Starting pipeline: model=$MODEL tracker=$TRACKER backend=http://$GATEWAY:8000"
exec docker exec -e BACKEND_URL="http://$GATEWAY:8000" deepstream \
    python3 /app/main.py --from-backend --model "$MODEL" --tracker "$TRACKER"
