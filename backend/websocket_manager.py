import asyncio
import json
import logging
from typing import Any
from fastapi import WebSocket

log = logging.getLogger("ws-manager")


class ConnectionManager:
    """
    Manages all active WebSocket connections and provides a thread-safe
    broadcast method that can be called from any asyncio coroutine.
    """

    def __init__(self) -> None:
        self._connections: list[WebSocket] = []
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._connections.append(ws)
        log.info("WS client connected  (total=%d)", len(self._connections))

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._connections.remove(ws)
        log.info("WS client disconnected (total=%d)", len(self._connections))

    async def broadcast(self, message_type: str, data: Any) -> None:
        """Broadcast a typed envelope to all connected clients."""
        if not self._connections:
            return
        payload = json.dumps({"type": message_type, "data": data}, default=str)
        dead: list[WebSocket] = []
        async with self._lock:
            for ws in list(self._connections):
                try:
                    await ws.send_text(payload)
                except Exception:
                    dead.append(ws)
        for ws in dead:
            await self.disconnect(ws)


manager = ConnectionManager()
