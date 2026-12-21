"""Trial lifecycle emails: welcome, first-webinar nudge, trial ending, trial ended.

Without these a 14-day trial ends in silence. Each user gets each email at most once,
and only inside a short window after its day, so turning this on never mails old accounts.

Sent through the platform's own sender (password_reset._system_email_settings:
SYSTEM_BREVO_API_KEY + SYSTEM_SENDER_EMAIL on Render). TRIAL_EMAILS=off stops them.
Every email has a one-click opt-out (users.trial_emails_off).
"""
from __future__ import annotations

import hashlib
import hmac
import html
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from billing import ADMIN_ROLES, LIVE_STATUSES, PLANS, TRIAL_DAYS, _parse_ts
from config import JWT_SECRET, PUBLIC_BACKEND_URL
from database import db

logger = logging.getLogger("showup.trial_emails")
router = APIRouter(prefix="/api/trial-emails")

# stage -> (day after signup it goes out, how many days it may still go out late)
STAGES: Dict[str, tuple] = {
    "welcome": (0, 1),
    "first_webinar": (2, 2),
    "trial_ending": (TRIAL_DAYS - 3, 2),
    "trial_ended": (TRIAL_DAYS, 3),
}


def enabled() -> bool:
    return os.environ.get("TRIAL_EMAILS", "on").strip().lower() not in ("off", "0", "false", "no")


def app_url() -> str:
    return os.environ.get("PUBLIC_APP_URL", "https://showupai.live").rstrip("/")


def unsubscribe_token(user_id: str) -> str:
    return hmac.new(JWT_SECRET.encode(), f"trial-emails:{user_id}".encode(), hashlib.sha256).hexdigest()[:32]


def unsubscribe_url(user_id: str) -> str:
    # /api lives on the Render backend, not on the Netlify site.
    base = (PUBLIC_BACKEND_URL or "https://showup-backend-2bfj.onrender.com").rstrip("/")
    return f"{base}/api/trial-emails/unsubscribe?u={user_id}&t={unsubscribe_token(user_id)}"


def _subscribed(user: Dict[str, Any]) -> bool:
    b = user.get("billing") or {}
    return b.get("plan") in PLANS and b.get("status") in LIVE_STATUSES


def due_stage(user: Dict[str, Any], webinar_count: int, now: Optional[datetime] = None) -> Optional[str]:
    """The one email this user should get now, or None."""
    now = now or datetime.now(timezone.utc)
    if user.get("role") in ADMIN_ROLES or user.get("agency_id") or user.get("trial_emails_off"):
        return None
    created = _parse_ts(user.get("created_at"))
    if not created:
        return None
    age = now - created
    sent = set(user.get("trial_emails") or [])
    for stage, (day, grace) in STAGES.items():
        if stage in sent or not (timedelta(days=day) <= age < timedelta(days=day + grace)):
            continue
        if stage == "first_webinar" and webinar_count > 0:
            continue
        if stage in ("trial_ending", "trial_ended") and _subscribed(user):
            continue
        return stage
    return None


def _button(label: str, url: str) -> str:
    return (f'<a href="{html.escape(url)}" style="display:inline-block;background:#EA580C;color:#ffffff;'
            f'padding:12px 22px;border-radius:8px;font-weight:600;text-decoration:none;">{html.escape(label)}</a>')


