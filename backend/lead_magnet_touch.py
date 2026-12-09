"""Put the webinar's lead magnet into the emails, so people get something useful before the
session and have a reason to come (Ashu, 2026-12-08: "lead magnet toh jaata hi nai").

Registrants get the link itself at a few moments: confirmation (a pre-read), the case-study
touch, the day before, and the no-show follow-up (value even if they missed it).
Invitees get a teaser only ("register and you get the guide"): the guide is the reason to
sign up, and their email's buttons already point to the registration page.

The host can set their own lead magnet (lead_magnet_url / lead_magnet_title on the webinar),
else the generated one-pager PDF is used. lead_magnet_in_emails=False turns it off. A body
that already carries the link is left alone, so hand-added links aren't doubled.
"""
from typing import Any, Dict, Optional

REGISTRANT_TOUCHES = {1: "pre_read", 5: "mid", 8: "day_before", 11: "no_show"}
INVITE_TEASER_TOUCHES = {3, 5, 7}

LINES = {
    "pre_read": "While you wait, here's a free pre-read for the session: {title}\n{url}",
    "mid": "If you haven't opened it yet, the free guide that goes with this session: {title}\n{url}",
    "day_before": "Worth a 5-minute look before tomorrow, it's what we'll build on: {title}\n{url}",
    "no_show": "Sorry we missed you. Here's the guide from the session so you still get the value: {title}\n{url}",
}
TEASER = "Everyone who registers gets our free guide, {title}, before the session."


def lead_magnet(w: Dict[str, Any], lm_doc: Optional[Dict[str, Any]], public_backend_url: str) -> Optional[Dict[str, str]]:
    """{title, url} for this webinar, or None when there's nothing to share or it's switched off."""
    if w.get("lead_magnet_in_emails") is False:
        return None
    url = (w.get("lead_magnet_url") or "").strip()
    title = (w.get("lead_magnet_title") or "").strip()
    if url and not url.startswith(("https://", "http://")):
        url = ""
    if not url:
        content = (lm_doc or {}).get("edited_content") or {}
        one_pager = content.get("one_pager") if isinstance(content.get("one_pager"), dict) else None
        one_pager = one_pager or ((lm_doc or {}).get("ai_content") or {}).get("one_pager") or {}
        if not (one_pager.get("outline") and public_backend_url):
            return None
        url = f"{public_backend_url.rstrip('/')}/api/webinars/{w['id']}/one-pager.pdf"
        title = title or (one_pager.get("title") or "").strip()
    return {"url": url, "title": title or "the session guide"}


def add_to_email(body: str, touch_num: Optional[int], magnet: Optional[Dict[str, str]], invite: bool = False) -> str:
    """The email body with the lead magnet line added before the sign-off, when this touch carries it."""
    if not magnet or not body or touch_num is None:
        return body
    if invite:
        if touch_num not in INVITE_TEASER_TOUCHES or magnet["title"].lower() in body.lower():
            return body
        line = TEASER.format(title=magnet["title"])
    else:
        kind = REGISTRANT_TOUCHES.get(touch_num)
        if not kind or magnet["url"] in body:
            return body
        line = LINES[kind].format(**magnet)
    # Before the sign-off when there is one (last short paragraph), else at the end.
    parts = body.rstrip().split("\n\n")
    if len(parts) > 2 and len(parts[-1]) < 160:
        return "\n\n".join(parts[:-1] + [line, parts[-1]])
    return body.rstrip() + "\n\n" + line
