"""Attendance measurement (Phase 1 of the attendance brief). Additive only: nothing here
changes what gets sent or to whom.

- message_events: one row per recipient per send (touch email, invite email, confirmation,
  WhatsApp), with the provider's message id, so a provider webhook can later say
  delivered / bounced / clicked for that person. "sent" only means the provider accepted it.
- Brevo webhook: matches Brevo's events to those rows by message id, for one owner only.
- Platform sync: registrants (RSVPs) and attendance from any platform (Circle, Zoom, Teams,
  Livestorm, a CSV export...) go through one function each, so every connector and the CSV
  import behave the same.
- Attendance has 3 states: attended, no_show, unknown. Unknown is never counted as a no-show,
  and clicks are never counted as attendance. The old `attended` flag is kept in step so
  existing screens and touches keep working as before.
- funnel(): counts and rates for one webinar, with None where a stage isn't tracked.
"""
import hashlib
import hmac
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

ATTENDED, NO_SHOW, UNKNOWN = "attended", "no_show", "unknown"
PLATFORMS = ("circle", "zoom", "teams", "livestorm", "gotowebinar", "webex", "luma", "eventbrite",
             "google_meet", "csv", "manual")

# Brevo transactional webhook events -> our status. Opens are stored but never used as intent:
# image proxies and scanners "open" mail nobody read.
FAIL_EVENTS = {"hard_bounce", "soft_bounce", "blocked", "invalid_email", "spam", "error"}
BREVO_STATUS = {"request": "sent", "deferred": "deferred", "delivered": "delivered", "click": "clicked",
                "unsubscribed": "unsubscribed", **{e: "bounced" if "bounce" in e else "failed" for e in FAIL_EVENTS}}
RANK = {"failed": 0, "bounced": 0, "sent": 1, "deferred": 1, "delivered": 2, "clicked": 3, "unsubscribed": 3}
MAX_EVENTS_KEPT = 20


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _msg_id(v: Any) -> str:
    return str(v or "").strip().strip("<>").strip()


async def ensure_indexes(_client=None) -> None:
    """Indexes for the new collection. Never blocks startup."""
    try:
        from database import db
        await db.message_events.create_index([("owner_id", 1), ("provider_message_id", 1)])
        await db.message_events.create_index([("webinar_id", 1), ("owner_id", 1)])
        await db.message_events.create_index([("owner_id", 1), ("recipient", 1)])     # contacts dashboard
        await db.contact_profiles.create_index([("owner_id", 1), ("email", 1)], unique=True)
    except Exception:  # noqa: BLE001
        pass


# ---------------- consent ----------------
def consent_ok(reg: Dict[str, Any], channel: str) -> bool:
    """May we contact this registrant on this channel? Everyone who signed up before consent was
    recorded (imports, older form signups) is treated as before. Once the form recorded a choice,
    it is respected: email unless they unticked it, WhatsApp/SMS only if they ticked either."""
    c = reg.get("consent")
    if not isinstance(c, dict):
        return True
    if channel == "email":
        return c.get("email") is not False
    if channel in ("whatsapp", "sms"):
        return bool(c.get("whatsapp") or c.get("sms") or c.get("whatsapp_sms"))
    return True


# ---------------- message log ----------------
async def record_message(db, *, owner_id: str, webinar_id: str, channel: str, audience: str,
                         recipient: str, res: Dict[str, Any], touch_id: str = "", touch_num: Optional[int] = None,
                         scheduled_at: Optional[str] = None, subject: str = "") -> None:
    """Log one send attempt. Never raises: logging must not break a send."""
    try:
        ok = bool(res.get("ok"))
        await db.message_events.insert_one({
            "id": str(uuid.uuid4()), "owner_id": owner_id, "webinar_id": webinar_id,
            "touch_id": touch_id, "touch_num": touch_num, "channel": channel, "audience": audience,
            "recipient": (recipient or "").lower(), "provider": res.get("provider") or "",
            "provider_message_id": _msg_id(res.get("external_id")),
            "status": "sent" if ok else "failed", "error": "" if ok else str(res.get("detail") or "")[:300],
            "scheduled_at": scheduled_at, "sent_at": now_iso(), "events": [],
            **({"subject": subject[:200]} if subject else {})})
    except Exception:  # noqa: BLE001
        pass


# ---------------- Brevo webhook ----------------
def _secret() -> bytes:
    return (os.environ.get("JWT_SECRET") or "showup").encode()


