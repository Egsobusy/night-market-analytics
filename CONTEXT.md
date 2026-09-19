# Night Market Analytics

People/vehicle counting and crowd analytics for night markets: a DeepStream pipeline detects and tracks objects, a FastAPI backend persists and serves analytics, a React frontend displays them.

## Language

**Track**: A physical object followed across frames, identified by (source_id, track_id).
_Avoid_: detection (a single-frame observation, not the object over time)

**Virtual Line**: A directed line segment drawn on a camera's frame; crossing it one way counts IN, the other OUT.
_Avoid_: counting line, boundary

**Crossing**: A Track passing through a Virtual Line's drawn segment, counted once (debounced) as IN or OUT.
_Avoid_: event (too generic)

**Object Decision**: The per-frame verdict on one detection — drop it, or keep it and report the Crossing/face-harvest/analytics outcomes.
_Avoid_: filter result

**Static Suppression**: Dropping a Track that hasn't moved for too long — a fixed-object false positive, not a person.
_Avoid_: debounce (that's the separate Crossing anti-recount window)

**Backend Sync**: Reconciling the edge pipeline's live lines/capture-flags/thresholds against a fresh backend payload, at startup and on the hot-reload poll.
_Avoid_: reconcile (the verb, not the concept)

**Demographics**: Age/gender/emotion estimated once per Track from a harvested face crop, off the GPU hot path, then calibrated for night-crop model bias.
_Avoid_: analytics (collides with the whole system's name)

**Proof Snapshot**: An annotated JPEG crop captured at the moment of a Crossing, serving as visual evidence.
_Avoid_: capture (also the per-camera capture-enabled toggle)
