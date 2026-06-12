/**
 * LineOverlay — SVG overlay drawing the counting lines on top of a video.
 *
 * Direction convention (must match deepstream_app/analytics.py):
 *   a track crossing onto the RIGHT side of the directed line P1→P2
 *   (screen coordinates, y down) counts as IN; the other way is OUT.
 * The green tick at the midpoint points toward the IN side.
 */
export default function LineOverlay({ lines, camId, counts }) {
  if (!lines || lines.length === 0) return null;
  const uid = `arr-${camId}`;
  return (
    <svg
      style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none", zIndex: 1 }}
      overflow="visible"
    >
      <defs>
        <marker id={uid} markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
          <path d="M0,0 L0,6 L6,3 z" fill="#4f8ef7" opacity="0.9" />
        </marker>
        <marker id={`${uid}-in`} markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
          <path d="M0,0 L0,6 L6,3 z" fill="#38a169" opacity="0.95" />
        </marker>
      </defs>
      {lines.map((l, i) => {
        const mx = (l.x1 + l.x2) / 2, my = (l.y1 + l.y2) / 2;
        // Normal (-dy, dx) points to the IN side; ~5% of frame size long.
        const dx = l.x2 - l.x1, dy = l.y2 - l.y1;
        const len = Math.max(Math.hypot(dx, dy), 1e-6);
        const nx = -dy / len, ny = dx / len;
        const tipX = mx + nx * 0.05, tipY = my + ny * 0.05;
        const c = counts?.[l.line_id];
        return (
          <g key={i}>
            <line
              x1={`${l.x1 * 100}%`} y1={`${l.y1 * 100}%`}
              x2={`${l.x2 * 100}%`} y2={`${l.y2 * 100}%`}
              stroke="#4f8ef7" strokeWidth="2.5" opacity="0.9"
              markerEnd={`url(#${uid})`}
            />
            <line
              x1={`${mx * 100}%`} y1={`${my * 100}%`}
              x2={`${tipX * 100}%`} y2={`${tipY * 100}%`}
              stroke="#38a169" strokeWidth="2.5" opacity="0.95"
              markerEnd={`url(#${uid}-in)`}
            />
            <text
              x={`${(tipX + nx * 0.02) * 100}%`} y={`${(tipY + ny * 0.03) * 100}%`}
              fill="#38a169" fontSize="11" fontWeight="700" fontFamily="monospace"
              textAnchor="middle"
              style={{ filter: "drop-shadow(0 1px 2px rgba(0,0,0,0.9))" }}
            >
              IN
            </text>
            <text
              x={`${mx * 100}%`} y={`${my * 100}%`}
              fill="#fff" fontSize="11" fontFamily="monospace"
              dy="-6" textAnchor="middle"
              style={{ filter: "drop-shadow(0 1px 2px rgba(0,0,0,0.9))" }}
            >
              {l.line_id}{c ? `  ↓${c.in} ↑${c.out}` : ""}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