def webhook_key(owner_id: str) -> str:
    sig = hmac.new(_secret(), f"brevo:{owner_id}".encode(), hashlib.sha256).hexdigest()[:24]
    return f"{owner_id}.{sig}"


def owner_from_key(key: str) -> Optional[str]:
    owner, _, sig = (key or "").rpartition(".")
    if owner and hmac.compare_digest(webhook_key(owner), key):
        return owner
    return None


async def apply_brevo_event(db, owner_id: str, ev: Dict[str, Any]) -> bool:
    """Apply one Brevo event to the matching message row of this owner. True if matched."""
    kind = str(ev.get("event") or "").lower()
    mid = _msg_id(ev.get("message-id") or ev.get("message_id") or ev.get("messageId"))
    if not kind or not mid:
        return False
    row = await db.message_events.find_one({"owner_id": owner_id, "provider_message_id": mid}, {"_id": 0})
    if not row:
        return False
    when = str(ev.get("date") or ev.get("ts_event") or now_iso())
    entry = {"event": kind, "at": when}
    if ev.get("link"):
        entry["link"] = str(ev["link"])[:500]
    if ev.get("reason"):
        entry["reason"] = str(ev["reason"])[:200]
    upd: Dict[str, Any] = {}
    status = BREVO_STATUS.get(kind)
    if status and (RANK.get(status, 0) >= RANK.get(row.get("status"), 0) or kind in FAIL_EVENTS):
        upd["status"] = status
    if kind == "delivered":
        upd["delivered_at"] = when
    elif kind == "click":
        upd.setdefault("clicked_at", row.get("clicked_at") or when)
        if ev.get("link"):
            upd["clicked_links"] = sorted(set((row.get("clicked_links") or []) + [str(ev["link"])[:500]]))[:10]
    elif kind in ("opened", "unique_opened"):
        upd["opened_at"] = row.get("opened_at") or when      # shown with a "not reliable" note
    elif kind in FAIL_EVENTS:
        upd["error"] = (str(ev.get("reason") or kind))[:300]
    events = (row.get("events") or [])[-(MAX_EVENTS_KEPT - 1):] + [entry]
    upd["events"] = events
    await db.message_events.update_one({"id": row["id"]}, {"$set": upd})
    return True


# ---------------- platform sync ----------------
def _platform(p: Any) -> str:
    p = str(p or "csv").strip().lower().replace(" ", "_")
    return p if p in PLATFORMS else "csv"


def _truthy(v: Any) -> Optional[bool]:
    if isinstance(v, bool):
        return v
    s = str(v or "").strip().lower()
    if s in ("yes", "y", "true", "1", "attended", "joined", "present"):
        return True
    if s in ("no", "n", "false", "0", "absent", "no_show", "no-show", "did not attend", "not attended"):
        return False
    return None


def _num(v: Any) -> Optional[float]:
    try:
        return round(float(str(v).strip()), 1) if str(v or "").strip() != "" else None
    except ValueError:
        return None


async def sync_registrants(db, w: Dict[str, Any], rows: Iterable[Dict[str, Any]], platform: str) -> Dict[str, Any]:
    """RSVPs from a platform. New people become registrants with the platform as source and
    the platform's own sign-up time; people already there are left as they are (no
    confirmation email is sent from here)."""
    platform = _platform(platform)
    seen: Dict[str, Dict[str, Any]] = {}
    invalid = 0
    for r in rows or []:
        email = str((r or {}).get("email") or "").strip().strip("<>").lower()
        if "@" not in email or " " in email or len(email) > 200:
            invalid += 1
            continue
        seen.setdefault(email, r)
    have = {d["email"] for d in await db.registrants.find(
        {"webinar_id": w["id"], "email": {"$in": list(seen)}}, {"_id": 0, "email": 1}).to_list(None)}
    docs = []
    for email, r in seen.items():
        if email in have:
            continue
        docs.append({"id": str(uuid.uuid4()), "webinar_id": w["id"], "owner_id": w["owner_id"],
                     "name": str(r.get("name") or email)[:120], "email": email,
                     "phone": (str(r.get("phone")).strip() or None) if r.get("phone") else None,
                     "source": platform, "attended": False, "attendance_status": UNKNOWN,
                     "registered_at": str(r.get("registered_at") or "") or now_iso(),
                     "synced_from": platform, "synced_at": now_iso()})
    if docs:
        await db.registrants.insert_many(docs)
        # They registered, so the invite list stops treating them as new people.
        await db.invitees.update_many({"webinar_id": w["id"], "email": {"$in": [d["email"] for d in docs]},
                                       "registered_at": None}, {"$set": {"registered_at": now_iso()}})
    return {"added": len(docs), "already_registered": len(seen) - len(docs), "invalid": invalid,
            "platform": platform}


