import { useEffect, useRef, useState, useCallback } from "react";

const WS_URL = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`;
const RECONNECT_MS = 3000;

export default function useWebSocket(onMessage) {
  const [status, setStatus] = useState("connecting");
  const wsRef     = useRef(null);
  const timerRef  = useRef(null);
  const cbRef     = useRef(onMessage);
  cbRef.current   = onMessage;

  const connect = useCallback(() => {
    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen  = () => setStatus("open");
    ws.onclose = () => {
      setStatus("reconnecting");
      timerRef.current = setTimeout(connect, RECONNECT_MS);
    };
    ws.onerror = () => ws.close();
    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        cbRef.current?.(msg);
      } catch {
        // ignore non-JSON pings
      }
    };
  }, []);

  useEffect(() => {
    connect();
    return () => {
      clearTimeout(timerRef.current);
      wsRef.current?.close();
    };
  }, [connect]);

  return status;
}
