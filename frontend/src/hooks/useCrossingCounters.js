import { useEffect, useRef, useState } from "react";
import { fetchTrafficSummary } from "../api/http";

const MAX_LOGS = 200;

export const emptyCounts = (classIds) => ({
  in: 0, out: 0,
  by_class: Object.fromEntries(classIds.map(c => [c, { in: 0, out: 0 }])),
});

// Add a single crossing into a counts object (returns a fresh copy)
function addCrossing(counts, cls, dir) {
  const next = {
    in: counts.in + (dir === "in" ? 1 : 0),
    out: counts.out + (dir === "out" ? 1 : 0),
    by_class: { ...counts.by_class },
  };
  const c = next.by_class[cls] || { in: 0, out: 0 };
  next.by_class[cls] = {
    in: c.in + (dir === "in" ? 1 : 0),
    out: c.out + (dir === "out" ? 1 : 0),
  };
  return next;
}

// Owns per-camera, per-line, event-log and demo-test counters from one WS feed.
export default function useCrossingCounters(wsMsg, classIds) {
  const [logs, setLogs]     = useState([]);
  const [perCam, setPerCam] = useState({});
  const [perLine, setPerLine] = useState({});
  const [test, setTest] = useState({ active: false, cam: null, since: 0, counts: emptyCounts(classIds), logs: [] });
  const testRef = useRef(test); testRef.current = test;

  // Seed today's totals from the database so counters survive a page reload.
  useEffect(() => {
    fetchTrafficSummary({ hours: 24 }).then(r => {
      const seeded = {};
      r.data.forEach(row => {
        const base = emptyCounts(classIds);
        base.in = row.in; base.out = row.out;
        Object.entries(row.by_class || {}).forEach(([cls, v]) => {
          base.by_class[cls] = { in: v.in, out: v.out };
        });
        seeded[row.stream_id] = base;
      });
      setPerCam(seeded);
    }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!wsMsg || wsMsg.type !== "crossing") return;
    const d = wsMsg.data;
    const cls = d.class || "person";
    const ts = new Date().toLocaleTimeString("en-US", { hour12: false });
    const entry = { time: ts, direction: d.direction, line: d.line_id, src: d.stream_id, cls };
    setLogs(prev => { const next = [...prev, entry]; return next.length > MAX_LOGS ? next.slice(-MAX_LOGS) : next; });
    setPerCam(prev => ({
      ...prev,
      [d.stream_id]: addCrossing(prev[d.stream_id] || emptyCounts(classIds), cls, d.direction),
    }));
    setPerLine(prev => {
      const key = `${d.stream_id}:${d.line_id}`;
      return { ...prev, [key]: addCrossing(prev[key] || emptyCounts(classIds), cls, d.direction) };
    });
    // Demo test session — accumulate only for the camera under test, live
    const t = testRef.current;
    if (t.active && t.cam === d.stream_id) {
      setTest(prev => ({
        ...prev,
        counts: addCrossing(prev.counts, cls, d.direction),
        logs: [...prev.logs, entry].slice(-MAX_LOGS),
      }));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wsMsg]);

  const startTest = (camName) =>
    setTest({ active: true, cam: camName, since: Date.now(), counts: emptyCounts(classIds), logs: [] });
  const stopTest = () => setTest(t => ({ ...t, active: false }));

  // {line_id: {in, out}} for one camera — feeds the per-line overlay labels
  const lineCountsFor = (camName) => {
    const out = {};
    Object.entries(perLine).forEach(([key, val]) => {
      if (key.startsWith(`${camName}:`)) out[key.slice(camName.length + 1)] = val;
    });
    return out;
  };

  return { logs, perCam, perLine, test, startTest, stopTest, lineCountsFor };
}