async def sync_attendance(db, w: Dict[str, Any], rows: Iterable[Dict[str, Any]], platform: str,
                          full_list: bool = False) -> Dict[str, Any]:
    """Attendance from a platform report or CSV. A row is attended unless it says otherwise.
    full_list=True means the report lists everyone who joined, so registrants not in it are
    marked no_show (from this source). Without it they stay unknown."""
    platform = _platform(platform)
    ts = now_iso()
    marked = {ATTENDED: 0, NO_SHOW: 0}
    not_registered: List[str] = []
    attended_emails: set = set()
    for r in rows or []:
        email = str((r or {}).get("email") or "").strip().strip("<>").lower()
        if "@" not in email:
            continue
        flag = _truthy(r.get("attended")) if "attended" in r else True
        dur = _num(r.get("duration_minutes"))
        if flag is None:
            flag = bool(dur) if dur is not None else True
        state = ATTENDED if flag else NO_SHOW
        upd = {"attendance_status": state, "attendance_source": platform, "attendance_imported_at": ts,
               "attended": state == ATTENDED}
        for k in ("joined_at", "left_at"):
            if r.get(k):
                upd[k] = str(r[k])[:40]
        if dur is not None:
            upd["duration_minutes"] = dur
        res = await db.registrants.update_one({"webinar_id": w["id"], "owner_id": w["owner_id"], "email": email},
                                              {"$set": upd})
        if res.matched_count:
            marked[state] += 1
            if state == ATTENDED:
                attended_emails.add(email)
        elif len(not_registered) < 50:
            not_registered.append(email)
    if full_list:
        r = await db.registrants.update_many(
            {"webinar_id": w["id"], "owner_id": w["owner_id"], "email": {"$nin": list(attended_emails)},
             "attendance_status": {"$ne": ATTENDED}, "attended": {"$ne": True}},
            {"$set": {"attendance_status": NO_SHOW, "attendance_source": platform,
                      "attendance_imported_at": ts}})
        marked[NO_SHOW] += r.modified_count
    await db.webinars.update_one({"id": w["id"], "owner_id": w["owner_id"]},
                                 {"$set": {"attendance_synced_at": ts, "attendance_source": platform}})
    return {"attended": marked[ATTENDED], "no_show": marked[NO_SHOW], "not_registered": not_registered,
            "platform": platform}


def attendance_state(r: Dict[str, Any]) -> str:
    s = r.get("attendance_status")
    if s in (ATTENDED, NO_SHOW):
        return s
    return ATTENDED if r.get("attended") else UNKNOWN     # the old manual toggle still counts


# ---------------- funnel ----------------
def _rate(n: Optional[int], d: Optional[int]) -> Optional[float]:
    return round(n / d * 100, 1) if n is not None and d else None


async def _people(db, match: Dict[str, Any]) -> int:
    """Distinct recipients matching a filter, counted in MongoDB (nothing is loaded into memory)."""
    out = await db.message_events.aggregate([{"$match": match}, {"$group": {"_id": "$recipient"}},
                                             {"$count": "n"}]).to_list(1)
    return out[0]["n"] if out else 0


