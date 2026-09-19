"""Idempotent IF NOT EXISTS DDL run on every startup, since init.sql only runs
on a fresh DB volume. Additive only — no destructive changes."""

import logging

from sqlalchemy import text

from database import engine

log = logging.getLogger("migrations")

# Additive, idempotent DDL. Order does not matter; each is independent.
_STATEMENTS = [
    # Demographics: emotion + face-crop path added with the InsightFace/HSEmotion worker.
    "ALTER TABLE demographic_records ADD COLUMN IF NOT EXISTS emotion VARCHAR(16)",
    "ALTER TABLE demographic_records ADD COLUMN IF NOT EXISTS image_path TEXT",
    # Flags rows produced by the demo backfill script so they stay distinguishable
    # from genuine measurements and can be removed wholesale (DELETE WHERE synthetic).
    "ALTER TABLE zone_counts ADD COLUMN IF NOT EXISTS synthetic BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE demographic_records ADD COLUMN IF NOT EXISTS synthetic BOOLEAN NOT NULL DEFAULT FALSE",
]


async def run_migrations() -> None:
    async with engine.begin() as conn:
        for stmt in _STATEMENTS:
            try:
                await conn.execute(text(stmt))
            except Exception as exc:  # noqa: BLE001
                log.warning("migration skipped (%s): %s", stmt, exc)
    log.info("Schema migrations applied (%d statement(s)).", len(_STATEMENTS))
