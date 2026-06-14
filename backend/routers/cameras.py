import urllib.parse
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from models import Camera, CameraLine
from schemas import CameraCreate, CameraLineIn, CameraLineOut, CameraOut, CameraUpdate

router = APIRouter()


def _derive_type(uri: str) -> str:
    return "rtsp" if uri.lower().startswith("rtsp") else "file"


def _encode_rtsp_uri(uri: str) -> str:
    """Percent-encode any literal @ in the RTSP password (e.g. Dec@2025 → Dec%402025)."""
    if not uri.lower().startswith("rtsp"):
        return uri
    scheme_end = uri.index("//") + 2
    path_start = uri.find("/", scheme_end)
    if path_start == -1:
        path_start = len(uri)
    authority = uri[scheme_end:path_start]
    at_pos = authority.rfind("@")
    if at_pos == -1:
        return uri
    userinfo = authority[:at_pos]
    hostpart = authority[at_pos + 1:]
    colon_pos = userinfo.find(":")
    if colon_pos == -1:
        return uri
    user = userinfo[:colon_pos]
    password = urllib.parse.unquote(userinfo[colon_pos + 1:])  # decode first to avoid double-encoding
    encoded_pw = urllib.parse.quote(password, safe="")
    return uri[:scheme_end] + f"{user}:{encoded_pw}@{hostpart}" + uri[path_start:]


@router.get("/cameras", response_model=List[CameraOut])
async def list_cameras(db: AsyncSession = Depends(get_session)):
    result = await db.execute(select(Camera).order_by(Camera.sort_order, Camera.id))
    return result.scalars().all()


@router.get("/cameras/active", response_model=List[CameraOut])
async def list_active_cameras(db: AsyncSession = Depends(get_session)):
    """Edge-facing: enabled cameras ordered by sort_order, with lines embedded."""
    result = await db.execute(
        select(Camera).where(Camera.enabled == True).order_by(Camera.sort_order, Camera.id)
    )
    return result.scalars().all()


@router.post("/cameras", response_model=CameraOut, status_code=201)
async def create_camera(body: CameraCreate, db: AsyncSession = Depends(get_session)):
    uri = _encode_rtsp_uri(body.uri)
    cam = Camera(
        name=body.name,
        uri=uri,
        type=_derive_type(uri),
        enabled=body.enabled,
        capture=body.capture,
        sort_order=body.sort_order,
    )
    db.add(cam)
    await db.commit()
    await db.refresh(cam)
    return cam


@router.put("/cameras/{camera_id}", response_model=CameraOut)
async def update_camera(
    camera_id: int, body: CameraUpdate, db: AsyncSession = Depends(get_session)
):
    cam = await db.get(Camera, camera_id)
    if cam is None:
        raise HTTPException(status_code=404, detail="Camera not found")
    if body.name is not None:
        cam.name = body.name
    if body.uri is not None:
        cam.uri = _encode_rtsp_uri(body.uri)
        cam.type = _derive_type(cam.uri)
    if body.enabled is not None:
        cam.enabled = body.enabled
    if body.capture is not None:
        cam.capture = body.capture
    if body.sort_order is not None:
        cam.sort_order = body.sort_order
    await db.commit()
    await db.refresh(cam)
    return cam


@router.delete("/cameras/{camera_id}", status_code=204)
async def delete_camera(camera_id: int, db: AsyncSession = Depends(get_session)):
    cam = await db.get(Camera, camera_id)
    if cam is None:
        raise HTTPException(status_code=404, detail="Camera not found")
    await db.delete(cam)
    await db.commit()


# ── Lines ─────────────────────────────────────────────────────────────────────

@router.get("/cameras/{camera_id}/lines", response_model=List[CameraLineOut])
async def get_lines(camera_id: int, db: AsyncSession = Depends(get_session)):
    cam = await db.get(Camera, camera_id)
    if cam is None:
        raise HTTPException(status_code=404, detail="Camera not found")
    result = await db.execute(select(CameraLine).where(CameraLine.camera_id == camera_id))
    return result.scalars().all()


@router.put("/cameras/{camera_id}/lines", response_model=List[CameraLineOut])
async def replace_lines(
    camera_id: int, body: List[CameraLineIn], db: AsyncSession = Depends(get_session)
):
    """Replace the full line set for a camera atomically."""
    cam = await db.get(Camera, camera_id)
    if cam is None:
        raise HTTPException(status_code=404, detail="Camera not found")
    await db.execute(delete(CameraLine).where(CameraLine.camera_id == camera_id))
    new_lines = [
        CameraLine(camera_id=camera_id, line_id=l.line_id, x1=l.x1, y1=l.y1, x2=l.x2, y2=l.y2)
        for l in body
    ]
    db.add_all(new_lines)
    await db.commit()
    result = await db.execute(select(CameraLine).where(CameraLine.camera_id == camera_id))
    return result.scalars().all()
