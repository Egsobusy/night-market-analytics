#!/usr/bin/env python3
"""
Backend integration test — exercises the whole non-GPU half of the system with
REAL infrastructure (Mosquitto + Postgres + the FastAPI backend), driven by a
mock DeepStream publisher.  Validates everything the recent refactor touched:

    MQTT publish ─► mqtt_consumer ─► parsers (Pydantic) ─► PostgreSQL
                                  └─► WebSocket broadcast ─► client
    REST API queries reflect the ingested data.

Prerequisites (see TESTING.md):
    docker compose up -d postgres mosquitto mediamtx
    cd backend && (MQTT_BROKER_HOST=localhost POSTGRES_HOST=localhost) \
        uvicorn main:app --host 0.0.0.0 --port 8000

Run:
    python scripts/integration_test.py
Exit code 0 = all assertions passed.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time

import httpx
import paho.mqtt.client as mqtt
import websockets

MQTT_HOST = "localhost"
MQTT_PORT = 1883
API = "http://localhost:8000"
WS = "ws://localhost:8000/ws"

PREFIX = "night-market"
PASS, FAIL = "\033[32mPASS\033[0m", "\033[31mFAIL\033[0m"
_results: list[tuple[bool, str]] = []


def check(cond: bool, label: str) -> None:
    _results.append((bool(cond), label))
    print(f"  [{PASS if cond else FAIL}] {label}")


# ── Mock DeepStream publisher ────────────────────────────────────────────────

def make_publisher() -> mqtt.Client:
    cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="mock-deepstream")
    cli.connect(MQTT_HOST, MQTT_PORT, 60)
    cli.loop_start()
    return cli


def pub(cli: mqtt.Client, topic: str, payload: dict, qos: int = 0) -> None:
    cli.publish(topic, json.dumps(payload), qos=qos).wait_for_publish(timeout=5)


def analytics_msg(track_id: int, sensor: str, gender: str, age: str) -> dict:
    return {
        "sensor": {"id": sensor},
        "object": {"id": track_id,
                   "bbox": {"topleftx": 100, "toplefty": 200,
                            "bottomrightx": 300, "bottomrighty": 600}},
        "analyticsModule": {"gender": gender, "age_group": age, "attr_confidence": 0.9},
    }


def crossing_msg(direction: str, line: str, track_id: int, src: int) -> dict:
    return {"line_id": line, "direction": direction, "track_id": track_id,
            "source_id": src, "timestamp": time.time()}


def heatmap_msg(rows: int = 4, cols: int = 4) -> dict:
    grid = [[0] * cols for _ in range(rows)]
    grid[1][2] = 7
    return {"frame": 30, "timestamp": time.time(), "rows": rows, "cols": cols, "grid": grid}


def publish_burst(cli: mqtt.Client) -> None:
    """All publishes (synchronous paho) — run in an executor so the event loop
    stays free to service the WebSocket recv()."""
    for i, (g, a) in enumerate([("male", "adult"), ("female", "young-adult"),
                                ("male", "senior"), ("female", "adult"),
                                ("male", "child")]):
        pub(cli, f"{PREFIX}/analytics", analytics_msg(100 + i, "cam0", g, a))
    for tid in (1, 2, 3):
        pub(cli, f"{PREFIX}/events/in", crossing_msg("in", "entrance-main", tid, 0), qos=1)
    pub(cli, f"{PREFIX}/events/out", crossing_msg("out", "entrance-main", 9, 0), qos=1)
    pub(cli, f"{PREFIX}/heatmap", heatmap_msg())


# ── Main flow ────────────────────────────────────────────────────────────────

async def run() -> int:
    # 0. Backend reachable?
    try:
        r = httpx.get(f"{API}/health", timeout=5)
        check(r.status_code == 200 and r.json().get("status") == "ok", "backend /health ok")
    except Exception as exc:  # noqa: BLE001
        print(f"  Backend not reachable at {API}: {exc}")
        print("  Start it first (see TESTING.md / this file's docstring).")
        return 1

    cli = make_publisher()

    # 1. Connect the WS client FIRST and let it register, then publish (off the
    #    event loop) so broadcasts land while the client is listening.
    ws_msgs: list[dict] = []
    loop = asyncio.get_event_loop()
    try:
        async with websockets.connect(WS, open_timeout=5) as ws:
            await asyncio.sleep(1.0)                       # ensure registered backend-side
            await loop.run_in_executor(None, publish_burst, cli)
            end = time.monotonic() + 5.0
            while time.monotonic() < end:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=max(0.1, end - time.monotonic()))
                    ws_msgs.append(json.loads(raw))
                except asyncio.TimeoutError:
                    break
    except Exception as exc:  # noqa: BLE001
        print(f"  (ws error: {exc})")

    cli.loop_stop()
    cli.disconnect()
    print(f"  (debug: ws received {len(ws_msgs)} msgs, types={[m.get('type') for m in ws_msgs]})")
    await asyncio.sleep(1.0)

    # 2. WebSocket assertions
    types = {m.get("type") for m in ws_msgs}
    check("crossing" in types, "WS received a 'crossing' broadcast")
    check("heatmap" in types, "WS received a 'heatmap' broadcast")
    hm = next((m for m in ws_msgs if m.get("type") == "heatmap"), None)
    check(hm is not None and isinstance(hm.get("data"), list) and isinstance(hm["data"][0], list),
          "WS heatmap 'data' is the grid array (not the envelope)")

    # 3. REST assertions
    zones = httpx.get(f"{API}/api/zones", timeout=10).json()
    in_total = sum(z["total"] for z in zones if z["zone_id"] == "entrance-main" and z["direction"] == "in")
    out_total = sum(z["total"] for z in zones if z["zone_id"] == "entrance-main" and z["direction"] == "out")
    check(in_total >= 3, f"/api/zones entrance-main IN >= 3 (got {in_total})")
    check(out_total >= 1, f"/api/zones entrance-main OUT >= 1 (got {out_total})")

    timeline = httpx.get(f"{API}/api/traffic/timeline?minutes=60", timeout=10).json()
    check(len(timeline) >= 1 and any(p["in"] > 0 for p in timeline), "/api/traffic/timeline has IN counts")

    demo = httpx.get(f"{API}/api/demographics/summary?hours=24", timeout=10).json()
    check(sum(demo.get("gender", {}).values()) >= 1, f"/api/demographics gender populated ({demo.get('gender')})")
    check(sum(demo.get("age_groups", {}).values()) >= 1, f"/api/demographics age populated ({demo.get('age_groups')})")

    # 4. Summary
    passed = sum(1 for ok, _ in _results if ok)
    total = len(_results)
    print(f"\n{'='*52}\n  {passed}/{total} checks passed\n{'='*52}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
