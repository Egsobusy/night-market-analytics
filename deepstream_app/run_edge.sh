#!/usr/bin/env bash
# Container entrypoint for continuous operation: wait until the backend API is
# reachable, then run the pipeline. The compose restart policy re-runs this on
# crash or reboot, so the edge comes back by itself.
set -u

BACKEND="${BACKEND_URL:-http://backend:8000}"
MODEL="${NM_MODEL:-yolo26}"
TRACKER="${NM_TRACKER:-bytetrack}"

echo "[run_edge] waiting for backend at $BACKEND …"
until python3 - <<EOF
import sys, urllib.request
try:
    urllib.request.urlopen("$BACKEND/health", timeout=3)
except Exception:
    sys.exit(1)
EOF
do
    sleep 3
done

echo "[run_edge] backend up — starting pipeline (fallback model=$MODEL tracker=$TRACKER)"

# Loop so the pipeline relaunches on a clean exit. In --from-backend mode main.py
# re-reads the model from the backend each launch, so a model change (which can't
# hot-swap a live TensorRT engine) quits the loop and is picked up on relaunch.
# NM_MODEL is only the fallback when the settings fetch fails. The docker
# restart policy remains the outer fallback if this script itself dies.
while true; do
    python3 /app/main.py --from-backend --model "$MODEL" --tracker "$TRACKER"
    echo "[run_edge] pipeline exited (code=$?) — relaunching in 2s (model re-read from backend)"
    sleep 2
done
