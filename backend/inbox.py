"""Two-way WhatsApp inbox: replies from contacts land here (Meta webhook), the host answers from ShowUp.

Per owner. Data: `inbox_messages` {id, owner_id, phone (digits), direction in|out, body, wa_id, status, at, read}.
A STOP reply switches that person's WhatsApp/SMS consent off, so no touch messages them again."""
import hashlib
import hmac
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import wa_cloud
from attendance import now_iso

WINDOW = timedelta(hours=24)


def _secret() -> bytes:
    return (os.environ.get("JWT_SECRET") or "showup").encode()


def webhook_key(owner_id: str) -> str:
    sig = hmac.new(_secret(), f"wa:{owner_id}".encode(), hashlib.sha256).hexdigest()[:24]
    return f"{owner_id}.{sig}"


def owner_from_key(key: str) -> Optional[str]:
    owner, _, _sig = (key or "").rpartition(".")
    return owner if owner and hmac.compare_digest(webhook_key(owner), key) else None


def verify_token(owner_id: str) -> str:
    return hmac.new(_secret(), f"wa-verify:{owner_id}".encode(), hashlib.sha256).hexdigest()[:20]


def _iso(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ts), timezone.utc).isoformat()
    except Exception:  # noqa: BLE001
        return now_iso()


async def ensure_indexes() -> None:
    try:
        from database import db
        await db.inbox_messages.create_index([("owner_id", 1), ("phone", 1), ("at", -1)])
        await db.inbox_messages.create_index([("owner_id", 1), ("wa_id", 1)])
    except Exception:  # noqa: BLE001
        pass


async def _contact_by_phone(db, owner: str, phone: str) -> Optional[Dict[str, Any]]:
    async for r in db.registrants.find({"owner_id": owner, "phone": {"$nin": [None, ""]}},
                                       {"_id": 0, "name": 1, "email": 1, "phone": 1}):
        if wa_cloud.digits(r.get("phone")) == phone:
            return r
    return None


async def handle_webhook(db, owner: str, body: Dict[str, Any]) -> Dict[str, int]:
    parsed = wa_cloud.parse_webhook(body)
    got = stopped = 0
    for m in parsed["messages"]:
        phone = wa_cloud.digits(m.get("from"))
        if not phone or (m.get("id") and await db.inbox_messages.find_one({"owner_id": owner, "wa_id": m["id"]}, {"_id": 1})):
            continue
        c = await _contact_by_phone(db, owner, phone)
        await db.inbox_messages.insert_one({
            "id": str(uuid.uuid4()), "owner_id": owner, "phone": phone, "direction": "in", "body": m.get("text") or "",
            "wa_id": m.get("id"), "name": (c or {}).get("name") or m.get("name") or "", "email": (c or {}).get("email") or "",
            "status": "received", "at": _iso(m.get("at")), "read": False})
        got += 1
        if (m.get("text") or "").strip().lower().strip(".!") in wa_cloud.STOP_WORDS and c:
            await db.registrants.update_many(
                {"owner_id": owner, "email": c["email"]},
                {"$set": {"consent.whatsapp": False, "consent.sms": False, "consent.whatsapp_sms": False,
                          "consent.opted_out_at": now_iso()}})
            stopped += 1
    for st in parsed["statuses"]:
        if not st.get("id"):
            continue
        status = {"sent": "sent", "delivered": "delivered", "read": "read", "failed": "failed"}.get(st.get("status"))
        if not status:
            continue
        upd = {"status": status, **({"error": st["error"]} if status == "failed" else {})}
        await db.inbox_messages.update_one({"owner_id": owner, "wa_id": st["id"]}, {"$set": upd})
        ev = {"status": "delivered" if status == "read" else status}
        if status == "read":
            ev["opened_at"] = now_iso()
        if status in ("delivered", "read", "failed"):
            await db.message_events.update_one({"owner_id": owner, "provider_message_id": st["id"]}, {"$set": ev})
    return {"received": got, "opted_out": stopped}


def window_open(last_in_at: Optional[str]) -> bool:
    if not last_in_at:
        return False
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(last_in_at) < WINDOW
    except Exception:  # noqa: BLE001
        return False


async def threads(db, owner: str) -> List[Dict[str, Any]]:
    rows = await db.inbox_messages.find({"owner_id": owner}, {"_id": 0}).sort("at", -1).to_list(5000)
    out: Dict[str, Dict[str, Any]] = {}
    for m in rows:
        t = out.setdefault(m["phone"], {"phone": m["phone"], "name": "", "email": "", "last": m, "unread": 0, "last_in_at": None})
        if m["direction"] == "in":
            t["unread"] += 0 if m.get("read") else 1
            t["last_in_at"] = t["last_in_at"] or m["at"]
            t["name"] = t["name"] or m.get("name") or ""
            t["email"] = t["email"] or m.get("email") or ""
    res = []
    for t in out.values():
        res.append({"phone": t["phone"], "name": t["name"] or "+" + t["phone"], "email": t["email"], "unread": t["unread"],
                    "last_body": t["last"]["body"][:120], "last_at": t["last"]["at"], "last_direction": t["last"]["direction"],
                    "window_open": window_open(t["last_in_at"])})
    return sorted(res, key=lambda x: x["last_at"], reverse=True)


async def thread(db, owner: str, phone: str) -> Dict[str, Any]:
    phone = wa_cloud.digits(phone)
    msgs = await db.inbox_messages.find({"owner_id": owner, "phone": phone}, {"_id": 0}).sort("at", 1).to_list(1000)
    # Reminders ShowUp sent to this number (touch messages) for context; their text isn't stored.
    async for e in db.message_events.find({"owner_id": owner, "channel": "whatsapp"}, {"_id": 0}):
        if wa_cloud.digits(e.get("recipient")) == phone:
            msgs.append({"id": e["id"], "direction": "out", "body": f"Touch {e.get('touch_num') or ''} reminder sent".replace("  ", " "),
                         "status": e.get("status"), "at": e.get("sent_at"), "automated": True})
    msgs.sort(key=lambda x: x.get("at") or "")
    last_in = next((m["at"] for m in reversed(msgs) if m["direction"] == "in"), None)
    c = await _contact_by_phone(db, owner, phone) or {}
    return {"phone": phone, "name": c.get("name") or next((m.get("name") for m in msgs if m.get("name")), "") or "+" + phone,
            "email": c.get("email") or "", "messages": msgs, "window_open": window_open(last_in)}


async def mark_read(db, owner: str, phone: str) -> None:
    await db.inbox_messages.update_many({"owner_id": owner, "phone": wa_cloud.digits(phone), "direction": "in", "read": False},
                                        {"$set": {"read": True}})


async def reply(db, owner: str, settings: Dict[str, Any], phone: str, body: str) -> Dict[str, Any]:
    phone = wa_cloud.digits(phone)
    res = await wa_cloud.send(settings, phone, body)
    if res.get("ok"):
        await db.inbox_messages.insert_one({
            "id": str(uuid.uuid4()), "owner_id": owner, "phone": phone, "direction": "out", "body": body,
            "wa_id": res.get("id"), "status": "sent", "at": now_iso(), "read": True, "template": bool(res.get("template"))})
    return res
