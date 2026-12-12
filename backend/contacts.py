"""Contacts dashboard: one row per person across every webinar of a workspace.

Additive only. A "contact" is an email that is on any webinar's invite list or registrant
list. Nothing new is stored about them except what the host types (tags, notes, name/phone
edits), in `contact_profiles`. Everything else is read from data ShowUp already has:
- invitees / registrants: source, added date, which webinars, registered, attendance
- message_events (attendance Phase 1): every email / WhatsApp sent to them, and what the
  Brevo webhook said happened (delivered, clicked, bounced...)
- older touch delivery_log lines (before message_events existed) for registrant emails

Engagement score (0-100) is explainable, never a guess:
  registered +35, attended +30 (+5 per extra webinar attended, up to +10),
  clicked a link +15, opened +5 (opens are unreliable, so they count little),
  delivered +5, a no-show with no attendance -10. Unsubscribed or bounced = 0.
  Hot >= 70, Warm 40-69, Cold < 40.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

from attendance import ATTENDED, NO_SHOW, attendance_state, now_iso

HOT, WARM = 70, 40
MAX_DOTS = 5
AUTO_TAGS = ("Registered", "Attended", "No-show", "Clicked", "Invited only", "Unsubscribed", "Bounced",
             "Multi-webinar")
GOOD = {"delivered", "clicked", "opened", "unsubscribed"}
BAD = {"failed", "bounced"}


def score_band(score: int) -> str:
    return "hot" if score >= HOT else "warm" if score >= WARM else "cold"


def norm_tag(t: Any) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()[:40]


def compute_score(c: Dict[str, Any]) -> int:
    if c["unsubscribed"] or c["bounced"]:
        return 0
    s = 0
    if c["registered"]:
        s += 35
    if c["attended"]:
        s += 30 + min(10, 5 * (c["attended"] - 1))
    elif c["no_show"]:
        s -= 10
    m = c["messages"]
    if m["clicked"]:
        s += 15
    if m["opened"]:
        s += 5
    if m["delivered"]:
        s += 5
    return max(0, min(100, s))


def _msg_status(e: Dict[str, Any]) -> str:
    st = e.get("status") or "sent"
    if st not in BAD and st != "clicked" and e.get("clicked_at"):
        return "clicked"
    if st in ("sent", "delivered", "deferred") and e.get("opened_at"):
        return "opened"
    return st


def _blank(email: str) -> Dict[str, Any]:
    return {"email": email, "name": "", "phone": "", "sources": set(), "webinars": set(), "added_at": "",
            "registered": 0, "attended": 0, "no_show": 0, "invited": 0, "unsubscribed": False, "bounced": False,
            "events": [], "messages": {"sent": 0, "delivered": 0, "opened": 0, "clicked": 0, "failed": 0},
            "tags": [], "notes": "", "last_activity": ""}


async def _load(db, owner: str, emails: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
    q: Dict[str, Any] = {"owner_id": owner}
    if emails is not None:
        q["email"] = {"$in": emails}
    people: Dict[str, Dict[str, Any]] = {}

    def get(email: str) -> Dict[str, Any]:
        return people.setdefault(email, _blank(email))

    def earliest(c, at):
        if at and (not c["added_at"] or at < c["added_at"]):
            c["added_at"] = at

    for r in await db.invitees.find(q, {"_id": 0, "email": 1, "name": 1, "webinar_id": 1, "added_at": 1,
                                        "unsubscribed": 1, "last_error": 1}).to_list(None):
        e = (r.get("email") or "").lower()
        if not e:
            continue
        c = get(e)
        c["invited"] += 1
        c["webinars"].add(r.get("webinar_id"))
        c["sources"].add("Invite list")
        if r.get("name") and r["name"] != e and not c["name"]:
            c["name"] = r["name"]
        if r.get("unsubscribed"):
            c["unsubscribed"] = True
        earliest(c, r.get("added_at"))
    for r in await db.registrants.find(q, {"_id": 0, "email": 1, "name": 1, "phone": 1, "webinar_id": 1,
                                           "source": 1, "registered_at": 1, "attended": 1,
                                           "attendance_status": 1}).to_list(None):
        e = (r.get("email") or "").lower()
        if not e:
            continue
        c = get(e)
        c["registered"] += 1
        c["webinars"].add(r.get("webinar_id"))
        c["sources"].add(SOURCE_LABELS.get(r.get("source") or "form", str(r.get("source") or "form").title()))
        if r.get("name") and r["name"] != e:
            c["name"] = r["name"]           # what they typed on the form wins over the list name
        if r.get("phone") and not c["phone"]:
            c["phone"] = r["phone"]
        st = attendance_state(r)
        c["attended"] += st == ATTENDED
        c["no_show"] += st == NO_SHOW
        earliest(c, r.get("registered_at"))
    if not people:
        return people

    keys = list(people)
    phones = {c["phone"]: e for e, c in people.items() if c["phone"]}
    seen_touch_recipient = set()
    mq = {"owner_id": owner, "recipient": {"$in": keys + list(phones)}}
    for m in await db.message_events.find(mq, {"_id": 0}).sort("sent_at", 1).to_list(None):
        e = m.get("recipient") or ""
        c = people.get(e) or people.get(phones.get(e, ""))
        if not c:
            continue
        st = _msg_status(m)
        c["events"].append({"channel": m.get("channel"), "status": st, "at": m.get("sent_at"),
                            "touch_num": m.get("touch_num"), "webinar_id": m.get("webinar_id")})
        seen_touch_recipient.add((m.get("touch_id"), c["email"]))
        _count(c, st, m)
    # Registrant emails sent before message_events existed live only in the touch's log.
    tq: Dict[str, Any] = {"owner_id": owner, "delivery_log.recipient": {"$in": keys}}
    for t in await db.touches.find(tq, {"_id": 0, "id": 1, "touch_num": 1, "webinar_id": 1, "sent_at": 1,
                                        "delivery_log": 1}).to_list(None):
        for d in t.get("delivery_log") or []:
            e = str(d.get("recipient") or "").lower()
            if e not in people or (t.get("id"), e) in seen_touch_recipient:
                continue
            st = "sent" if d.get("ok") else "failed"
            people[e]["events"].append({"channel": d.get("channel"), "status": st, "at": t.get("sent_at"),
                                        "touch_num": t.get("touch_num"), "webinar_id": t.get("webinar_id")})
            _count(people[e], st, {})
    pq: Dict[str, Any] = {"owner_id": owner, "email": {"$in": keys}}
    for p in await db.contact_profiles.find(pq, {"_id": 0}).to_list(None):
        c = people.get(p.get("email"))
        if not c:
            continue
        c["tags"] = list(p.get("tags") or [])
        c["notes"] = p.get("notes") or ""
        if p.get("name"):
            c["name"] = p["name"]
        if p.get("phone"):
            c["phone"] = p["phone"]
    return people


SOURCE_LABELS = {"form": "Signup form", "circle": "Circle", "linkedin_manual": "LinkedIn", "csv": "CSV import",
                 "zoom": "Zoom", "teams": "Teams", "livestorm": "Livestorm", "manual": "Manual"}


def _count(c: Dict[str, Any], st: str, m: Dict[str, Any]) -> None:
    mm = c["messages"]
    if st in BAD:
        mm["failed"] += 1
        if st == "bounced":
            c["bounced"] = True
        return
    mm["sent"] += 1
    if st in GOOD or m.get("delivered_at"):
        mm["delivered"] += 1
    if st in ("opened", "clicked") or m.get("opened_at"):
        mm["opened"] += 1
    if st == "clicked":
        mm["clicked"] += 1
    if st == "unsubscribed":
        c["unsubscribed"] = True


def auto_tags(c: Dict[str, Any]) -> List[str]:
    out = []
    if c["registered"]:
        out.append("Registered")
    else:
        out.append("Invited only")
    if c["attended"]:
        out.append("Attended")
    elif c["no_show"]:
        out.append("No-show")
    if c["messages"]["clicked"]:
        out.append("Clicked")
    if c["unsubscribed"]:
        out.append("Unsubscribed")
    if c["bounced"]:
        out.append("Bounced")
    if len(c["webinars"]) > 1:
        out.append("Multi-webinar")
    return out


def to_row(c: Dict[str, Any]) -> Dict[str, Any]:
    score = compute_score(c)
    m = c["messages"]
    evs = c["events"]
    last = max((e.get("at") or "" for e in evs), default="")
    row = {
        "email": c["email"], "name": c["name"] or c["email"].split("@")[0], "phone": c["phone"],
        "tags": c["tags"], "auto_tags": auto_tags(c), "score": score, "band": score_band(score),
        "source": sorted(c["sources"]), "added_at": c["added_at"], "webinars": len(c["webinars"]),
        "registered": c["registered"], "attended": c["attended"],
        "unsubscribed": c["unsubscribed"], "bounced": c["bounced"], "no_show": c["no_show"],
        "messages": m, "open_rate": round(m["opened"] / m["sent"] * 100) if m["sent"] else None,
        "dots": [{"status": e["status"], "channel": e["channel"], "at": e.get("at"),
                  "touch_num": e.get("touch_num")} for e in evs[-MAX_DOTS:]],
        "last_activity": max(last, c["added_at"] or ""),
        "msg_status": _overall(c),
    }
    row["segments"] = segment_of(row)
    return row


def _overall(c: Dict[str, Any]) -> str:
    """One word for the status filter: the best thing that happened to their messages."""
    if c["unsubscribed"]:
        return "unsubscribed"
    if c["bounced"]:
        return "bounced"
    m = c["messages"]
    if not m["sent"] and not m["failed"]:
        return "not_contacted"
    if m["clicked"]:
        return "clicked"
    if m["opened"]:
        return "opened"
    if m["delivered"]:
        return "delivered"
    if m["sent"]:
        return "sent"
    return "failed"


# Ready-made lists aimed at two goals: more registrations and a higher attendance rate.
SEGMENTS = {
    "clicked_not_registered": ("Clicked, not registered", "registrations",
                               "They opened your invite and clicked but never signed up. Send the register link again."),
    "invited_silent": ("Invited, no response", "registrations",
                       "Invited 2+ times with no click. Try a different angle or channel."),
    "registered_quiet": ("Registered, not engaged", "attendance",
                         "Signed up but never clicked anything. Most likely to forget: remind them first."),
    "noshow_retarget": ("No-shows to re-invite", "attendance",
                        "Registered and missed it. Send the replay and invite them to the next one."),
    "past_attendees": ("Past attendees", "registrations",
                       "Already showed up once. Your warmest audience for the next webinar."),
}


def segment_of(row: Dict[str, Any]) -> List[str]:
    if row["unsubscribed"] or row["bounced"]:
        return []
    m, out = row["messages"], []
    if not row["registered"] and m["clicked"]:
        out.append("clicked_not_registered")
    if not row["registered"] and m["sent"] >= 2 and not m["clicked"]:
        out.append("invited_silent")
    if row["registered"] and not row["attended"] and not row["no_show"] and not m["clicked"]:
        out.append("registered_quiet")
    if row["no_show"] and not row["attended"]:
        out.append("noshow_retarget")
    if row["attended"]:
        out.append("past_attendees")
    return out


def _match(row: Dict[str, Any], q: str, tag: str, band: str, status: str, source: str, segment: str = "") -> bool:
    if segment and segment not in row["segments"]:
        return False
    if q and q not in f"{row['name']} {row['email']} {row['phone']}".lower():
        return False
    if tag and tag not in row["tags"] and tag not in row["auto_tags"]:
        return False
    if band and row["band"] != band:
        return False
    if status and row["msg_status"] != status:
        return False
    if source and source not in row["source"]:
        return False
    return True


SORTS = {"added": lambda r: r["added_at"] or "", "score": lambda r: r["score"],
         "name": lambda r: r["name"].lower(), "activity": lambda r: r["last_activity"] or ""}


async def list_contacts(db, owner: str, *, q: str = "", tag: str = "", band: str = "", status: str = "",
                        source: str = "", segment: str = "", webinar_id: str = "", sort: str = "added", page: int = 1,
                        limit: int = 50) -> Dict[str, Any]:
    emails = None
    if webinar_id:
        wq = {"owner_id": owner, "webinar_id": webinar_id}
        emails = list({d["email"] for coll in (db.invitees, db.registrants)
                       for d in await coll.find(wq, {"_id": 0, "email": 1}).to_list(None) if d.get("email")})
    rows = [to_row(c) for c in (await _load(db, owner, emails)).values()]
    tag_counts: Dict[str, int] = {}
    sources: Dict[str, int] = {}
    bands = {"hot": 0, "warm": 0, "cold": 0}
    for r in rows:
        for t in r["tags"]:
            tag_counts[t] = tag_counts.get(t, 0) + 1
        for s in r["source"]:
            sources[s] = sources.get(s, 0) + 1
        bands[r["band"]] += 1
    auto_counts = {t: sum(1 for r in rows if t in r["auto_tags"]) for t in AUTO_TAGS}
    hit = [r for r in rows if _match(r, (q or "").strip().lower(), tag, band, status, source, segment)]
    hit.sort(key=SORTS.get(sort, SORTS["added"]), reverse=sort != "name")
    limit = max(1, min(int(limit or 50), 200))
    page = max(1, int(page or 1))
    return {
        "total": len(hit), "all": len(rows), "page": page, "limit": limit,
        "contacts": hit[(page - 1) * limit: page * limit],
        "tags": [{"tag": t, "count": n} for t, n in sorted(tag_counts.items())],
        "auto_tags": [{"tag": t, "count": n} for t, n in auto_counts.items() if n],
        "sources": [{"source": s, "count": n} for s, n in sorted(sources.items())],
        "bands": bands,
        "segments": [{"key": k, "label": v[0], "goal": v[1], "hint": v[2],
                      "count": sum(1 for r in rows if k in r["segments"])} for k, v in SEGMENTS.items()],
        "summary": {
            "contacts": len(rows), "registered": sum(1 for r in rows if r["registered"]),
            "attended": sum(1 for r in rows if r["attended"]),
            "contacted": sum(1 for r in rows if r["messages"]["sent"]),
            "clicked": sum(1 for r in rows if r["messages"]["clicked"]),
            "unreachable": sum(1 for r in rows if r["unsubscribed"] or r["bounced"]),
        },
    }


async def detail(db, owner: str, email: str) -> Optional[Dict[str, Any]]:
    email = (email or "").strip().lower()
    people = await _load(db, owner, [email])
    c = people.get(email)
    if not c:
        return None
    row = to_row(c)
    wids = list(c["webinars"] | {e.get("webinar_id") for e in c["events"] if e.get("webinar_id")})
    titles = {w["id"]: w.get("title") or "Webinar" for w in await db.webinars.find(
        {"owner_id": owner, "id": {"$in": wids}}, {"_id": 0, "id": 1, "title": 1, "starts_at": 1}).to_list(None)}
    timeline: List[Dict[str, Any]] = []
    webinars: Dict[str, Dict[str, Any]] = {}

    def wrow(wid):
        return webinars.setdefault(wid, {"id": wid, "title": titles.get(wid, "Webinar"), "invited": False,
                                         "registered": False, "attendance": None, "unsubscribed": False})

    for r in await db.invitees.find({"owner_id": owner, "email": email}, {"_id": 0}).to_list(None):
        w = wrow(r["webinar_id"])
        w["invited"] = True
        w["unsubscribed"] = bool(r.get("unsubscribed"))
        timeline.append({"kind": "added", "at": r.get("added_at"), "title": "Added to invite list",
                         "webinar": w["title"]})
        if r.get("unsubscribed"):
            timeline.append({"kind": "unsubscribed", "at": r.get("unsubscribed_at") or r.get("added_at"),
                             "title": "Unsubscribed", "webinar": w["title"]})
    for r in await db.registrants.find({"owner_id": owner, "email": email}, {"_id": 0}).to_list(None):
        w = wrow(r["webinar_id"])
        w["registered"] = True
        st = attendance_state(r)
        w["attendance"] = st
        timeline.append({"kind": "registered", "at": r.get("registered_at"), "webinar": w["title"],
                         "title": f"Registered ({SOURCE_LABELS.get(r.get('source') or 'form', r.get('source'))})"})
        if st != "unknown":
            timeline.append({"kind": st, "at": r.get("joined_at") or r.get("attendance_synced_at") or r.get("registered_at"),
                             "webinar": w["title"],
                             "title": "Attended" + (f" ({int(r['duration_minutes'])} min)" if r.get("duration_minutes") else "")
                             if st == ATTENDED else "Did not attend"})
    for m in await db.message_events.find({"owner_id": owner, "recipient": {"$in": [email] + ([c["phone"]] if c["phone"] else [])}},
                                          {"_id": 0}).to_list(None):
        st = _msg_status(m)
        label = f"Touch {m['touch_num']}" if m.get("touch_num") else ("Quick message" if m.get("audience") == "direct"
                                                                         else "Message")
        timeline.append({"kind": "message", "at": m.get("sent_at"), "channel": m.get("channel"), "status": st,
                         "title": f"{label} by {m.get('channel')}" + (f": {m['subject']}" if m.get("subject") else ""),
                         "webinar": titles.get(m.get("webinar_id"), "") if m.get("webinar_id") else "",
                         "error": m.get("error") or "",
                         "events": [{"event": x.get("event"), "at": x.get("at"), "link": x.get("link", "")}
                                    for x in (m.get("events") or [])]})
    # Older registrant emails (before message_events) from the touch logs.
    logged = {(t.get("touch_num"), t.get("webinar")) for t in timeline if t["kind"] == "message"}
    for t in await db.touches.find({"owner_id": owner, "delivery_log.recipient": email},
                                   {"_id": 0, "touch_num": 1, "webinar_id": 1, "sent_at": 1, "delivery_log": 1}).to_list(None):
        wt = titles.get(t.get("webinar_id"), "")
        if (t.get("touch_num"), wt) in logged:
            continue
        for d in t.get("delivery_log") or []:
            if str(d.get("recipient") or "").lower() == email:
                timeline.append({"kind": "message", "at": t.get("sent_at"), "channel": d.get("channel"),
                                 "status": "sent" if d.get("ok") else "failed", "webinar": wt,
                                 "title": f"Touch {t.get('touch_num')} by {d.get('channel')}",
                                 "error": "" if d.get("ok") else (d.get("detail") or "")[:200], "events": []})
    timeline.sort(key=lambda x: x.get("at") or "", reverse=True)
    row.update({"notes": c["notes"], "webinar_list": list(webinars.values()), "timeline": timeline})
    return row


# ---------------- writes ----------------
async def update_profile(db, owner: str, email: str, data: Dict[str, Any]) -> None:
    upd: Dict[str, Any] = {"updated_at": now_iso()}
    if "tags" in data:
        upd["tags"] = sorted({norm_tag(t) for t in (data.get("tags") or []) if norm_tag(t)})[:30]
    for k, n in (("notes", 4000), ("name", 120), ("phone", 40)):
        if k in data:
            upd[k] = str(data.get(k) or "").strip()[:n]
    await db.contact_profiles.update_one({"owner_id": owner, "email": email.lower()},
                                         {"$set": upd, "$setOnInsert": {"created_at": now_iso()}}, upsert=True)
    if upd.get("phone"):
        await db.registrants.update_many({"owner_id": owner, "email": email.lower(), "phone": {"$in": [None, ""]}},
                                         {"$set": {"phone": upd["phone"]}})


async def add_tag(db, owner: str, emails: Iterable[str], tag: str) -> int:
    tag = norm_tag(tag)
    if not tag:
        return 0
    n = 0
    for e in emails:
        await db.contact_profiles.update_one({"owner_id": owner, "email": e},
                                             {"$addToSet": {"tags": tag}, "$set": {"updated_at": now_iso()}},
                                             upsert=True)
        n += 1
    return n


async def remove_tag(db, owner: str, emails: List[str], tag: str) -> int:
    r = await db.contact_profiles.update_many({"owner_id": owner, "email": {"$in": emails}},
                                              {"$pull": {"tags": norm_tag(tag)}})
    return r.modified_count


async def delete_contacts(db, owner: str, emails: List[str]) -> Dict[str, int]:
    """Removes the people from every invite list and registrant list of this workspace.
    Their past message log stays (it is the send history), but they no longer appear here."""
    q = {"owner_id": owner, "email": {"$in": emails}}
    a = await db.invitees.delete_many(q)
    b = await db.registrants.delete_many(q)
    await db.contact_profiles.delete_many(q)
    return {"invitees_removed": a.deleted_count, "registrants_removed": b.deleted_count}
