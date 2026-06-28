"""
Lightweight idempotent schema migrations.

``docker/postgres/init.sql`` only runs on a *fresh* database volume, so columns
added after the first deploy never reach an already-running DB. This module runs
a handful of ``IF NOT EXISTS`` DDL statements on every backend startup to bring
an existing schema up to date. Each statement is safe to run repeatedly.

Keep these additive and idempotent only — no destructive changes.
"""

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
