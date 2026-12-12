"""Contacts dashboard: merge across webinars, score, tags, filters, timeline, bulk writes."""
import asyncio
import os

import _growth_helpers  # noqa: F401
from mongomock_motor import AsyncMongoMockClient

os.environ.setdefault("JWT_SECRET", "test")
import attendance  # noqa: E402
import contacts  # noqa: E402


def run(c):
    return asyncio.run(c)


async def _seed():
    db = AsyncMongoMockClient()["t"]
    await db.webinars.insert_many([{"id": "w1", "owner_id": "u1", "title": "One"},
                                   {"id": "w2", "owner_id": "u1", "title": "Two"}])
    await db.invitees.insert_many([
        {"id": "i1", "webinar_id": "w1", "owner_id": "u1", "email": "hot@x.com", "name": "Hot Person",
         "added_at": "2026-11-01T00:00:00+00:00"},
        {"id": "i2", "webinar_id": "w1", "owner_id": "u1", "email": "cold@x.com", "name": "cold@x.com",
         "added_at": "2026-11-02T00:00:00+00:00"},
        {"id": "i3", "webinar_id": "w1", "owner_id": "u1", "email": "gone@x.com", "unsubscribed": True,
         "added_at": "2026-11-03T00:00:00+00:00"},
        {"id": "i4", "webinar_id": "w1", "owner_id": "u2", "email": "other@x.com"}])   # other workspace
    await db.registrants.insert_many([
        {"id": "r1", "webinar_id": "w2", "owner_id": "u1", "email": "hot@x.com", "name": "Hot P",
         "phone": "+44 1", "source": "form", "attended": True, "attendance_status": "attended",
         "registered_at": "2026-11-05T00:00:00+00:00"},
        {"id": "r2", "webinar_id": "w2", "owner_id": "u1", "email": "ns@x.com", "source": "circle",
         "attendance_status": "no_show", "registered_at": "2026-11-06T00:00:00+00:00"}])
    await attendance.record_message(db, owner_id="u1", webinar_id="w1", channel="email", audience="invitee",
                                    recipient="hot@x.com", res={"ok": True, "external_id": "<m1>"}, touch_num=2)
    await attendance.apply_brevo_event(db, "u1", {"event": "delivered", "message-id": "m1"})
    await attendance.apply_brevo_event(db, "u1", {"event": "click", "message-id": "m1", "link": "https://x"})
    await attendance.record_message(db, owner_id="u1", webinar_id="w1", channel="email", audience="invitee",
                                    recipient="cold@x.com", res={"ok": False, "detail": "bad"}, touch_num=2)
    # An older registrant email that only lives in the touch log.
    await db.touches.insert_one({"id": "t9", "owner_id": "u1", "webinar_id": "w2", "touch_num": 4,
                                 "sent_at": "2026-11-07T00:00:00+00:00",
                                 "delivery_log": [{"channel": "email", "recipient": "ns@x.com", "ok": True}]})
    return db


def test_list_merges_scores_and_scopes():
    async def go():
        db = await _seed()
        out = await contacts.list_contacts(db, "u1")
        rows = {r["email"]: r for r in out["contacts"]}
        assert set(rows) == {"hot@x.com", "cold@x.com", "gone@x.com", "ns@x.com"}   # u2 not visible
        hot = rows["hot@x.com"]
        assert hot["webinars"] == 2 and hot["name"] == "Hot P" and hot["phone"] == "+44 1"
        assert hot["score"] == 35 + 30 + 15 + 5 + 5 and hot["band"] == "hot"
        assert {"Registered", "Attended", "Clicked", "Multi-webinar"} <= set(hot["auto_tags"])
        assert hot["msg_status"] == "clicked" and hot["dots"][-1]["status"] == "clicked"
        assert rows["gone@x.com"]["score"] == 0 and "Unsubscribed" in rows["gone@x.com"]["auto_tags"]
        assert rows["cold@x.com"]["messages"]["failed"] == 1 and rows["cold@x.com"]["name"] == "cold"
        ns = rows["ns@x.com"]
        assert ns["score"] == 25 and "No-show" in ns["auto_tags"] and ns["messages"]["sent"] == 1
        assert out["bands"] == {"hot": 1, "warm": 0, "cold": 3}
        f = await contacts.list_contacts(db, "u1", band="hot")
        assert [r["email"] for r in f["contacts"]] == ["hot@x.com"]
        f = await contacts.list_contacts(db, "u1", q="NS@")
        assert f["total"] == 1
        f = await contacts.list_contacts(db, "u1", status="unsubscribed")
        assert [r["email"] for r in f["contacts"]] == ["gone@x.com"]
        f = await contacts.list_contacts(db, "u1", webinar_id="w2", sort="score")
        assert [r["email"] for r in f["contacts"]] == ["hot@x.com", "ns@x.com"]
        f = await contacts.list_contacts(db, "u1", source="Circle")
        assert f["total"] == 1
        seg = {x["key"]: x["count"] for x in f["segments"]}
        assert seg["past_attendees"] == 1 and seg["noshow_retarget"] == 1 and seg["invited_silent"] == 0
        f = await contacts.list_contacts(db, "u1", segment="past_attendees")
        assert [r["email"] for r in f["contacts"]] == ["hot@x.com"]
        f = await contacts.list_contacts(db, "u1", source="Circle")
        assert f["total"] == 1
    run(go())


def test_tags_profile_timeline_delete():
    async def go():
        db = await _seed()
        assert await contacts.add_tag(db, "u1", ["hot@x.com", "ns@x.com"], "  VIP  ") == 2
        f = await contacts.list_contacts(db, "u1", tag="VIP")
        assert f["total"] == 2 and f["tags"] == [{"tag": "VIP", "count": 2}]
        await contacts.remove_tag(db, "u1", ["ns@x.com"], "VIP")
        assert (await contacts.list_contacts(db, "u1", tag="VIP"))["total"] == 1
        await contacts.update_profile(db, "u1", "cold@x.com", {"name": "Cora", "notes": "call Monday",
                                                               "tags": ["Hot Lead", "hot lead "]})
        d = await contacts.detail(db, "u1", "cold@x.com")
        assert d["name"] == "Cora" and d["notes"] == "call Monday" and d["tags"] == ["Hot Lead", "hot lead"]
        d = await contacts.detail(db, "u1", "hot@x.com")
        kinds = [t["kind"] for t in d["timeline"]]
        assert {"added", "registered", "attended", "message"} <= set(kinds)
        msg = next(t for t in d["timeline"] if t["kind"] == "message")
        assert msg["status"] == "clicked" and [e["event"] for e in msg["events"]] == ["delivered", "click"]
        assert {w["title"] for w in d["webinar_list"]} == {"One", "Two"}
        d = await contacts.detail(db, "u1", "ns@x.com")
        assert any(t["kind"] == "message" and t["title"].startswith("Touch 4") for t in d["timeline"])
        assert await contacts.detail(db, "u2", "hot@x.com") is None
        res = await contacts.delete_contacts(db, "u1", ["hot@x.com"])
        assert res == {"invitees_removed": 1, "registrants_removed": 1}
        assert (await contacts.list_contacts(db, "u1"))["all"] == 3
    run(go())
