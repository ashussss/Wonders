"""Attendance measurement: message log, Brevo webhook, platform sync, 3-state attendance, funnel."""
import asyncio
import os

import _growth_helpers  # noqa: F401  (puts backend/ on sys.path)
from mongomock_motor import AsyncMongoMockClient

os.environ.setdefault("JWT_SECRET", "test")
import attendance  # noqa: E402

W = {"id": "w1", "owner_id": "u1", "title": "T", "join_link": "https://zoom.us/j/999",
     "registration_link": "https://community.example.com/events/rsvp"}


def run(c):
    return asyncio.run(c)


def _db():
    return AsyncMongoMockClient()["t"]


def test_webhook_key_roundtrip_and_tamper():
    k = attendance.webhook_key("u1")
    assert attendance.owner_from_key(k) == "u1"
    assert attendance.owner_from_key(k[:-1] + ("0" if k[-1] != "0" else "1")) is None
    assert attendance.owner_from_key("u2." + k.split(".")[1]) is None


def test_record_and_brevo_events_and_funnel():
    async def go():
        db = _db()
        await db.invitees.insert_many([{"webinar_id": "w1", "owner_id": "u1", "email": f"i{i}@x.com",
                                        "registered_at": None} for i in range(4)])
        await db.registrants.insert_many([
            {"webinar_id": "w1", "owner_id": "u1", "email": "a@x.com", "attended": False, "source": "form"},
            {"webinar_id": "w1", "owner_id": "u1", "email": "b@x.com", "attended": False, "source": "form"}])
        # Funnel before anything: nothing tracked, attendance unknown, not no-show.
        f = await attendance.funnel(db, W)
        assert f["attendance"]["unknown"] == 2 and f["attendance"]["no_show"] == 0
        assert f["attendance"]["rate"] is None
        assert next(s for s in f["stages"] if s["key"] == "invite_delivered")["count"] is None

        for i in range(4):
            await attendance.record_message(db, owner_id="u1", webinar_id="w1", channel="email", audience="invitee",
                                            recipient=f"I{i}@x.com", res={"ok": True, "external_id": f"<m{i}@b>"})
        await attendance.record_message(db, owner_id="u1", webinar_id="w1", channel="email", audience="registrant",
                                        recipient="a@x.com", res={"ok": True, "external_id": "<ra@b>"})
        await attendance.record_message(db, owner_id="u1", webinar_id="w1", channel="email", audience="registrant",
                                        recipient="b@x.com", res={"ok": False, "detail": "boom"})
        # Another owner's message with the same id must not be touched.
        assert not await attendance.apply_brevo_event(db, "u2", {"event": "delivered", "message-id": "<m0@b>"})
        for i in range(3):
            assert await attendance.apply_brevo_event(db, "u1", {"event": "delivered", "message-id": f"<m{i}@b>"})
        await attendance.apply_brevo_event(db, "u1", {"event": "hard_bounce", "message-id": "<m3@b>", "reason": "no mailbox"})
        await attendance.apply_brevo_event(db, "u1", {"event": "click", "message-id": "<m0@b>",
                                                     "link": "https://community.example.com/events/rsvp?x=1"})
        await attendance.apply_brevo_event(db, "u1", {"event": "delivered", "message-id": "<ra@b>"})
        await attendance.apply_brevo_event(db, "u1", {"event": "click", "message-id": "<ra@b>",
                                                     "link": "https://zoom.us/j/999"})
        # A late "delivered" must not downgrade a click.
        await attendance.apply_brevo_event(db, "u1", {"event": "delivered", "message-id": "<m0@b>"})
        row = await db.message_events.find_one({"provider_message_id": "m0@b"})
        assert row["status"] == "clicked"
        bounced = await db.message_events.find_one({"provider_message_id": "m3@b"})
        assert bounced["status"] == "bounced" and bounced["error"] == "no mailbox"

        f = await attendance.funnel(db, W)
        st = {s["key"]: s for s in f["stages"]}
        assert st["invite_emailed"]["count"] == 4
        assert st["invite_delivered"]["count"] == 3
        assert st["invite_clicked"]["count"] == 1 and "1 on the registration link" in st["invite_clicked"]["note"]
        assert st["reminder_delivered"]["count"] == 1
        assert st["join_clicked"]["count"] == 1
        # A join-link click is not attendance.
        assert st["attended"]["count"] is None and f["attendance"]["attended"] == 0
    run(go())


def test_sync_registrants_from_platform():
    async def go():
        db = _db()
        await db.registrants.insert_one({"webinar_id": "w1", "owner_id": "u1", "email": "a@x.com", "source": "form"})
        await db.invitees.insert_one({"webinar_id": "w1", "owner_id": "u1", "email": "c@x.com", "registered_at": None})
        out = await attendance.sync_registrants(db, W, [
            {"email": "A@x.com"}, {"email": "c@x.com", "name": "Cee", "registered_at": "2026-12-01T10:00:00Z"},
            {"email": "c@x.com"}, {"email": "not an email"}], "Circle")
        assert out == {"added": 1, "already_registered": 1, "invalid": 1, "platform": "circle"}
        c = await db.registrants.find_one({"email": "c@x.com"})
        assert c["source"] == "circle" and c["registered_at"] == "2026-12-01T10:00:00Z"
        assert c["attendance_status"] == "unknown"
        inv = await db.invitees.find_one({"email": "c@x.com"})
        assert inv["registered_at"]          # no more "please register" emails for them
        assert (await attendance.sync_registrants(db, W, [{"email": "d@x.com"}], "myspace"))["platform"] == "csv"
    run(go())


def test_attendance_states_partial_and_full_list():
    async def go():
        db = _db()
        for e in ("a", "b", "c", "d"):
            await db.registrants.insert_one({"webinar_id": "w1", "owner_id": "u1", "email": f"{e}@x.com",
                                             "attended": False})
        await db.webinars.insert_one(dict(W))
        # Partial report: only listed people change; the rest stay unknown.
        out = await attendance.sync_attendance(db, W, [
            {"email": "a@x.com", "duration_minutes": "42", "joined_at": "2026-12-08T10:01:00Z"},
            {"email": "b@x.com", "attended": "no"}, {"email": "zz@x.com"}], "zoom")
        assert out["attended"] == 1 and out["no_show"] == 1 and out["not_registered"] == ["zz@x.com"]
        a = await db.registrants.find_one({"email": "a@x.com"})
        assert a["attended"] is True and a["attendance_source"] == "zoom" and a["duration_minutes"] == 42.0
        f = await attendance.funnel(db, W)
        assert f["attendance"]["unknown"] == 2 and f["attendance"]["rate"] == 25.0
        assert f["attendance"]["rate_of_known"] == 50.0
        # Full attendee list: everyone not on it becomes a no-show.
        out = await attendance.sync_attendance(db, W, [{"email": "c@x.com"}], "teams", full_list=True)
        f = await attendance.funnel(db, W)
        assert f["attendance"] == {**f["attendance"], "attended": 2, "no_show": 2, "unknown": 0}
        # The old manual toggle still counts as attended.
        await db.registrants.insert_one({"webinar_id": "w1", "owner_id": "u1", "email": "e@x.com", "attended": True})
        assert attendance.attendance_state(await db.registrants.find_one({"email": "e@x.com"})) == "attended"
    run(go())


def test_record_message_never_raises():
    class Broken:
        def __getattr__(self, _):
            raise RuntimeError("db down")
    run(attendance.record_message(Broken(), owner_id="u", webinar_id="w", channel="email", audience="x",
                                  recipient="a@x.com", res={"ok": True}))
