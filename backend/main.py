"""
Night Market Analytics — FastAPI Backend
"""

import asyncio
import logging
import sys
from contextlib import asynccontextmanager

# Windows dev hosts default to the Proactor event loop, which lacks the
# add_reader/add_writer support aiomqtt needs.  Force the selector loop on
# Windows.  No-op on Linux/WSL (the real deployment target).
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from demographics import worker as demographics_worker
from migrations import run_migrations
from mqtt_consumer import consume, heatmap_flusher
from routers import admin, analytics, cameras, settings, snapshots, weather, websocket
from weather import poll as weather_poll

CAPTURE_DIR = os.environ.get("NM_CAPTURE_DIR", "/captures")

logging.basicConfig(
    format="%(asctime)s [%(levelname)-8s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await run_migrations()
    except Exception as exc:  # noqa: BLE001 — never block startup on a migration hiccup
        log.warning("Schema migrations failed: %s", exc)
    tasks = [
        asyncio.create_task(consume()),
        asyncio.create_task(heatmap_flusher()),
        asyncio.create_task(weather_poll()),
        asyncio.create_task(demographics_worker()),
    ]
    log.info("Background tasks started: MQTT consumer, heatmap flusher, weather poller, demographics worker")
    yield
    for t in tasks:
        t.cancel()
    for t in tasks:
        try:
            await t
        except asyncio.CancelledError:
            pass
    log.info("Background tasks stopped")


app = FastAPI(title="Night Market Analytics", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(analytics.router, prefix="/api")
app.include_router(cameras.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(settings.router, prefix="/api")
app.include_router(weather.router, prefix="/api")
app.include_router(snapshots.router, prefix="/api")
app.include_router(websocket.router)

# Serve the proof snapshot JPEGs written by the edge to the shared volume.
os.makedirs(CAPTURE_DIR, exist_ok=True)
app.mount("/captures", StaticFiles(directory=CAPTURE_DIR), name="captures")


@app.get("/health")
async def health():
    return {"status": "ok"}
