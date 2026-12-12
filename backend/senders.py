"""Outbound delivery functions for ShowUpAI. Reads per-user settings from MongoDB."""
from __future__ import annotations
import base64
import html
import logging
import re
from typing import Optional, Dict, Any

import httpx

logger = logging.getLogger("showup.senders")

META_GRAPH_URL = "https://graph.facebook.com/v25.0"


class DeliveryResult(dict):
    def __init__(self, ok: bool, provider: str, detail: str = "", external_id: Optional[str] = None):
        super().__init__(ok=ok, provider=provider, detail=detail, external_id=external_id)



def _brand_signature(brand: Optional[Dict[str, Any]]) -> str:
    """The customer's logo under the sign-off, linked to their site, and the small
    Powered by line. No banner: the email still reads as a note from the host."""
    b = brand or {}
    out = ""
    if b.get("logo_url"):
        img = (f'<img src="{html.escape(b["logo_url"])}" alt="{html.escape(b.get("name") or "")}" height="36" '
               f'style="display:block;height:36px;width:auto;max-width:180px;border:0;margin:20px 0 0;">')
        out += (f'<a href="{html.escape(b["website"])}" style="text-decoration:none;">{img}</a>'
                if b.get("website") else img)
    if b.get("tagline"):
        out += (f'<p style="color:#6b7280;font-size:13px;margin:6px 0 0;">{html.escape(b["tagline"])}</p>')
    if b.get("powered_by", True):
        from brand_kit import POWERED_BY_LINE, POWERED_BY_URL
        out += (f'<p style="color:#9ca3af;font-size:11px;margin:28px 0 0;">'
                f'<a href="{POWERED_BY_URL}" style="color:#9ca3af;text-decoration:none;">{POWERED_BY_LINE}</a></p>')
    return out


def build_email_html(body: str, subject: str = "", sender_name: str = "ShowUpAI",
                     unsubscribe_url: str = "", brand: Optional[Dict[str, Any]] = None,
                     unsubscribe_reason: str = "You're getting this because you registered for this session.") -> str:
    """Wrap the body in a plain, letter-style email.

    Deliberately no banner or coloured header: a reminder that looks like a note from
    the host lands in the main inbox and gets opened; one that looks like a newsletter
    goes to Promotions and doesn't. The host's brand shows in the link and button
    colour and a small logo under the sign-off.
    """
    html_body = body.replace("\n", "<br>")
    unsub_html = ""
    if unsubscribe_url:
        unsub_html = (f'<p style="color:#9ca3af;font-size:12px;margin:32px 0 0;">'
                      f"{html.escape(unsubscribe_reason)} "
                      f'<a href="{unsubscribe_url}" style="color:#9ca3af;">Unsubscribe</a></p>')
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(subject)}</title>
</head>
<body style="margin:0;padding:0;background:#ffffff;">
  <div style="max-width:560px;padding:24px 20px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;font-size:15px;line-height:1.6;color:#111827;">
    {html_body}
    {_brand_signature(brand)}
    {unsub_html}
  </div>
