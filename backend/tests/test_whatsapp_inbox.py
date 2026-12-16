import asyncio
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone

import _growth_helpers  # noqa: F401
from mongomock_motor import AsyncMongoMockClient

os.environ.setdefault("JWT_SECRET", "test")
import attendance  # noqa: E402
import inbox  # noqa: E402
import wa_cloud  # noqa: E402


def run(c):
    return asyncio.run(c)


def payload(text="Hello", frm="447700900123", mid="wamid.1", ts=None):
    return {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "p1"},
            "contacts": [{"wa_id": frm, "profile": {"name": "Priya"}}],
            "messages": [{"id": mid, "from": frm, "type": "text", "text": {"body": text},
                          "timestamp": str(ts or int(datetime.now(timezone.utc).timestamp()) + 5)}]}}]}]}


def test_signature_and_keys():
    raw = b'{"a":1}'
    sig = "sha256=" + hmac.new(b"sec", raw, hashlib.sha256).hexdigest()
    assert wa_cloud.verify_signature("sec", raw, sig)
    assert not wa_cloud.verify_signature("sec", raw + b" ", sig) and not wa_cloud.verify_signature("", raw, sig)
    k = inbox.webhook_key("u1")
    assert inbox.owner_from_key(k) == "u1" and inbox.owner_from_key("u2." + k.split(".")[1]) is None


def test_inbound_thread_stop_and_status():
    async def go():
        db = AsyncMongoMockClient()["t"]
        await db.registrants.insert_one({"owner_id": "u1", "webinar_id": "w", "email": "p@x.com", "name": "Priya S",
                                         "phone": "+44 7700 900123", "consent": {"email": True, "whatsapp": True, "whatsapp_sms": True}})
        await attendance.record_message(db, owner_id="u1", webinar_id="w", channel="whatsapp", audience="registrant",
                                        recipient="+44 7700 900123", res={"ok": True, "external_id": "wamid.out"}, touch_num=9)
        r = await inbox.handle_webhook(db, "u1", payload("Is there a recording?"))
        assert r == {"received": 1, "opted_out": 0}
        assert (await inbox.handle_webhook(db, "u1", payload("again", mid="wamid.1")))["received"] == 0     # duplicate delivery
        t = await inbox.threads(db, "u1")
        assert t[0]["name"] == "Priya S" and t[0]["unread"] == 1 and t[0]["window_open"]
        th = await inbox.thread(db, "u1", "+44 7700 900123")
        assert [m["direction"] for m in th["messages"]] == ["out", "in"] and th["messages"][0]["automated"]
        await inbox.mark_read(db, "u1", "447700900123")
        assert (await inbox.threads(db, "u1"))[0]["unread"] == 0
        # delivery receipt updates the reminder's message row
        await inbox.handle_webhook(db, "u1", {"entry": [{"changes": [{"value": {"statuses": [
            {"id": "wamid.out", "status": "read", "recipient_id": "447700900123"}]}}]}]})
        ev = await db.message_events.find_one({"provider_message_id": "wamid.out"})
        assert ev["status"] == "delivered" and ev.get("opened_at")
        # STOP switches consent off
        r = await inbox.handle_webhook(db, "u1", payload("STOP", mid="wamid.2"))
        assert r["opted_out"] == 1
        reg = await db.registrants.find_one({"email": "p@x.com"})
        assert reg["consent"]["whatsapp"] is False and not attendance.consent_ok(reg, "whatsapp")
        assert attendance.consent_ok(reg, "email")
        assert await inbox.threads(db, "u2") == []
    run(go())


def test_window_and_template_fallback(monkeypatch):
    old = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
    assert not inbox.window_open(old) and not inbox.window_open(None)
    calls = []

    async def fake(s, payload):
        calls.append(payload["type"])
        if payload["type"] == "text":
            return {"ok": False, "code": 131047, "detail": "re-engage"}
        return {"ok": True, "id": "wamid.t"}
    monkeypatch.setattr(wa_cloud, "_post", fake)
    s = {"wa_phone_number_id": "1", "wa_token": "t"}
    r = run(wa_cloud.send(s, "+44 7700 900123", "Hi"))
    assert not r["ok"] and r["outside_window"] and calls == ["text"]
    calls.clear()
    r = run(wa_cloud.send({**s, "wa_template_name": "reminder"}, "+44 7700 900123", "Line one\nline two"))
    assert r["ok"] and r["template"] and calls == ["text", "template"]
    assert not run(wa_cloud.send({}, "1", "x"))["ok"]
