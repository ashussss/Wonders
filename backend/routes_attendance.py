"""Attendance funnel, platform sync (RSVPs + attendance) and the Brevo webhook. See attendance.py."""
import os
from typing import Any, Dict, List

from fastapi import APIRouter, Body, Depends, HTTPException, Request

import attendance
from auth_utils import get_user
from database import db

router = APIRouter(prefix="/api")


async def _webinar(wid: str, user) -> Dict[str, Any]:
    w = await db.webinars.find_one({"id": wid, "owner_id": user["id"]}, {"_id": 0})
    if not w:
        raise HTTPException(404, "Webinar not found in this workspace")
    return w


@router.get("/webinars/{wid}/funnel")
async def get_funnel(wid: str, user=Depends(get_user)):
    w = await _webinar(wid, user)
    out = await attendance.funnel(db, w)
    base = os.environ.get("PUBLIC_BACKEND_URL", "").rstrip("/")
    out["brevo_webhook_url"] = f"{base}/api/webhooks/brevo/{attendance.webhook_key(user['id'])}" if base else ""
    return out


@router.post("/webinars/{wid}/sync/registrants")
async def sync_registrants(wid: str, payload: Dict[str, Any] = Body(...), user=Depends(get_user)):
    """RSVPs exported from Circle, Zoom, Teams, Livestorm... rows: [{email, name?, phone?, registered_at?}]."""
    w = await _webinar(wid, user)
    rows = payload.get("rows")
    if not isinstance(rows, list) or len(rows) > 20000:
        raise HTTPException(400, "Send rows as a list (up to 20,000)")
    return await attendance.sync_registrants(db, w, rows, payload.get("platform") or "csv")


@router.post("/webinars/{wid}/sync/attendance")
async def sync_attendance(wid: str, payload: Dict[str, Any] = Body(...), user=Depends(get_user)):
    """Attendance report rows: [{email, attended?, joined_at?, left_at?, duration_minutes?}].
    full_list=true: the report lists everyone who joined, so other registrants become no-shows."""
    w = await _webinar(wid, user)
    rows = payload.get("rows")
    if not isinstance(rows, list) or len(rows) > 20000:
        raise HTTPException(400, "Send rows as a list (up to 20,000)")
    return await attendance.sync_attendance(db, w, rows, payload.get("platform") or "csv",
                                            full_list=bool(payload.get("full_list")))


@router.post("/webhooks/brevo/{key}")
async def brevo_webhook(key: str, request: Request):
    """Brevo transactional webhook (one URL per account, shown on the Status tab). Brevo sends
    one event per call, or a list when batched."""
    owner = attendance.owner_from_key(key)
    if not owner:
        raise HTTPException(404)
    try:
        body: Any = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "JSON body expected")
    events: List[Dict[str, Any]] = body if isinstance(body, list) else [body]
    matched = 0
    for ev in events[:500]:
        if isinstance(ev, dict) and await attendance.apply_brevo_event(db, owner, ev):
            matched += 1
    return {"ok": True, "matched": matched}