def render(stage: str, user: Dict[str, Any]) -> tuple:
    """(subject, body html) for a stage."""
    first = html.escape((user.get("name") or "").split(" ")[0]) or "there"
    app = app_url()
    sign = "<br><br>Ashu<br>Founder, ShowUp AI"
    if stage == "welcome":
        return ("Your first webinar reminders in 5 minutes", (
            f"Hi {first},<br><br>Thanks for trying ShowUp AI. Here's the fastest way to see it work:<br><br>"
            "1. Click <b>New webinar</b> and paste your event link (Zoom, Teams, Luma, Circle...).<br>"
            "2. ShowUp writes the full reminder sequence for you.<br>"
            "3. Approve the messages you like. Nothing goes out without your OK.<br><br>"
            f"{_button('Create my first webinar', app + '/app')}<br><br>"
            "Short on time? Reply with your next webinar's link and date. I'll set up the whole sequence "
            "for you, free, and you just approve it." + sign))
    if stage == "first_webinar":
        return ("Got a webinar coming up?", (
            f"Hi {first},<br><br>You signed up two days ago but haven't added a webinar yet.<br><br>"
            "If you have one in the next few weeks, add it now. The earlier the reminders start, "
            "the more people show up.<br><br>"
            f"{_button('Add my webinar', app + '/app')}<br><br>"
            "Or just reply with the link and date. I'll set it up for you, free." + sign))
    if stage == "trial_ending":
        return ("Your ShowUp AI trial ends in 3 days", (
            f"Hi {first},<br><br>Your free trial ends in 3 days. To keep creating webinars after that, "
            "pick a plan:<br><br>"
            "Starter $29/mo: 5 webinars a month, email + LinkedIn<br>"
            "Growth $79/mo: unlimited webinars, all channels incl. WhatsApp<br>"
            "Agency $199/mo: multiple brands and clients<br><br>"
            f"{_button('Choose a plan', app + '/app/billing')}<br><br>"
            "Not sure which one fits? Reply and tell me how many webinars you run a month." + sign))
    if stage == "trial_ended":
        return ("Your ShowUp AI trial has ended", (
            f"Hi {first},<br><br>Your 14-day trial ended today, so you can't create new webinars right now. "
            "Your webinars and contacts are still saved.<br><br>"
            f"{_button('Pick a plan and continue', app + '/app/billing')}<br><br>"
            "If something didn't work for you, I'd really like to know. Just reply." + sign))
    raise ValueError(stage)


async def send_stage(user: Dict[str, Any], stage: str) -> bool:
    from password_reset import _system_email_settings
    from senders import build_email_html, send_email
    settings = await _system_email_settings()
    if not settings:
        logger.error("trial emails: no system sender (set SYSTEM_BREVO_API_KEY + SYSTEM_SENDER_EMAIL)")
        return False
    # Claim the stage first so two runs can never send the same email twice.
    claimed = await db.users.update_one({"id": user["id"], "trial_emails": {"$ne": stage}},
                                        {"$addToSet": {"trial_emails": stage}})
    if not claimed.modified_count:
        return False
    subject, body = render(stage, user)
    page = build_email_html(body, subject=subject, sender_name="ShowUp AI",
                            unsubscribe_url=unsubscribe_url(user["id"]),
                            unsubscribe_reason="You're getting this because you started a ShowUp AI trial.")
    res = await send_email(settings, user["email"], subject, page)
    if not res.get("ok"):
        logger.error("trial email %s to %s failed: %s", stage, user["id"], res.get("detail"))
    return bool(res.get("ok"))


async def run() -> int:
    """Send whatever is due. Runs every 30 minutes."""
    if not enabled():
        return 0
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=TRIAL_DAYS + 4)).isoformat()
    sent = 0
    async for user in db.users.find({"created_at": {"$gte": since}}, {"_id": 0, "password": 0}):
        count = await db.webinars.count_documents({"owner_id": user["id"]})
        stage = due_stage(user, count, now)
        if stage:
            try:
                sent += int(await send_stage(user, stage))
            except Exception:  # one bad address must not stop the rest
                logger.exception("trial email %s for %s crashed", stage, user.get("id"))
    if sent:
        logger.info("trial emails sent: %d", sent)
    return sent


@router.get("/unsubscribe", response_class=HTMLResponse)
async def unsubscribe(u: str = "", t: str = ""):
    if u and hmac.compare_digest(t, unsubscribe_token(u)):
        await db.users.update_one({"id": u}, {"$set": {"trial_emails_off": True}})
        msg = "Done. You won't get any more trial emails from ShowUp AI."
    else:
        msg = "This link is not valid."
    return HTMLResponse(f"<html><body style='font-family:sans-serif;padding:40px'><p>{msg}</p></body></html>")
