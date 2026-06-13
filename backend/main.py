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

from mqtt_consumer import consume
from routers import admin, analytics, cameras, snapshots, websocket

CAPTURE_DIR = os.environ.get("NM_CAPTURE_DIR", "/captures")

logging.basicConfig(
    format="%(asctime)s [%(levelname)-8s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(consume())
    log.info("MQTT consumer started")
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    log.info("MQTT consumer stopped")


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
app.include_router(snapshots.router, prefix="/api")
app.include_router(websocket.router)

# Serve the proof snapshot JPEGs written by the edge to the shared volume.
os.makedirs(CAPTURE_DIR, exist_ok=True)
app.mount("/captures", StaticFiles(directory=CAPTURE_DIR), name="captures")


@app.get("/health")
async def health():
    return {"status": "ok"}
