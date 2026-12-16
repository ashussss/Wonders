"""WhatsApp inbox + Meta webhook (see inbox.py). Everything is scoped to the signed-in workspace."""
import json
import logging
import os
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse

import inbox
import wa_cloud
from auth_utils import get_user
from database import db

logger = logging.getLogger("showup.inbox")
router = APIRouter(prefix="/api")


async def _settings(owner: str) -> Dict[str, Any]:
    from routes_delivery import _user_settings_decrypted
    return await _user_settings_decrypted(owner)


@router.get("/inbox/setup")
async def setup(user=Depends(get_user)):
    s = await _settings(user["id"])
    base = os.environ.get("PUBLIC_BACKEND_URL", "").rstrip("/")
    return {"configured": wa_cloud.configured(s), "has_app_secret": bool(s.get("wa_app_secret")),
            "template": s.get("wa_template_name") or "",
            "webhook_url": f"{base}/api/webhooks/whatsapp/{inbox.webhook_key(user['id'])}" if base else "",
            "verify_token": inbox.verify_token(user["id"])}


@router.get("/webhooks/whatsapp/{key}")
async def verify(key: str, request: Request):
    """Meta's one-time handshake when the webhook URL is saved in the Meta app."""
    owner = inbox.owner_from_key(key)
    q = request.query_params
    if owner and q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == inbox.verify_token(owner):
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403)


@router.post("/webhooks/whatsapp/{key}")
async def webhook(key: str, request: Request):
    owner = inbox.owner_from_key(key)
    if not owner:
        raise HTTPException(404)
    raw = await request.body()
    s = await _settings(owner)
    if not wa_cloud.verify_signature(s.get("wa_app_secret") or "", raw, request.headers.get("x-hub-signature-256", "")):
        raise HTTPException(403, "Bad signature")
    try:
        body = json.loads(raw)
    except Exception:  # noqa: BLE001
        raise HTTPException(400)
    return {"ok": True, **await inbox.handle_webhook(db, owner, body)}


@router.get("/inbox")
async def list_threads(user=Depends(get_user)):
    t = await inbox.threads(db, user["id"])
    return {"threads": t, "unread": sum(x["unread"] for x in t)}


@router.get("/inbox/thread")
async def get_thread(phone: str, user=Depends(get_user)):
    out = await inbox.thread(db, user["id"], phone)
    await inbox.mark_read(db, user["id"], phone)
    return out


@router.post("/inbox/reply")
async def reply(payload: Dict[str, Any] = Body(...), user=Depends(get_user)):
    phone, body = str(payload.get("phone") or ""), str(payload.get("body") or "").strip()
    if not wa_cloud.digits(phone) or not body:
        raise HTTPException(400, "Write a message")
    res = await inbox.reply(db, user["id"], await _settings(user["id"]), phone, body[:4000])
    if not res.get("ok"):
        raise HTTPException(400, res.get("detail") or "WhatsApp refused the message")
    return {"ok": True, "template": bool(res.get("template"))}
