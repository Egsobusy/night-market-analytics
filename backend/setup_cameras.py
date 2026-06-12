#!/usr/bin/env python3
"""
Upsert the 4 deployment cameras.
Run: docker exec <backend-container> python setup_cameras.py
"""
import asyncio, sys
sys.path.insert(0, "/app")

from database import async_session
from models import Camera
from sqlalchemy import select

RTSP_BASE = "rtsp://camai:Dec%402025@113.166.93.24:10554/LiveChannel/{ch}/media.smp"

CAMERAS = [
    dict(name="cam0", uri="file:///app/dataset/walking.mp4", type="file", sort_order=0),
    dict(name="cam1", uri=RTSP_BASE.format(ch=14), type="rtsp", sort_order=1),
    dict(name="cam2", uri=RTSP_BASE.format(ch=11), type="rtsp", sort_order=2),
    dict(name="cam3", uri=RTSP_BASE.format(ch=13), type="rtsp", sort_order=3),
]

async def main():
    async with async_session() as db:
        for d in CAMERAS:
            row = (await db.execute(select(Camera).where(Camera.name == d["name"]))).scalar_one_or_none()
            if row is None:
                db.add(Camera(**d, enabled=True))
                print(f"added   {d['name']}  {d['uri'][:60]}")
            else:
                row.uri = d["uri"]
                row.type = d["type"]
                row.sort_order = d["sort_order"]
                row.enabled = True
                print(f"updated {d['name']}  {d['uri'][:60]}")
        await db.commit()
    print("done.")

if __name__ == "__main__":
    asyncio.run(main())
