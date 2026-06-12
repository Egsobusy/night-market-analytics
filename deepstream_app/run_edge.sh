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

echo "[run_edge] backend up — starting pipeline (model=$MODEL tracker=$TRACKER)"
exec python3 /app/main.py --from-backend --model "$MODEL" --tracker "$TRACKER"
