#!/usr/bin/env bash
# MANUAL pipeline start (development) — the deepstream compose service
# normally runs the pipeline automatically via run_edge.sh.
#
# Use this when you commented out the service `command:` for manual control,
# or to try a different model/tracker without editing compose:
#   ./scripts/start_pipeline.sh [yolo26|rtdetr] [bytetrack|nvdcf]
set -euo pipefail

MODEL="${1:-yolo26}"
TRACKER="${2:-bytetrack}"

# Backend runs as a compose service on the same network.
BACKEND_URL="${BACKEND_URL:-http://backend:8000}"

docker exec deepstream pkill -f "main.py" 2>/dev/null && sleep 2 || true

echo "Starting pipeline: model=$MODEL tracker=$TRACKER backend=$BACKEND_URL"
exec docker exec -e BACKEND_URL="$BACKEND_URL" deepstream \
    python3 /app/main.py --from-backend --model "$MODEL" --tracker "$TRACKER"