async def funnel(db, w: Dict[str, Any]) -> Dict[str, Any]:
    """All counts are done by MongoDB (count / group), so a big list can't use much memory here."""
    wid, owner = w["id"], w["owner_id"]
    join = (w.get("join_link") or "").strip()
    reg_link = (w.get("registration_link") or "").strip()
    inv_total = await db.invitees.count_documents({"webinar_id": wid, "owner_id": owner})
    inv_unsub = await db.invitees.count_documents({"webinar_id": wid, "owner_id": owner, "unsubscribed": True})
    inv_emailed_old = await db.invitees.count_documents(
        {"webinar_id": wid, "owner_id": owner, "sent_touches.0": {"$exists": True}})

    base = {"webinar_id": wid, "owner_id": owner}
    n_logged = await db.message_events.count_documents(base)
    tracked = bool(await db.message_events.find_one({**base, "events.0": {"$exists": True}}, {"_id": 1}))
    has = {"$exists": True, "$ne": None}
    delivered = {"$or": [{"delivered_at": has}, {"status": {"$in": ["delivered", "clicked"]}}]}

    async def people(aud, extra=None):
        return await _people(db, {**base, "channel": "email", "audience": {"$in": list(aud)}, **(extra or {})})

    inv, regaud = ("invitee",), ("registrant", "confirmation")
    inv_sent = await people(inv, {"status": {"$ne": "failed"}})
    inv_failed = await people(inv, {"status": {"$in": ["failed", "bounced"]}})
    inv_delivered = await people(inv, delivered)
    inv_clicked = await people(inv, {"clicked_at": has})
    inv_clicked_reg = await people(inv, {"clicked_links": {"$regex": "^" + re.escape(reg_link[:60])}}) if reg_link else 0
    reg_reached = await people(regaud, delivered)
    join_clicked = await people(regaud, {"clicked_links": {"$regex": "^" + re.escape(join[:60])}}) if join else 0

    rb = {"webinar_id": wid, "owner_id": owner}
    n_reg = await db.registrants.count_documents(rb)
    by_source = {d["_id"] or "form": d["n"] for d in await db.registrants.aggregate(
        [{"$match": rb}, {"$group": {"_id": "$source", "n": {"$sum": 1}}}]).to_list(50)}
    no_show = await db.registrants.count_documents({**rb, "attendance_status": NO_SHOW})
    attended = await db.registrants.count_documents({**rb, "$or": [
        {"attendance_status": ATTENDED},
        {"attendance_status": {"$nin": [ATTENDED, NO_SHOW]}, "attended": True}]})
    states = {ATTENDED: attended, NO_SHOW: no_show, UNKNOWN: max(n_reg - attended - no_show, 0)}
    known = attended + no_show

    stages = [
        {"key": "invited", "label": "On invite list", "count": inv_total,
         "note": f"{inv_unsub} unsubscribed" if inv_unsub else ""},
        {"key": "invite_emailed", "label": "Invite emailed", "count": max(inv_sent, inv_emailed_old),
         "rate": _rate(max(inv_sent, inv_emailed_old), inv_total), "of": "invite list",
         "note": f"{inv_failed} failed or bounced" if inv_failed else ""},
        {"key": "invite_delivered", "label": "Invite delivered", "count": inv_delivered if tracked else None,
         "rate": _rate(inv_delivered, inv_sent) if tracked else None, "of": "invites emailed"},
        {"key": "invite_clicked", "label": "Clicked the invite", "count": inv_clicked if tracked else None,
         "rate": _rate(inv_clicked, inv_delivered or inv_sent) if tracked else None, "of": "invites delivered",
         "note": f"{inv_clicked_reg} on the registration link" if tracked and reg_link else ""},
        {"key": "registered", "label": "Registered", "count": n_reg,
         "note": ", ".join(f"{k}: {v}" for k, v in sorted(by_source.items(), key=lambda x: -x[1]))},
        {"key": "intent", "label": "Said they'll attend", "count": None, "note": "Coming in the next update"},
        {"key": "reminder_delivered", "label": "Got a reminder", "count": reg_reached if tracked else None,
         "rate": _rate(reg_reached, n_reg) if tracked else None, "of": "registered"},
        {"key": "join_clicked", "label": "Clicked the join link", "count": join_clicked if tracked and join else None,
         "rate": _rate(join_clicked, n_reg) if tracked and join else None, "of": "registered",
         "note": "A click is not attendance"},
        {"key": "attended", "label": "Attended", "count": states[ATTENDED] if known else None,
         "rate": _rate(states[ATTENDED], n_reg) if known else None, "of": "registered"},
    ]
    warnings = []
    if not tracked:
        warnings.append("Delivery and clicks aren't tracked yet. Add the Brevo webhook below to see them.")
    if not known:
        warnings.append("No attendance recorded yet. Import it from your webinar platform after the event. "
                        "Until then everyone counts as unknown, not as a no-show.")
    if n_reg and states[UNKNOWN] and known:
        warnings.append(f"{states[UNKNOWN]} registrants have unknown attendance.")
    return {"stages": stages, "attendance": {**states, "registered": n_reg,
                                             "rate": _rate(states[ATTENDED], n_reg) if known else None,
                                             "rate_of_known": _rate(states[ATTENDED], known),
                                             "source": w.get("attendance_source") or "",
                                             "synced_at": w.get("attendance_synced_at") or ""},
            "tracking": {"provider_events": tracked, "messages_logged": n_logged},
            "warnings": warnings}