</body>
</html>"""


_URL = re.compile(r"https?://[^\s<>\"]+[^\s<>\".,;:!?)]")


def text_to_email_html(text: str, image_url: Optional[str] = None,
                       brand: Optional[Dict[str, Any]] = None,
                       link_labels: Optional[Dict[str, str]] = None) -> str:
    """Escape plain text and make its links clickable. A long calendar link reads as a label.

    A known link (join, registration, recording) on a line of its own becomes one
    button in the host's brand colour, with a label like "Join the session".
    An image (the touch's card) goes in just before the sign-off paragraph, where it
    reads as part of the note rather than a newsletter banner.
    """
    b = brand or {}
    link_color = b.get("link_color") or "#2563eb"
    button_color = b.get("button_color") or link_color
    labels = link_labels or {}

    def _link(m: "re.Match[str]") -> str:
        url = m.group(0)
        label = "Add it to your calendar" if "calendar.google.com" in url else url
        return f'<a href="{url}" style="color:{link_color};">{label}</a>'

    def _button(url: str, label: str) -> str:
        from brand_kit import readable_on
        return (f'<a href="{url}" style="display:inline-block;background:{button_color};color:{readable_on(button_color)};'
                f'padding:12px 22px;border-radius:8px;font-weight:600;text-decoration:none;margin:4px 0;">'
                f'{html.escape(label)}</a>')

    def _line(ln: str) -> str:
        bare = ln.strip()
        if bare in labels and _URL.fullmatch(bare):
            return _button(html.escape(bare), labels[bare])
        return _URL.sub(_link, html.escape(ln, quote=False))

    def _html(t: str) -> str:
        return "<br>".join(_line(ln) for ln in t.split("\n"))

    if not image_url:
        return _html(text)
    img = (f'<img src="{html.escape(image_url)}" alt="" width="480" '
           f'style="display:block;width:100%;max-width:480px;height:auto;border-radius:8px;margin:4px 0;">')
    paras = text.rstrip().split("\n\n")
    if len(paras) >= 3:
        return _html("\n\n".join(paras[:-1])) + "<br><br>" + img + "<br>" + _html(paras[-1])
    return _html(text) + "<br><br>" + img


# ---------------- Brevo email ----------------
async def send_brevo_email(settings: Dict[str, Any], to_email: str, subject: str, html: str,
                           ics_bytes: Optional[bytes] = None) -> DeliveryResult:
    api_key = settings.get("brevo_api_key")
    sender = settings.get("brevo_sender_email")
    if not api_key and not sender:
        return DeliveryResult(False, "brevo", "Missing brevo_api_key and brevo_sender_email — add both in Settings → Email provider")
    if not api_key:
        return DeliveryResult(False, "brevo", "Missing brevo_api_key — add it in Settings → Email provider")
    if not sender:
        return DeliveryResult(False, "brevo", "Missing brevo_sender_email — add a verified sender email in Settings → Email provider")
    sender_name = settings.get("brevo_sender_name") or "ShowUpAI"
    # Wrap in branded template if plain text passed
    if html and not html.strip().startswith("<!DOCTYPE") and not html.strip().startswith("<html"):
        html = build_email_html(html, subject=subject, sender_name=sender_name)
    payload: Dict[str, Any] = {
        "sender": {"email": sender, "name": sender_name},
        "to": [{"email": to_email}],
        "subject": subject,
        "htmlContent": html,
    }
    if ics_bytes:
        payload["attachment"] = [{
            "name": "invite.ics",
            "content": base64.b64encode(ics_bytes).decode("ascii"),
        }]
    headers = {"api-key": api_key, "accept": "application/json", "content-type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post("https://api.brevo.com/v3/smtp/email", json=payload, headers=headers)
        if r.status_code >= 400:
            return DeliveryResult(False, "brevo", f"{r.status_code}: {r.text[:200]}")
        data = r.json()
        return DeliveryResult(True, "brevo", external_id=data.get("messageId"))
    except Exception as e:
        return DeliveryResult(False, "brevo", str(e))


# ---------------- SendGrid email ----------------
async def send_sendgrid_email(settings: Dict[str, Any], to_email: str, subject: str, html: str,
                              ics_bytes: Optional[bytes] = None) -> DeliveryResult:
    api_key = settings.get("sendgrid_api_key")
    sender = settings.get("sendgrid_sender_email")
    name = settings.get("sendgrid_sender_name") or "ShowUpAI"
    if not api_key:
        return DeliveryResult(False, "sendgrid", "Missing sendgrid_api_key — add it in Settings → Email provider")
    if not sender:
        return DeliveryResult(False, "sendgrid", "Missing sendgrid_sender_email — add a verified sender email in Settings → Email provider")
    if html and not html.strip().startswith("<!DOCTYPE") and not html.strip().startswith("<html"):
        html = build_email_html(html, subject=subject, sender_name=name)
    payload: Dict[str, Any] = {
        "personalizations": [{"to": [{"email": to_email}]}],
        "from": {"email": sender, "name": name},
        "subject": subject,
        "content": [{"type": "text/html", "value": html}],
    }
    if ics_bytes:
        payload["attachments"] = [{
            "filename": "invite.ics",
            "type": "text/calendar",
            "content": base64.b64encode(ics_bytes).decode("ascii"),
        }]
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post("https://api.sendgrid.com/v3/mail/send", json=payload, headers=headers)
        if r.status_code >= 400:
            return DeliveryResult(False, "sendgrid", f"{r.status_code}: {r.text[:200]}")
        return DeliveryResult(True, "sendgrid", external_id=r.headers.get("X-Message-Id"))
    except Exception as e:
        return DeliveryResult(False, "sendgrid", str(e))


# ---------------- Mailchimp Transactional (Mandrill) ----------------
async def send_mailchimp_email(settings: Dict[str, Any], to_email: str, subject: str, html: str,
                               ics_bytes: Optional[bytes] = None) -> DeliveryResult:
    api_key = settings.get("mailchimp_api_key")
    sender = settings.get("mailchimp_sender_email")
    name = settings.get("mailchimp_sender_name") or "ShowUpAI"
    if not api_key:
        return DeliveryResult(False, "mailchimp", "Missing mailchimp_api_key — add it in Settings → Email provider")
    if not sender:
        return DeliveryResult(False, "mailchimp", "Missing mailchimp_sender_email — add a verified sender email in Settings → Email provider")
    payload: Dict[str, Any] = {
        "key": api_key,
        "message": {
            "html": html,
            "subject": subject,
            "from_email": sender,
            "from_name": name,
            "to": [{"email": to_email, "type": "to"}],
        }
    }
    if ics_bytes:
        payload["message"]["attachments"] = [{
            "type": "text/calendar",
            "name": "invite.ics",
            "content": base64.b64encode(ics_bytes).decode("ascii"),
        }]
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post("https://mandrillapp.com/api/1.0/messages/send.json", json=payload)
        if r.status_code >= 400:
            return DeliveryResult(False, "mailchimp", f"{r.status_code}: {r.text[:200]}")
        # Mandrill returns a list of {email, status, _id, reject_reason}
        data = r.json()
        if isinstance(data, list) and data and data[0].get("status") in ("sent", "queued", "scheduled"):
            return DeliveryResult(True, "mailchimp", external_id=data[0].get("_id"))
        return DeliveryResult(False, "mailchimp", str(data)[:200])
    except Exception as e:
        return DeliveryResult(False, "mailchimp", str(e))


async def send_email(settings: Dict[str, Any], to_email: str, subject: str, html: str,
                     ics_bytes: Optional[bytes] = None) -> DeliveryResult:
    """Route to the user's selected email provider."""
    provider = (settings.get("email_provider") or "Brevo").strip().lower()
    if provider == "sendgrid":
        return await send_sendgrid_email(settings, to_email, subject, html, ics_bytes=ics_bytes)
    if provider == "mailchimp":
        return await send_mailchimp_email(settings, to_email, subject, html, ics_bytes=ics_bytes)
    if provider == "buzzai":
        return await send_buzzai_email(settings, to_email, subject, html, ics_bytes=ics_bytes)
    return await send_brevo_email(settings, to_email, subject, html, ics_bytes=ics_bytes)


# ---------------- Meta Facebook Page ----------------
async def post_facebook_page(settings: Dict[str, Any], message: str,
                                scheduled_time: int = None, image_url: str = None) -> DeliveryResult:
    """Post to Facebook Page — supports scheduled publishing and image attachment."""
    token = settings.get("meta_graph_token")
    page_id = settings.get("meta_page_id")
    if not token or not page_id:
        return DeliveryResult(False, "facebook", "Missing meta_graph_token or meta_page_id")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            payload = {"message": message, "access_token": token}

            if scheduled_time:
                # Schedule for future — must be 10min to 30 days in future
                payload["published"] = "false"
                payload["scheduled_publish_time"] = str(scheduled_time)
            else:
                payload["published"] = "true"

            if image_url:
                # A photo post: the image shows in the feed with the message as its caption.
                payload = {**payload, "url": image_url, "caption": payload.pop("message")}
                r = await client.post(f"{META_GRAPH_URL}/{page_id}/photos", data=payload)
                if r.status_code >= 400:   # image unreachable etc.: still post the text
                    logger.warning(f"facebook photo post failed, posting text only: {r.text[:200]}")
                    payload = {k: v for k, v in payload.items() if k not in ("url", "caption")}
                    payload["message"] = message
                    image_url = None
            if not image_url:
                r = await client.post(f"{META_GRAPH_URL}/{page_id}/feed", data=payload)

        if r.status_code >= 400:
            return DeliveryResult(False, "facebook", f"{r.status_code}: {r.text[:200]}")
        post_id = r.json().get("post_id") or r.json().get("id")
        status = "scheduled" if scheduled_time else "published"
        return DeliveryResult(True, "facebook", detail=status, external_id=post_id)
    except Exception as e:
        return DeliveryResult(False, "facebook", str(e))


# ---------------- Meta Instagram ----------------
async def post_instagram(settings: Dict[str, Any], caption: str, image_url: Optional[str] = None) -> DeliveryResult:
    token = settings.get("meta_graph_token")
    ig_id = settings.get("instagram_business_id")
    if not token or not ig_id:
        return DeliveryResult(False, "instagram", "Missing meta_graph_token or instagram_business_id")
    if not image_url:
        # IG requires media; v1 limitation when caller doesn't supply an image
        return DeliveryResult(False, "instagram", "Instagram requires an image_url — caption-only posts are not supported by IG Graph API")
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            c = await client.post(f"{META_GRAPH_URL}/{ig_id}/media",
                                   data={"caption": caption, "image_url": image_url, "access_token": token})
            if c.status_code >= 400:
                return DeliveryResult(False, "instagram", f"create:{c.status_code}: {c.text[:200]}")
            cid = c.json().get("id")
            p = await client.post(f"{META_GRAPH_URL}/{ig_id}/media_publish",
                                   data={"creation_id": cid, "access_token": token})
            if p.status_code >= 400:
                return DeliveryResult(False, "instagram", f"publish:{p.status_code}: {p.text[:200]}")
            return DeliveryResult(True, "instagram", external_id=p.json().get("id"))
    except Exception as e:
        return DeliveryResult(False, "instagram", str(e))


# ---------------- Twilio WhatsApp / SMS ----------------
async def send_twilio(settings: Dict[str, Any], to_e164: str, body: str, prefer_whatsapp: bool = True,
                      media_url: Optional[str] = None) -> DeliveryResult:
    sid = settings.get("twilio_sid")
    token = settings.get("twilio_token")
    frm = settings.get("twilio_from")
    if not (sid and token and frm):
        return DeliveryResult(False, "whatsapp", "Missing twilio_sid / twilio_token / twilio_from")
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    if prefer_whatsapp:
        from_addr = frm if frm.startswith("whatsapp:") else f"whatsapp:{frm}"
        to_addr = to_e164 if to_e164.startswith("whatsapp:") else f"whatsapp:{to_e164}"
    else:
        from_addr = frm.replace("whatsapp:", "")
        to_addr = to_e164.replace("whatsapp:", "")
    data = {"From": from_addr, "To": to_addr, "Body": body}
    if media_url and prefer_whatsapp:
        data["MediaUrl"] = media_url
    try:
        async with httpx.AsyncClient(timeout=30, auth=(sid, token)) as client:
            r = await client.post(url, data=data)
        if r.status_code >= 400:
            if prefer_whatsapp:
                # fall back to SMS
                return await send_twilio(settings, to_e164, body, prefer_whatsapp=False)
            return DeliveryResult(False, "twilio", f"{r.status_code}: {r.text[:200]}")
        return DeliveryResult(True, "whatsapp" if prefer_whatsapp else "sms", external_id=r.json().get("sid"))
    except Exception as e:
        return DeliveryResult(False, "twilio", str(e))


async def _circle_request(token: str, method: str, path: str, *, json_body=None, params=None,
                          base_override: Optional[str] = None) -> tuple[int, str, Dict[str, Any], str]:
    """Single Circle.so HTTP call with Bearer→Token + US→EU base auto-fallback on 401.

    Returns (status_code, response_text, response_json_or_empty, scheme_used).
    """
    bases = [base_override.rstrip("/")] if base_override else [
        "https://app.circle.so", "https://eu.app.circle.so",
    ]
    redacted = (token[:4] + "…" + token[-4:]) if token and len(token) > 8 else "(empty)"
    last_err = ""
    last_status = 401
    last_text = ""
    for base in bases:
        url = f"{base}{path}"
        for scheme in ("Bearer", "Token"):
            headers = {"Authorization": f"{scheme} {token}", "Accept": "application/json"}
            if json_body is not None:
                headers["Content-Type"] = "application/json"
            logger.info(f"Circle request → {method} {url} | scheme={scheme} token={redacted} "
                        f"params={params} body_keys={list(json_body.keys()) if json_body else None}")
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    r = await client.request(method, url, headers=headers, json=json_body, params=params)
            except Exception as e:  # noqa: BLE001
                last_err = str(e)
                logger.warning(f"Circle request failed: {e}")
                continue
            logger.info(f"Circle response ← {r.status_code} | base={base} scheme={scheme} | "
                        f"body[:200]={r.text[:200]}")
            last_status, last_text = r.status_code, r.text
            if r.status_code == 401:
                continue  # try next scheme / next base
            try:
                data = r.json() if r.text else {}
            except Exception:  # noqa: BLE001
                data = {}
            return r.status_code, r.text, data, f"{scheme} @ {base.rsplit('//',1)[-1]}"
    return last_status, last_text or last_err or "All combinations returned 401", {}, "none"


# ---------------- Circle.so post to space (Admin API v2) ----------------
def _circle_tiptap_body(text: str) -> Dict[str, Any]:
    lines = (text or "").split("\n")
    content: list = []
    for i, line in enumerate(lines):
        if line:
            content.append({"type": "text", "text": line})
        if i < len(lines) - 1:
            content.append({"type": "hardBreak"})
    return {
        "body": {
            "type": "doc",
            "content": [{"type": "paragraph", "content": content or [{"type": "text", "text": ""}]}],
        }
    }


async def post_circle_space(settings: Dict[str, Any], title: str, body: str) -> DeliveryResult:
    api_key = settings.get("circle_api_key")
    space_id = settings.get("circle_space_id")
    if not api_key:
        return DeliveryResult(False, "circle", "Missing circle_api_key — add it in Settings → Circle.so")
    if not space_id:
        return DeliveryResult(False, "circle", "Missing circle_space_id — add the numeric Space ID in Settings → Circle.so")
    try:
        space_id_int = int(str(space_id).strip())
    except ValueError:
        return DeliveryResult(False, "circle", f"circle_space_id must be a number, got: {space_id!r}")
    payload = {
        "space_id": space_id_int,
        "name": (title or "Webinar announcement")[:120],
        "status": "published",
        "tiptap_body": _circle_tiptap_body(body),
    }
    status, text, data, scheme = await _circle_request(api_key, "POST", "/api/admin/v2/posts",
                                                        json_body=payload)
    if status >= 400:
        # Surface the full Circle error verbatim so the user can debug
        hint = ""
        if status == 401:
            hint = (" — token rejected by both Bearer and Token schemes. Confirm you copied an "
                    "Admin v2 API token from Circle → Settings → Developers → Tokens (NOT a "
                    "Headless Auth token, NOT an Admin v1 token, NOT a Data API token).")
        elif status == 404:
            hint = " — space_id may not exist in this community, or this space doesn't accept posts (try a 'Posts' type space)."
        elif status == 422:
            hint = " — TipTap body rejected; try a shorter title or simpler body."
        return DeliveryResult(False, "circle", f"{status}: {text[:400]}{hint}")
    return DeliveryResult(True, "circle", external_id=str(data.get("id", "")))


# ---------------- Buzz.ai (configurable custom endpoint) ----------------
async def send_buzzai(settings: Dict[str, Any], kind: str, body_payload: Dict[str, Any]) -> DeliveryResult:
    """Buzz.ai has no documented public outreach API. The user pastes the endpoint URL +
    auth header they got from Buzz.ai support; we POST JSON to it.
    kind: 'email' or 'linkedin'.
    """
    api_key = settings.get("buzzai_api_key")
    endpoint = settings.get(f"buzzai_{kind}_endpoint")
    if not api_key:
        return DeliveryResult(False, f"buzzai_{kind}", "Missing buzzai_api_key — add it in Settings → Buzz.ai")
    if not endpoint:
        return DeliveryResult(False, f"buzzai_{kind}",
                              f"Missing buzzai_{kind}_endpoint URL — paste the URL Buzz.ai support gave you in Settings → Buzz.ai")
    header_name = settings.get("buzzai_auth_header_name") or "Authorization"
    header_prefix = settings.get("buzzai_auth_header_prefix")
    if header_prefix is None:
        header_prefix = "Bearer "
    headers = {header_name: f"{header_prefix}{api_key}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(endpoint, json=body_payload, headers=headers)
        if r.status_code >= 400:
            return DeliveryResult(False, f"buzzai_{kind}", f"{r.status_code}: {r.text[:200]}")
        try:
            ext_id = str(r.json().get("id", ""))
        except Exception:
            ext_id = None
        return DeliveryResult(True, f"buzzai_{kind}", external_id=ext_id)
    except Exception as e:
        return DeliveryResult(False, f"buzzai_{kind}", str(e))


async def send_buzzai_email(settings: Dict[str, Any], to_email: str, subject: str, html: str,
                            ics_bytes: Optional[bytes] = None) -> DeliveryResult:
    body_payload: Dict[str, Any] = {"to": to_email, "subject": subject, "html": html}
    if ics_bytes:
        body_payload["attachments"] = [{
            "filename": "invite.ics",
            "content_type": "text/calendar",
            "content_b64": base64.b64encode(ics_bytes).decode("ascii"),
        }]
    return await send_buzzai(settings, "email", body_payload)
async def _linkedin_image_asset(client: httpx.AsyncClient, headers: Dict[str, str], owner: str,
                                image_url: str) -> Optional[str]:
    """Upload an image for a feed post and return its asset URN, or None if any step fails."""
    try:
        img = await client.get(image_url, follow_redirects=True)
        if img.status_code >= 400 or not img.content:
            return None
        reg = await client.post("https://api.linkedin.com/v2/assets?action=registerUpload", headers=headers, json={
            "registerUploadRequest": {
                "recipes": ["urn:li:digitalmediaRecipe:feedshare-image"], "owner": owner,
                "serviceRelationships": [{"relationshipType": "OWNER", "identifier": "urn:li:userGeneratedContent"}],
            }})
        if reg.status_code >= 400:
            logger.warning(f"linkedin registerUpload {reg.status_code}: {reg.text[:200]}")
            return None
        val = reg.json()["value"]
        upload = val["uploadMechanism"]["com.linkedin.digitalmedia.uploadMechanism.MediaUploadHttpRequest"]["uploadUrl"]
        put = await client.put(upload, content=img.content,
                               headers={"Authorization": headers["Authorization"],
                                        "Content-Type": img.headers.get("content-type", "image/jpeg")})
        if put.status_code >= 400:
            logger.warning(f"linkedin image upload {put.status_code}: {put.text[:200]}")
            return None
        return val["asset"]
    except Exception as e:  # noqa: BLE001
        logger.warning(f"linkedin image upload failed: {e}")
        return None


async def post_linkedin_company(settings: Dict[str, Any], message: str,
                                image_url: Optional[str] = None) -> DeliveryResult:
    token = settings.get("linkedin_marketing_token")
    org_urn = settings.get("linkedin_org_urn")
    if not token or not org_urn:
        return DeliveryResult(False, "linkedin", "Missing linkedin_marketing_token or linkedin_org_urn")
    share: Dict[str, Any] = {"shareCommentary": {"text": message}, "shareMediaCategory": "NONE"}
    payload = {
        "author": org_urn,
        "lifecycleState": "PUBLISHED",
        "specificContent": {"com.linkedin.ugc.ShareContent": share},
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
    }
    headers = {"Authorization": f"Bearer {token}",
               "X-Restli-Protocol-Version": "2.0.0",
               "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            # With an image the post shows the card; if the upload fails it still goes out as text.
            asset = await _linkedin_image_asset(client, headers, org_urn, image_url) if image_url else None
            if asset:
                share["shareMediaCategory"] = "IMAGE"
                share["media"] = [{"status": "READY", "media": asset}]
            r = await client.post("https://api.linkedin.com/v2/ugcPosts", json=payload, headers=headers)
        if r.status_code >= 400:
            return DeliveryResult(False, "linkedin", f"{r.status_code}: {r.text[:200]}")
        return DeliveryResult(True, "linkedin", external_id=r.headers.get("x-restli-id"))
    except Exception as e:
        return DeliveryResult(False, "linkedin", str(e))


async def post_linkedin_member(settings: Dict[str, Any], message: str,
                               image_url: Optional[str] = None) -> DeliveryResult:
    """Post to the user's own LinkedIn profile via their OAuth connection (Integrations page)."""
    token = settings.get("linkedin_member_token")
    urn = settings.get("linkedin_member_urn")
    if not token or not urn:
        return DeliveryResult(False, "linkedin", "LinkedIn not connected — connect it on the Integrations page")
    return await post_linkedin_company({"linkedin_marketing_token": token, "linkedin_org_urn": urn}, message,
                                       image_url=image_url)


async def _post_via_zernio(channel: str, settings: Dict[str, Any], body: str,
                           image_url: Optional[str]) -> Optional[DeliveryResult]:
    """Post through the customer's Zernio-connected account, or None when they have none
    for this channel (the caller then uses their own OAuth / pasted tokens)."""
    import zernio
    acc = zernio.pick_account(settings.get("_zernio_accounts") or [], channel)
    if not acc:
        return None
    if channel == "instagram" and not image_url:
        return DeliveryResult(False, channel, "Instagram needs an image; this touch has none")
    try:
        r = await zernio.publish(settings["_zernio_profile"], acc, body, image_url)
    except zernio.ZernioError as e:
        return DeliveryResult(False, channel, str(e))
    who = acc.get("name") or acc.get("username") or acc["platform"]
    return DeliveryResult(True, channel, f"Posted via Zernio to {who} ({r['status']})", r["post_id"])


# The 11-touch defaults (config.TOUCH_DEFS) and the AI copy use these names.
CHANNEL_ALIASES = {"linkedin_page": "linkedin", "facebook_page": "facebook"}


# Dispatcher: takes channel name + the body/subject and routes to the right provider.
async def dispatch(channel: str, settings: Dict[str, Any], to_email: Optional[str], to_phone: Optional[str],
                   subject: str, body: str, ics_bytes: Optional[bytes] = None,
                   image_url: Optional[str] = None,
                   link_labels: Optional[Dict[str, str]] = None,
                   unsubscribe_url: str = "", unsubscribe_reason: str = "") -> DeliveryResult:
    """settings["_brand"] (brand_kit.resolve) styles emails in the host's brand.

    unsubscribe_url adds an unsubscribe line under the sign-off (invite-list emails)."""
    channel = CHANNEL_ALIASES.get(channel, channel)
    if channel in ("facebook", "instagram", "linkedin", "linkedin_personal") and settings.get("_zernio_accounts"):
        res = await _post_via_zernio(channel, settings, body, image_url)
        if res is not None:
            return res
    if channel == "email":
        if not to_email:
            return DeliveryResult(False, "email", "No recipient email")
        brand = settings.get("_brand")
        extra = {"unsubscribe_url": unsubscribe_url}
        if unsubscribe_reason:
            extra["unsubscribe_reason"] = unsubscribe_reason
        html_doc = build_email_html(text_to_email_html(body, image_url, brand, link_labels), subject=subject,
                                    brand=brand, **extra)
        return await send_email(settings, to_email, subject, html_doc, ics_bytes=ics_bytes)
    if channel == "facebook":
        return await post_facebook_page(settings, body, image_url=image_url)
    if channel == "instagram":
        return await post_instagram(settings, body, image_url=image_url)
    if channel == "linkedin":
        # Per-channel provider routing: marketing_api (default) or buzzai
        provider = (settings.get("linkedin_provider") or "marketing_api").strip().lower()
        if provider == "buzzai":
            return await send_buzzai(settings, "linkedin", {"text": body, "subject": subject})
        if settings.get("linkedin_marketing_token") and settings.get("linkedin_org_urn"):
            return await post_linkedin_company(settings, body, image_url=image_url)
        # No company Page token: post as the connected member instead.
        return await post_linkedin_member(settings, body, image_url=image_url)
    if channel == "linkedin_personal":
        if settings.get("linkedin_member_token"):
            return await post_linkedin_member(settings, body, image_url=image_url)
        return DeliveryResult(False, "linkedin_personal",
                              "Connect LinkedIn on the Integrations page to auto-post, or copy-paste it manually")
    if channel == "whatsapp":
        if not to_phone:
            return DeliveryResult(False, "whatsapp", "No recipient phone")
        import wa_cloud
        if wa_cloud.configured(settings):          # the tenant's own Meta number, no middleman
            r = await wa_cloud.send(settings, to_phone, body)
            return DeliveryResult(r["ok"], "whatsapp", r.get("detail", ""), external_id=r.get("id"))
        return await send_twilio(settings, to_phone, body, prefer_whatsapp=True, media_url=image_url)
    if channel == "circle":
        return await post_circle_space(settings, subject, body)
    return DeliveryResult(False, channel, "Unknown channel")
