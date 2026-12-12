"""Contacts dashboard API (see contacts.py). Every query is scoped to the signed-in workspace."""
import asyncio
import logging
from typing import Any, Dict, List

from fastapi import APIRouter, Body, Depends, HTTPException

import attendance
import contacts
import email_quota
import invites
from auth_utils import get_user
from database import db

logger = logging.getLogger("showup.contacts")
router = APIRouter(prefix="/api")
QUICK_SEND_MAX = 200


def _emails(payload: Dict[str, Any]) -> List[str]:
    rows = payload.get("emails")
    if not isinstance(rows, list) or not rows:
        raise HTTPException(400, "Pick at least one contact")
    if len(rows) > 5000:
        raise HTTPException(400, "Up to 5,000 contacts at a time")
    return sorted({str(e).strip().lower() for e in rows if str(e).strip()})


@router.get("/contacts")
async def list_contacts(q: str = "", tag: str = "", band: str = "", status: str = "", source: str = "", segment: str = "",
                        webinar_id: str = "", sort: str = "added", page: int = 1, limit: int = 50,
                        user=Depends(get_user)):
    return await contacts.list_contacts(db, user["id"], q=q, tag=tag, band=band, status=status, source=source, segment=segment,
                                        webinar_id=webinar_id, sort=sort, page=page, limit=limit)


@router.get("/contacts/detail")
async def contact_detail(email: str, user=Depends(get_user)):
    out = await contacts.detail(db, user["id"], email)
    if not out:
        raise HTTPException(404, "Contact not found in this workspace")
    return out


@router.patch("/contacts/detail")
async def update_contact(email: str, payload: Dict[str, Any] = Body(...), user=Depends(get_user)):
    if not await contacts.detail(db, user["id"], email):
        raise HTTPException(404, "Contact not found in this workspace")
    await contacts.update_profile(db, user["id"], email, payload)
    return await contacts.detail(db, user["id"], email)


@router.post("/contacts/bulk")
async def bulk(payload: Dict[str, Any] = Body(...), user=Depends(get_user)):
    owner = user["id"]
    action = payload.get("action")
    emails = _emails(payload)
    if action == "add_tag":
        return {"ok": True, "updated": await contacts.add_tag(db, owner, emails, payload.get("tag") or "")}
    if action == "remove_tag":
        return {"ok": True, "updated": await contacts.remove_tag(db, owner, emails, payload.get("tag") or "")}
    if action == "delete":
        return {"ok": True, **await contacts.delete_contacts(db, owner, emails)}
    if action == "add_to_webinar":
        wid = payload.get("webinar_id") or ""
        if not await db.webinars.find_one({"id": wid, "owner_id": owner}, {"_id": 1}):
            raise HTTPException(404, "Webinar not found in this workspace")
        names = {e: c["name"] for e, c in (await contacts._load(db, owner, emails)).items()}
        regs = {d["email"] for d in await db.registrants.find(
            {"webinar_id": wid, "owner_id": owner, "email": {"$in": emails}}, {"_id": 0, "email": 1}).to_list(None)}
        items = [{"name": names.get(e, ""), "email": e} for e in emails if e not in regs]
        res = await invites.import_invitees(db, wid, owner, items) if items else {}
        return {"ok": True, "already_registered": len(regs), **res}
    raise HTTPException(400, "Unknown action")


@router.post("/contacts/quick-send")
async def quick_send(payload: Dict[str, Any] = Body(...), user=Depends(get_user)):
    """One plain email to the picked contacts, in the host's brand, through their own email
    provider. Skips unsubscribed and bounced people and respects the daily email limit.
    Runs in the background; results show in each contact's timeline."""
    owner = user["id"]
    emails = _emails(payload)
    subject = str(payload.get("subject") or "").strip()[:200]
    body = str(payload.get("body") or "").strip()[:20000]
    if not subject or not body:
        raise HTTPException(400, "Write a subject and a message")
    if len(emails) > QUICK_SEND_MAX:
        raise HTTPException(400, f"Quick send goes to up to {QUICK_SEND_MAX} people at a time")
    from routes_delivery import _user_settings_decrypted
    settings = await _user_settings_decrypted(owner)
    people = await contacts._load(db, owner, emails)
    ok_people = [c for c in people.values() if not c["unsubscribed"] and not c["bounced"]]
    skipped = len(emails) - len(ok_people)
    left = await email_quota.remaining(db, owner, settings)
    if left is not None:
        if left <= 0:
            raise HTTPException(429, "Today's email limit is used up. Try again tomorrow or raise it in Settings.")
        ok_people = ok_people[:left]
    asyncio.create_task(_send_all(owner, settings, ok_people, subject, body))
    return {"ok": True, "queued": len(ok_people), "skipped": skipped,
            "held_by_limit": max(0, len(emails) - skipped - len(ok_people))}


def _fill(text: str, c: Dict[str, Any]) -> str:
    from touch_render import first_name
    first = first_name({"name": c.get("name"), "email": c.get("email")})
    return (text.replace("{{first_name}}", first).replace("{{name}}", c.get("name") or first)
            .replace("{{email}}", c.get("email") or ""))


async def _send_all(owner: str, settings: Dict[str, Any], people: List[Dict[str, Any]], subject: str,
                    body: str) -> None:
    import senders
    for c in people:
        try:
            res = await senders.dispatch("email", settings, to_email=c["email"], to_phone=None,
                                         subject=_fill(subject, c), body=_fill(body, c))
        except Exception as e:  # noqa: BLE001
            res = {"ok": False, "detail": str(e)[:200]}
        await attendance.record_message(db, owner_id=owner, webinar_id="", channel="email", audience="direct",
                                        recipient=c["email"], res=res, subject=subject)
        if res.get("ok"):
            await email_quota.use(db, owner, settings)

