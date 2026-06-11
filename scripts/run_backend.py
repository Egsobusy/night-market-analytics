#!/usr/bin/env python3
"""
Windows-friendly backend launcher.

aiomqtt needs the selector event loop (the Windows default Proactor loop lacks
add_reader/add_writer).  The policy must be set BEFORE uvicorn creates its loop,
which `python -m uvicorn` does too early — so launch through this instead:

    python scripts/run_backend.py

On Linux/WSL (the real deployment) this is identical to running uvicorn directly.
Honors HOST/PORT and the usual POSTGRES_*/MQTT_BROKER_* env vars.
"""

import asyncio
import os
import sys

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

import uvicorn  # noqa: E402

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        loop="asyncio",
    )
