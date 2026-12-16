"""Delivery, file downloads, third-party integrations, social image generation."""
import os
import re
from typing import Dict, Any, List
from datetime import datetime, timedelta, timezone
import logging
from bson import ObjectId

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from database import db, social_images_fs, showup_scores_fs
from auth_utils import get_user, now_iso
import attendance
import lead_magnet_touch
from senders import dispatch as send_dispatch
from files import build_ics, build_one_pager_pdf
from integrations import circle_sync_members, circle_diagnose, linkedin_list_events
from image_gen import generate_webinar_social_image
from showup_score import render_showup_score
from crypto_utils import decrypt_settings
from touch_render import PERSONAL_CHANNELS, link_labels, render
import brand_kit
import email_quota
import invites
import touch_visuals

logger = logging.getLogger("showup.delivery")

router = APIRouter(prefix="/api")


async def _user_settings_decrypted(user_id: str) -> Dict[str, Any]:
    s = await db.settings.find_one({"owner_id": user_id}, {"_id": 0}) or {}
    merged = await _with_user_oauth(user_id, decrypt_settings(s))
    merged["_brand"] = await brand_kit.resolve(db, user_id)     # the host's brand kit, for emails
    merged.update(await _zernio_settings(user_id))
    return merged


async def _zernio_settings(user_id: str) -> Dict[str, Any]:
    """Social accounts connected through Zernio. When one is connected for a channel,
    senders.dispatch posts there through Zernio; otherwise the old OAuth/token path runs."""
    import zernio
    if not zernio.enabled():
        return {}
    try:
        pid = await zernio.profile_id(db, user_id)
        if not pid:
            return {}
        return {"_zernio_profile": pid, "_zernio_accounts": await zernio.accounts(db, user_id)}
    except Exception as e:                                  # noqa: BLE001
        logger.warning(f"zernio lookup failed for owner={user_id}: {e}")
        return {}


async def _with_user_oauth(user_id: str, settings: Dict[str, Any]) -> Dict[str, Any]:
    """Layer the user's own OAuth connections (Integrations page) over their Settings tokens.

    LinkedIn adds the member token used by linkedin_personal (and by linkedin when no
    company Page token is set). A connected Facebook Page replaces the pasted Meta
    token, Page id and Instagram id. Missing or expired connections change nothing.
    """
    from growth_engine import linkedin as li, meta
    try:
        member = await li.member_publishing_settings(db, user_id)
        page = await meta.publishing_settings(db, user_id)
    except Exception as e:                                  # noqa: BLE001
        logger.warning(f"oauth lookup failed for owner={user_id}: {e}")
        return settings
    merged = {**settings, **member}
    if page:
        merged.update(page)
        if "instagram_business_id" not in page:
            # The connected Page has no Instagram account: don't pair its token with a pasted IG id.
            merged.pop("instagram_business_id", None)
    return merged


# ---------- File downloads (public) ----------
@router.get("/webinars/{wid}/calendar.ics")
async def get_ics(wid: str):
    w = await db.webinars.find_one({"id": wid}, {"_id": 0})
    if not w:
        raise HTTPException(404)
    data = build_ics(w)
    return Response(content=data, media_type="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="{wid}.ics"'})


@router.get("/webinars/{wid}/one-pager.pdf")
async def get_pdf(wid: str):
    w = await db.webinars.find_one({"id": wid}, {"_id": 0})
    if not w:
        raise HTTPException(404)
    lm = await db.lead_magnets.find_one({"webinar_id": wid}, {"_id": 0}) or {}
    one_pager = ((lm.get("edited_content") or {}).get("one_pager")
                 or (lm.get("ai_content") or {}).get("one_pager")
                 or {"title": w["title"], "outline": []})
    pdf = build_one_pager_pdf(w, one_pager)
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{wid}-one-pager.pdf"'})


# ---------- GridFS helpers ----------
async def _put_in_gridfs(bucket, filename: str, data: bytes, mime: str, metadata: Dict[str, Any]) -> ObjectId:
    return await bucket.upload_from_stream(filename, data,
                                            metadata={**metadata, "mime_type": mime})


async def _delete_from_gridfs(bucket, file_id: ObjectId) -> None:
    try:
        await bucket.delete(file_id)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"GridFS delete failed for {file_id}: {e}")


async def _stream_gridfs(bucket, file_id: ObjectId, mime: str):
    grid_out = await bucket.open_download_stream(file_id)

    async def iter_chunks():
        while True:
            chunk = await grid_out.readchunk()
            if not chunk:
                break
            yield chunk

    return StreamingResponse(iter_chunks(), media_type=mime,
                              headers={"Cache-Control": "public, max-age=300"})


# ---------- Social image generation (Nano Banana → GridFS) ----------
@router.post("/webinars/{wid}/social-image/generate")
async def generate_social_image(wid: str, payload: Dict[str, Any] = Body(default={}), user=Depends(get_user)):
    w = await db.webinars.find_one({"id": wid, "owner_id": user["id"]}, {"_id": 0})
    if not w:
        raise HTTPException(404, "Webinar not found")
    img_type = (payload or {}).get("image_type") or "carousel"
    try:
        from image_gen import brand_context
        result = await generate_webinar_social_image(wid, w["title"], w.get("target_audience",""), w.get("starts_at",""),
                                                     touch_type=img_type, brand=await brand_context(db, w))
    except Exception as e:
        logger.error(f"Image generation exception: {e}")
        raise HTTPException(500, f"Image generation failed: {str(e)}")
    if not result or not isinstance(result, tuple) or len(result) != 2:
        raise HTTPException(500, "Image generation returned no data — Pillow may not be installed")
    image_bytes, mime = result
    if not image_bytes:
        raise HTTPException(500, "Image generation produced empty bytes")
    prev = await db.social_images.find_one({"webinar_id": wid}, {"_id": 0})
    if prev and prev.get("file_id"):
        await _delete_from_gridfs(social_images_fs, prev["file_id"])
    file_id = await _put_in_gridfs(social_images_fs, f"{wid}.png", image_bytes, mime,
                                    {"webinar_id": wid, "owner_id": user["id"]})
    await db.social_images.update_one({"webinar_id": wid},
                                       {"$set": {"webinar_id": wid, "owner_id": user["id"],
                                                 "file_id": file_id, "mime_type": mime,
                                                 "bytes": len(image_bytes),
                                                 "generated_at": now_iso()},
                                        "$unset": {"data": ""}}, upsert=True)
    import base64
    from time import time as _time
    ts = int(_time())
    b64 = base64.b64encode(image_bytes).decode()
    return {"ok": True, "url": f"/api/webinars/{wid}/social-image.png?v={ts}",
            "bytes": len(image_bytes), "mime": mime, "image_type": img_type,
            "base64": f"data:{mime};base64,{b64}"}


@router.get("/webinars/{wid}/social-image.png")
async def get_social_image(wid: str):
    meta = await db.social_images.find_one({"webinar_id": wid}, {"_id": 0})
    if not meta:
        raise HTTPException(404, "No social image generated yet")
    if meta.get("file_id"):
        return await _stream_gridfs(social_images_fs, meta["file_id"], meta.get("mime_type") or "image/png")
    # Legacy BinData path (pre-v1.3 storage). Serve once, then user can regenerate.
    if meta.get("data"):
        return Response(content=meta["data"], media_type=meta.get("mime_type") or "image/png",
                        headers={"Cache-Control": "public, max-age=300"})
    raise HTTPException(404, "No social image generated yet")
@router.get("/webinars/{wid}/adhoc-post")
async def get_adhoc_post(wid: str, user=Depends(get_user)):
    """Return last generated adhoc post for a webinar if any."""
    doc = await db.adhoc_posts.find_one({"webinar_id": wid, "owner_id": user["id"]}, {"_id": 0})
    return doc or {}


@router.post("/webinars/{wid}/adhoc-post/generate")
async def generate_adhoc(wid: str, payload: Dict[str, Any], user=Depends(get_user)):
    from ai import generate_adhoc_post as _gen_adhoc
    from image_gen import generate_webinar_social_image

    w = await db.webinars.find_one({"id": wid, "owner_id": user["id"]}, {"_id": 0})
    if not w:
        raise HTTPException(404)

    audience   = payload.get("audience", "linkedin")
    with_poll  = bool(payload.get("with_poll", False))
    custom_brief = payload.get("brief", "")
    with_image = bool(payload.get("with_image", True))

    # Generate text copy
    text_data = await _gen_adhoc(w, channel=audience, with_poll=with_poll, custom_brief=custom_brief,
                                 voice=await brand_kit.voice_brief(db, user["id"]))

    # Normalise: backend returns "content", frontend expects "post_text"
    # It's copied and pasted by hand, so fill the placeholders now.
    post_text = render(text_data.get("content") or text_data.get("post_text") or "", w, audience)
    hashtags  = text_data.get("hashtags", [])
    poll_q    = text_data.get("poll_question", "")

    image_url = None
    if with_image:
        try:
            # Pick template: quote_card for thought-provoking/insight, infographic for case_study/poll, carousel for rest
            img_type = payload.get("image_type", "")
            if not img_type:
                if any(word in post_text.lower() for word in ["?", "most ", "why ", "what if"]):
                    img_type = "quote_card"
                elif any(word in post_text.lower() for word in ["steps", "ways", "things", "tips", "here's"]):
                    img_type = "infographic"
                else:
                    img_type = "carousel"

            extra = {}
            if img_type == "quote_card":
                # Extract first sentence as the quote
                sentences = [s.strip() for s in post_text.replace("\n","").split(".") if len(s.strip()) > 20]
                extra["quote"] = sentences[0] if sentences else post_text[:120]
                extra["author"] = w.get("speaker","") or "ShowUp Webinar"
            elif img_type == "infographic":
                # Build points from post text lines
                lines = [l.strip() for l in post_text.split("\n") if l.strip() and len(l.strip()) > 10]
                extra["points"] = lines[:5] if lines else [post_text[:80]]

            from image_gen import brand_context
            result = await generate_webinar_social_image(wid, w["title"], w.get("target_audience",""), w.get("starts_at",""),
                                                         touch_type=img_type, extra=extra, brand=await brand_context(db, w))
            if result:
                image_bytes, mime = result
                prev = await db.adhoc_posts.find_one({"webinar_id": wid, "owner_id": user["id"]}, {"_id": 0})
                if prev and prev.get("file_id"):
                    await _delete_from_gridfs(social_images_fs, prev["file_id"])
                file_id = await _put_in_gridfs(social_images_fs, f"{wid}-adhoc.png", image_bytes, mime,
                                                {"webinar_id": wid, "owner_id": user["id"], "kind": "adhoc"})
                image_url = f"/api/webinars/{wid}/adhoc-image.png"
                await db.adhoc_posts.update_one({"webinar_id": wid, "owner_id": user["id"]},
                                                 {"$set": {"file_id": file_id, "mime_type": mime, "img_type": img_type}}, upsert=True)
        except Exception as img_err:
            pass

    await db.adhoc_posts.update_one({"webinar_id": wid, "owner_id": user["id"]},
                                     {"$set": {"text_data": text_data, "audience": audience,
                                               "generated_at": now_iso()}}, upsert=True)

    return {
        "ok": True,
        "audience": audience,
        "post_text": post_text,
        "hashtags": hashtags,
        "poll_question": poll_q,
        "poll_options": text_data.get("poll_options", []),
        "image_url": image_url,
    }


@router.get("/webinars/{wid}/adhoc-image.png")
async def get_adhoc_image(wid: str):
    row = await db.adhoc_posts.find_one({"webinar_id": wid}, {"_id": 0})
    if not row or not row.get("file_id"):
        raise HTTPException(404, "No ad-hoc image generated yet")
    return await _stream_gridfs(social_images_fs, row["file_id"], row.get("mime_type") or "image/png")



# ---------- ShowUp Score share image (Pillow → GridFS) ----------
async def _render_and_store_score(wid: str, owner_id: str, w: Dict[str, Any]) -> Dict[str, Any]:
    regs = await db.registrants.count_documents({"webinar_id": wid})
    atts = await db.registrants.count_documents({"webinar_id": wid, "attended": True})
    if regs == 0:
        raise HTTPException(404, "No attendance data yet — score not available")
    rate = round((atts / regs) * 100, 1)
    png = render_showup_score(w["title"], rate, regs, atts)
    prev = await db.showup_scores.find_one({"webinar_id": wid}, {"_id": 0})
    if prev and prev.get("file_id"):
        await _delete_from_gridfs(showup_scores_fs, prev["file_id"])
    file_id = await _put_in_gridfs(showup_scores_fs, f"{wid}-score.png", png, "image/png",
                                    {"webinar_id": wid, "owner_id": owner_id})
    await db.showup_scores.update_one({"webinar_id": wid},
                                       {"$set": {"webinar_id": wid, "owner_id": owner_id,
                                                 "file_id": file_id, "rate": rate,
                                                 "attendees": atts, "registrants": regs,
                                                 "generated_at": now_iso()}}, upsert=True)
    return {"rate": rate, "registrants": regs, "attendees": atts}


@router.post("/webinars/{wid}/showup-score/generate")
async def generate_score(wid: str, user=Depends(get_user)):
    w = await db.webinars.find_one({"id": wid, "owner_id": user["id"]}, {"_id": 0})
    if not w:
        raise HTTPException(404)
    meta = await _render_and_store_score(wid, user["id"], w)
    return {"ok": True, "url": f"/api/webinars/{wid}/showup-score.png", **meta}


@router.get("/webinars/{wid}/showup-score.png")
async def get_score_image(wid: str):
    meta = await db.showup_scores.find_one({"webinar_id": wid}, {"_id": 0})
    if not meta or not meta.get("file_id"):
        w = await db.webinars.find_one({"id": wid}, {"_id": 0})
        if not w:
            raise HTTPException(404)
        await _render_and_store_score(wid, w["owner_id"], w)
        meta = await db.showup_scores.find_one({"webinar_id": wid}, {"_id": 0})
    return await _stream_gridfs(showup_scores_fs, meta["file_id"], "image/png")


@router.get("/webinars/{wid}/showup-score")
async def get_score_meta(wid: str):
    meta = await db.showup_scores.find_one({"webinar_id": wid}, {"_id": 0, "file_id": 0})
    if meta:
        return meta
    w = await db.webinars.find_one({"id": wid}, {"_id": 0})
    if not w:
        raise HTTPException(404)
    regs = await db.registrants.count_documents({"webinar_id": wid})
    atts = await db.registrants.count_documents({"webinar_id": wid, "attended": True})
    rate = round((atts / regs) * 100, 1) if regs else 0
    return {"webinar_id": wid, "rate": rate, "registrants": regs, "attendees": atts,
            "generated_at": None}


# ---------- Circle.so sync + LinkedIn events ----------
@router.post("/circle/sync")
async def circle_sync(user=Depends(get_user)):
    s = await _user_settings_decrypted(user["id"])
    token = s.get("circle_api_key") or ""
    if not token:
        return {"members_synced": 0, "error": "Missing circle_api_key — add it in Settings → Circle.so"}
    members = await circle_sync_members(token)
    upserted = 0
    for m in members:
        email = (m.get("email") or "").lower().strip()
        if not email:
            continue
        await db.community_members.update_one(
            {"owner_id": user["id"], "email": email},
            {"$set": {
                "owner_id": user["id"],
                "member_id": str(m.get("id") or m.get("user_id") or ""),
                "name": m.get("name") or m.get("full_name") or email,
                "email": email,
                "joined_at": m.get("created_at") or m.get("joined_at"),
                "tags": m.get("tags") or [],
                "synced_at": now_iso(),
            }}, upsert=True)
        await db.registrants.update_many({"owner_id": user["id"], "email": email},
                                          {"$set": {"community_joined": True}})
        upserted += 1
    return {"members_synced": upserted}


@router.get("/circle/spaces")
async def list_circle_spaces(user=Depends(get_user)):
    """Helper to populate the space_id picker in Settings."""
    s = await _user_settings_decrypted(user["id"])
    token = s.get("circle_api_key") or ""
    if not token:
        return {"spaces": [], "error": "Missing circle_api_key"}
    from integrations import _circle_get  # local import to avoid cycles
    status, text, data, scheme = await _circle_get(token, "/api/admin/v2/spaces",
                                                     params={"per_page": 100})
    if status >= 400:
        return {"spaces": [], "error": f"{status}: {text[:300]}", "auth_scheme_tried": scheme}
    rows = data.get("records") or data.get("data") or []
    return {"spaces": [{"id": x.get("id"), "name": x.get("name"), "slug": x.get("slug")} for x in rows],
            "auth_scheme_used": scheme}


@router.get("/circle/diagnose")
async def circle_diagnose_route(user=Depends(get_user)):
    """Run a token diagnostic against Circle.so. Surfaces the exact failure reason."""
    s = await _user_settings_decrypted(user["id"])
    return await circle_diagnose(s.get("circle_api_key") or "")


@router.get("/circle/members")
async def list_community(user=Depends(get_user)):
    rows = await db.community_members.find({"owner_id": user["id"]}, {"_id": 0}).to_list(2000)
    return rows


@router.get("/linkedin/events")
async def linkedin_events(user=Depends(get_user)):
    s = await _user_settings_decrypted(user["id"])
    return await linkedin_list_events(
        s.get("linkedin_events_token") or s.get("linkedin_marketing_token") or "",
        s.get("linkedin_org_urn") or "")


# ---------- Test send (per provider) ----------
@router.post("/test-send/{channel}")
async def test_send(channel: str, payload: Dict[str, Any], user=Depends(get_user)):
    s = await _user_settings_decrypted(user["id"])
    image_url = None
    if channel == "instagram" and payload.get("auto_image"):
        img = await db.social_images.find_one({"owner_id": user["id"]}, {"_id": 0})
        if img:
            backend = os.environ.get("PUBLIC_BACKEND_URL") or payload.get("public_backend_url") or ""
            image_url = f"{backend}/api/webinars/{img['webinar_id']}/social-image.png"
    res = await send_dispatch(
        channel, s,
        to_email=payload.get("to_email") or user["email"],
        to_phone=payload.get("to_phone"),
        subject=payload.get("subject") or "ShowUpAI test",
        body=payload.get("body") or "This is a ShowUpAI test message.",
        image_url=image_url,
    )
    return res


# ---------- Manual Send-Now (touch) ----------
# Post-event touches go to one side of the room only (config.TOUCH_DEFS 10 and 11).
POST_EVENT_AUDIENCE = {10: True, 11: False}


def _touch_audience(t: Dict[str, Any]) -> Dict[str, Any]:
    q: Dict[str, Any] = {"webinar_id": t["webinar_id"]}
    attended = POST_EVENT_AUDIENCE.get(t["touch_num"])
    if t.get("trigger") == "after_event_attendees":
        attended = True
    elif t.get("trigger") == "after_event_noshows":
        attended = False
    if attended is True:
        q["attended"] = True
    elif attended is False:
        q["attended"] = {"$ne": True}
    return q


async def _deliver_touch(t: Dict[str, Any], settings: Dict[str, Any], public_backend_url: str = "") -> Dict[str, Any]:
    w = await db.webinars.find_one({"id": t["webinar_id"], "owner_id": t.get("owner_id", "")}, {"_id": 0})
    if not w:
        return {"ok": False, "detail": "Webinar missing"}
    ai_ch = (t.get("ai_copy") or {}).get("channels") or {}
    variant_key = "casual" if t.get("selected_variant") == 1 else "safe"
    delivery_log: List[Dict[str, Any]] = []
    # Picking up an invite list held back by the daily email limit: posts and registrant
    # emails already went out with the first run, so only the rest of the list goes now.
    resume = bool(t.get("invite_backlog"))
    ics_bytes = build_ics(w) if t["touch_num"] == 1 else None
    regs = await db.registrants.find(_touch_audience(t), {"_id": 0}).to_list(5000)
    invitees = await invites.invite_targets(db, t)
    # A resumed send whose list already went out still logs the invite-list result.
    invite_done = bool(t.get("id")) and not invitees and t.get("touch_num") in invites.INVITE_TOUCHES and \
        await db.invitees.count_documents({"webinar_id": t["webinar_id"], "sent_touches": t["id"]}) > 0
    brand = await brand_kit.resolve(db, w.get("owner_id") or t.get("owner_id") or "", public_backend_url)
    settings = {**settings, "_brand": brand}
    labels = link_labels(w, brand.get("cta_label") or "")
    magnet = None
    if "email" in (t.get("channels") or []):
        try:
            magnet = lead_magnet_touch.lead_magnet(
                w, await db.lead_magnets.find_one({"webinar_id": w["id"]}, {"_id": 0}), public_backend_url)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"lead magnet for {t.get('id')} unavailable: {e}")

    # The touch's card (tips, case study, poll, checklist...) goes with every channel.
    card_url = None
    if public_backend_url and touch_visuals.has_visual(t["touch_num"]):
        try:
            card_url = touch_visuals.visual_url(
                public_backend_url, await touch_visuals.ensure_visual(db, social_images_fs, t, w, brand=brand))
        except Exception as e:  # noqa: BLE001
            logger.warning(f"touch card for {t['id']} unavailable: {e}")
    ig_image_url = card_url
    if not ig_image_url and "instagram" in (t.get("channels") or []):
        img = await db.social_images.find_one({"webinar_id": t["webinar_id"]}, {"_id": 0})
        if img and public_backend_url:
            ig_image_url = f"{public_backend_url}/api/webinars/{t['webinar_id']}/social-image.png"

    for ch in t.get("channels") or []:
        if resume and ch != "email":
            continue
        c = ai_ch.get(ch, {}).get(variant_key) or {}
        subject = c.get("subject") or w["title"]
        body = c.get("body") or ""
        if not body:
            delivery_log.append({"channel": ch, "ok": False, "detail": "No copy for this channel yet"})
            continue
        # Post-event attendees get a ShowUp Score share link appended
        if t["touch_num"] == 10 and ch == "email" and public_backend_url:
            score_url = f"{public_backend_url}/api/webinars/{t['webinar_id']}/showup-score.png"
            body = body + f"\n\nYour ShowUp Score from the session, if you want to share it: {score_url}"
        if ch in PERSONAL_CHANNELS:
            if ch == "email" and (invitees or invite_done):
                # Their own copy (written for people who haven't registered), else the registrant email.
                ic = ai_ch.get("email_invite", {}).get(variant_key) or {}
                i_subject, i_body = (ic.get("subject") or subject, ic["body"]) if ic.get("body") else (subject, body)
                i_body = lead_magnet_touch.add_to_email(i_body, t.get("touch_num"), magnet, invite=True)
                delivery_log.append(await _email_invitees(invitees, w, settings, i_subject, i_body, card_url, labels,
                                                          touch_id=t.get("id", ""),
                                                          scheduled_at=t.get("scheduled_at")))
            if resume:
                continue
            if not regs:
                if not (ch == "email" and (invitees or invite_done)):
                    delivery_log.append({"channel": ch, "ok": False,
                                          "detail": "No recipients in audience — share the registration link first"})
                continue
            r_body = lead_magnet_touch.add_to_email(body, t.get("touch_num"), magnet) if ch == "email" else body
            for r in regs:
                if ch == "email" and not r.get("email") or ch == "whatsapp" and not r.get("phone"):
                    continue
                if not attendance.consent_ok(r, ch):
                    continue
                res = await send_dispatch(ch, settings,
                                           to_email=r.get("email"), to_phone=r.get("phone"),
                                           subject=render(subject, w, ch, r), body=render(r_body, w, ch, r),
                                           ics_bytes=ics_bytes if ch == "email" else None, image_url=card_url,
                                           link_labels=labels)
                delivery_log.append({"channel": ch, "recipient": r.get("email") or r.get("phone"),
                                      "ok": res.get("ok"), "detail": res.get("detail")})
                await attendance.record_message(db, owner_id=w.get("owner_id") or "", webinar_id=w["id"], channel=ch,
                                                audience="registrant", recipient=r.get("email") or r.get("phone") or "",
                                                res=res, touch_id=t.get("id", ""), touch_num=t.get("touch_num"),
                                                scheduled_at=t.get("scheduled_at"))
                if ch == "email" and res.get("ok"):
                    await email_quota.use(db, w.get("owner_id") or "", settings)
        else:
            res = await send_dispatch(ch, settings, to_email=None, to_phone=None,
                                       subject=render(subject, w, ch), body=render(body, w, ch),
                                       image_url=ig_image_url if ch == "instagram" else card_url)
            entry = {"channel": ch, "ok": res.get("ok"), "detail": res.get("detail")}
            if res.get("ok") and res.get("external_id"):
                entry["external_id"] = res["external_id"]
                url = post_url(ch, res["external_id"])
                if url:
                    entry["url"] = url
            delivery_log.append(entry)
    ok_any = any(d.get("ok") for d in delivery_log)
    out: Dict[str, Any] = {"ok": ok_any, "log": delivery_log}
    held = next((d for d in delivery_log if d.get("invite_held")), None)
    if held:
        out.update(invite_held=held["invite_held"], resume_at=held["resume_at"])
    if resume:
        # Keep the first run's post and registrant lines; swap in the new invite-list line.
        out["log"] = [d for d in (t.get("delivery_log") or []) if "invite_total" not in d
                      and not str(d.get("recipient") or "").startswith("invite list")] + delivery_log
        out["ok"] = True
    return out


async def _email_invitees(invitees: List[Dict[str, Any]], w: Dict[str, Any], settings: Dict[str, Any],
                          subject: str, body: str, card_url, labels: Dict[str, str],
                          touch_id: str = "", scheduled_at: str = "") -> Dict[str, Any]:
    """Send a warm-up email to the invite list: join links become the registration page,
    and each email carries its own unsubscribe link. Logged as one summary line so a
    big list doesn't flood the touch's delivery log.

    Each invitee records the touches it got (sent_touches) and its last error, so the
    Contacts view shows per-person status and a resumed send skips people already
    emailed. touch.send_progress is updated as the list goes out, for the Status tab.

    With a daily email limit (settings.email_daily_limit) it stops at the limit; the
    rest are "held" and the caller resumes the touch the next day (email_quota)."""
    host = (settings.get("_brand") or {}).get("name") or settings.get("sendgrid_sender_name") or "the host"
    reason = invites.INVITE_FOOTER.format(host=host)
    prior = await db.invitees.count_documents({"webinar_id": w["id"], "sent_touches": touch_id}) if touch_id else 0
    total = prior + len(invitees)
    sent = failed = held = 0
    errors: List[str] = []
    owner = w.get("owner_id") or ""
    left = await email_quota.remaining(db, owner, settings)

    async def progress(done: bool = False) -> None:
        if touch_id:
            await db.touches.update_one({"id": touch_id}, {"$set": {"send_progress": {
                "sent": prior + sent, "failed": failed, "total": total, "done": done, "updated_at": now_iso()}}})

    await progress()
    for i, r in enumerate(invitees, 1):
        if left is not None and left <= 0:
            held = len(invitees) - i + 1
            break
        res = await send_dispatch("email", settings, to_email=r["email"], to_phone=None,
                                  subject=render(subject, w, "email", r, invite=True),
                                  body=render(body, w, "email", r, invite=True),
                                  image_url=card_url, link_labels=labels,
                                  unsubscribe_url=invites.unsubscribe_url(r["id"]), unsubscribe_reason=reason)
        await attendance.record_message(db, owner_id=owner, webinar_id=w["id"], channel="email", audience="invitee",
                                        recipient=r["email"], res=res, touch_id=touch_id, scheduled_at=scheduled_at)
        if res.get("ok"):
            sent += 1
            if left is not None:
                left -= 1
            await email_quota.use(db, owner, settings)
            upd: Dict[str, Any] = {"$inc": {"sends": 1}, "$set": {"last_sent_at": now_iso()},
                                   "$unset": {"last_error": ""}}
            if touch_id:
                upd["$addToSet"] = {"sent_touches": touch_id}
            await db.invitees.update_one({"id": r["id"]}, upd)
        else:
            failed += 1
            err = (res.get("detail") or "Send failed")[:200]
            await db.invitees.update_one({"id": r["id"]}, {"$inc": {"fails": 1},
                                                          "$set": {"last_error": err, "last_failed_at": now_iso()}})
            if len(errors) < 3:
                errors.append(f"{r['email']}: {err[:80]}")
        if i % 25 == 0:
            await progress()
    await progress(done=True)
    detail = f"invite list: {prior + sent} sent, {failed} failed" + (f" ({'; '.join(errors)})" if errors else "")
    out = {"channel": "email", "recipient": f"invite list ({total})", "ok": sent > 0 or prior > 0 or held > 0,
           "detail": detail, "invite_sent": prior + sent, "invite_failed": failed, "invite_total": total}
    if held:
        out["invite_held"] = held
        out["resume_at"] = email_quota.resume_at(scheduled_at)
        out["detail"] += f", {held} waiting for tomorrow's daily limit"
    return out


def post_url(channel: str, external_id: str) -> str:
    """Public link to a post the touch made, for the Status tab."""
    ch = {"linkedin_page": "linkedin", "facebook_page": "facebook"}.get(channel, channel)
    if ch in ("linkedin", "linkedin_personal") and external_id.startswith("urn:li:"):
        return f"https://www.linkedin.com/feed/update/{external_id}/"
    if ch == "facebook" and external_id:
        return f"https://www.facebook.com/{external_id}"
    return ""


# Places no API can post to (LinkedIn company pages without Community Management
# approval, LinkedIn and Facebook groups): the host posts by hand. This gives the
# finished public text (links filled in), the card, and the host's list of places.
SHARE_SOURCE_CHANNELS = ("linkedin_page", "linkedin", "linkedin_personal", "facebook_page", "facebook", "instagram")


def share_targets(w: Dict[str, Any]) -> List[str]:
    out = []
    for line in (w.get("share_targets") or "").splitlines():
        u = line.strip()
        if u.startswith(("https://", "http://")) and u not in out:
            out.append(u)
    return out[:20]


@router.get("/touches/{tid}/share-copy")
async def share_copy(tid: str, channel: str = "", user=Depends(get_user)):
    t = await db.touches.find_one({"id": tid, "owner_id": user["id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Touch not found")
    w = await db.webinars.find_one({"id": t["webinar_id"], "owner_id": user["id"]}, {"_id": 0}) or {}
    ai_ch = (t.get("ai_copy") or {}).get("channels") or {}
    variant = "casual" if t.get("selected_variant") == 1 else "safe"
    order = ([channel] if channel else []) + [c for c in SHARE_SOURCE_CHANNELS if c != channel]
    src = next((c for c in order if (ai_ch.get(c) or {}).get(variant, {}).get("body")), "")
    if not src:
        raise HTTPException(404, "This touch has no social post to share")
    text = render(ai_ch[src][variant]["body"], w, "linkedin_page")   # public: links go to sign-up
    base = (os.environ.get("PUBLIC_BACKEND_URL") or "").rstrip("/")
    image = f"{base}/api/touches/{tid}/visual.jpg" if touch_visuals.has_visual(t["touch_num"]) else ""
    return {"text": text, "source_channel": src, "image_url": image, "targets": share_targets(w)}


@router.get("/touches/{tid}/visual.jpg")
async def touch_visual(tid: str):
    """The touch's card. Public: Instagram, Facebook and email clients fetch it by URL."""
    t = await db.touches.find_one({"id": tid}, {"_id": 0})
    w = await db.webinars.find_one({"id": t["webinar_id"], "owner_id": t.get("owner_id", "")}, {"_id": 0}) if t else None
    row = await touch_visuals.ensure_visual(db, social_images_fs, t, w) if w else None
    if not row:
        raise HTTPException(404, "This touch has no card")
    return await _stream_gridfs(social_images_fs, row["file_id"], "image/jpeg")


# The confirmation every registrant gets the moment they sign up, unless the host has
# approved their own Touch 1 copy. Written as the host, with the calendar step and a
# reply ask: people who save the date and write back are the ones who turn up.
DEFAULT_CONFIRMATION = {
    "email": {
        "subject": "You're in: {{webinar_title}}",
        "body": ("Hi {{first_name}},\n\n"
                 "You're registered for {{webinar_title}} on {{webinar_date}} at {{webinar_time}}.\n\n"
                 "Your link to join:\n{{join_link}}\n\n"
                 "Put it in your calendar now so it doesn't get buried: {{calendar_link}}\n\n"
                 "One favour: hit reply and tell me the one question you want answered. "
                 "I'll do my best to cover it live.\n\n"
                 "See you there,\n{{speaker}}"),
    },
    "whatsapp": {
        "body": ("Hi {{first_name}}, you're in for {{webinar_title}} on {{webinar_date}} at {{webinar_time}}. "
                 "Save this message, the link to join is {{join_link}}"),
    },
}


async def send_confirmation(wid: str, reg_id: str) -> Dict[str, Any]:
    """Confirm one new registrant right away by email (+ calendar invite) and WhatsApp."""
    w = await db.webinars.find_one({"id": wid}, {"_id": 0})
    reg = await db.registrants.find_one({"id": reg_id, "webinar_id": wid}, {"_id": 0})
    if not w or not reg or reg.get("confirmation_sent_at"):
        return {"ok": False, "detail": "nothing to confirm"}
    if (w.get("enabled_touches") or {}).get("1") is False:
        return {"ok": False, "detail": "confirmation turned off for this webinar"}
    t1 = await db.touches.find_one({"webinar_id": wid, "touch_num": 1}, {"_id": 0}) or {}
    if t1 and not (t1.get("ai_copy") or {}).get("channels"):
        from ai import generate_touch_copy
        copy = await generate_touch_copy(w, 1, t1.get("channels") or ["email"],
                                         custom_instructions=await brand_kit.voice_brief(db, w["owner_id"]))
        await db.touches.update_one({"id": t1["id"], "webinar_id": wid}, {"$set": {"ai_copy": copy}})
        t1["ai_copy"] = copy
    approved = t1.get("approval_status") == "approved"
    ai_ch = (t1.get("ai_copy") or {}).get("channels") or {}
    variant = "casual" if t1.get("selected_variant") == 1 else "safe"
    settings = await _user_settings_decrypted(w["owner_id"])

    log: List[Dict[str, Any]] = []
    for ch in t1.get("channels") or ["email"]:
        if ch == "email" and not reg.get("email") or ch == "whatsapp" and not reg.get("phone"):
            continue
        if not attendance.consent_ok(reg, ch):
            continue
        if ch not in PERSONAL_CHANNELS:
            continue
        c = (ai_ch.get(ch) or {}).get(variant) if approved else None
        c = c if c and c.get("body") else DEFAULT_CONFIRMATION.get(ch)
        if not c:
            continue
        c_body = c["body"]
        if ch == "email":
            try:
                c_body = lead_magnet_touch.add_to_email(c_body, 1, lead_magnet_touch.lead_magnet(
                    w, await db.lead_magnets.find_one({"webinar_id": wid}, {"_id": 0}),
                    os.environ.get("PUBLIC_BACKEND_URL", "")))
            except Exception as e:  # noqa: BLE001
                logger.warning(f"lead magnet for confirmation {wid}: {e}")
        res = await send_dispatch(ch, settings, to_email=reg.get("email"), to_phone=reg.get("phone"),
                                  subject=render(c.get("subject") or "You're in: {{webinar_title}}", w, ch, reg),
                                  body=render(c_body, w, ch, reg),
                                  ics_bytes=build_ics(w) if ch == "email" else None,
                                  link_labels=link_labels(w, (settings.get("_brand") or {}).get("cta_label") or ""))
        log.append({"channel": ch, "ok": res.get("ok"), "detail": res.get("detail")})
        await attendance.record_message(db, owner_id=w.get("owner_id") or "", webinar_id=wid, channel=ch,
                                        audience="confirmation", recipient=reg.get("email") if ch == "email"
                                        else reg.get("phone") or "", res=res, touch_id=t1.get("id", ""), touch_num=1)
    ok = any(x["ok"] for x in log)
    await db.registrants.update_one({"id": reg_id}, {"$set": {
        "confirmation_sent_at": now_iso() if ok else None, "confirmation_log": log}})
    return {"ok": ok, "log": log}


@router.post("/touches/{tid}/send-now")
async def send_now(tid: str, request: Request, user=Depends(get_user)):
    t = await db.touches.find_one({"id": tid, "owner_id": user["id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404)
    if t.get("approval_status") != "approved":
        raise HTTPException(400, "Touch must be approved before sending")
    if t.get("sent_status") == "sending":
        raise HTTPException(409, "This touch is being sent right now")
    settings = await _user_settings_decrypted(user["id"])
    public_url = os.environ.get("PUBLIC_BACKEND_URL") or str(request.base_url).rstrip("/")
    await db.touches.update_one({"id": tid, "owner_id": user["id"]},
                                {"$set": {"sent_status": "sending", "sending_started_at": now_iso()}})
    result = await _deliver_touch(t, settings, public_backend_url=public_url)
    upd = {"sent_status": "sent" if result["ok"] else "failed", "sent_at": now_iso(),
           "delivery_log": result.get("log", [])}
    upd.update(_backlog_update(result))
    await db.touches.update_one({"id": tid, "owner_id": user["id"]}, {"$set": upd})
    return result


@router.post("/touches/{tid}/test-email")
async def test_touch_email(tid: str, request: Request, payload: Dict[str, Any] = Body(default={}),
                           user=Depends(get_user)):
    """Send one touch's real email (same copy, brand, card, buttons and footer as the
    live send) to a single address, so the host sees exactly what people will get.
    audience: "invite" (people not yet registered) or "registrant". Nothing is logged
    on the touch and no one else is emailed."""
    t = await db.touches.find_one({"id": tid, "owner_id": user["id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404)
    w = await db.webinars.find_one({"id": t["webinar_id"], "owner_id": user["id"]}, {"_id": 0})
    if not w:
        raise HTTPException(404, "Webinar missing")
    to_email = (payload.get("to_email") or user.get("email") or "").strip()
    if not to_email:
        raise HTTPException(400, "No address to send to")
    audience = "registrant" if payload.get("audience") == "registrant" else "invite"
    public_url = os.environ.get("PUBLIC_BACKEND_URL") or str(request.base_url).rstrip("/")
    settings = await _user_settings_decrypted(user["id"])
    brand = await brand_kit.resolve(db, user["id"], public_url)
    settings = {**settings, "_brand": brand}
    labels = link_labels(w, brand.get("cta_label") or "")
    variant_key = "casual" if t.get("selected_variant") == 1 else "safe"
    ai_ch = (t.get("ai_copy") or {}).get("channels") or {}
    reg_copy = ai_ch.get("email", {}).get(variant_key) or {}
    inv_copy = ai_ch.get("email_invite", {}).get(variant_key) or {}
    c = inv_copy if audience == "invite" and inv_copy.get("body") else reg_copy
    if not c.get("body"):
        raise HTTPException(400, "This touch has no email copy yet")
    card_url = None
    if touch_visuals.has_visual(t["touch_num"]):
        try:
            card_url = touch_visuals.visual_url(
                public_url, await touch_visuals.ensure_visual(db, social_images_fs, t, w, brand=brand))
        except Exception as e:  # noqa: BLE001
            logger.warning(f"touch card for {tid} unavailable: {e}")
    name = (payload.get("first_name") or (user.get("name") or "").split(" ")[0] or "").strip()
    person = {"email": to_email, "name": name, "first_name": name}
    invite = audience == "invite"
    extra: Dict[str, Any] = {}
    if invite:
        host = brand.get("name") or "the host"
        extra = {"unsubscribe_url": invites.unsubscribe_url("test"),
                 "unsubscribe_reason": invites.INVITE_FOOTER.format(host=host)}
    subject = c.get("subject") or w["title"]
    res = await send_dispatch("email", settings, to_email=to_email, to_phone=None,
                              subject=render(subject, w, "email", person, invite=invite),
                              body=render(c["body"], w, "email", person, invite=invite),
                              image_url=card_url, link_labels=labels, **extra)
    return {"ok": bool(res.get("ok")), "detail": res.get("detail"), "to": to_email, "audience": audience}


# ---------- Scheduler tick ----------
def touch_auto_send(t: Dict[str, Any], settings: Dict[str, Any]) -> bool:
    """A touch's own auto-post switch wins; otherwise the per-touch-number default from Settings."""
    if t.get("auto_send") is not None:
        return bool(t["auto_send"])
    return bool((settings.get("per_touch_auto_send") or {}).get(str(t["touch_num"]), False))


def _backlog_update(result: Dict[str, Any]) -> Dict[str, Any]:
    """Touch fields after a run: if the daily email limit held part of the invite list
    back, the touch stays planned and resumes the next day; otherwise it is done."""
    if result.get("invite_held"):
        return {"sent_status": "planned", "invite_backlog": True, "retry_at": result["resume_at"],
                "sent_at": now_iso(), "delivery_log": result.get("log", [])}
    return {"invite_backlog": False}


async def _superseded(t: Dict[str, Any], now: str) -> bool:
    """A held-back list stops once the next invite touch is due: those people get that
    newer email instead (fewest-emails-first puts them at the front of it)."""
    newer = await db.touches.find_one({
        "webinar_id": t["webinar_id"], "owner_id": t.get("owner_id", ""), "approval_status": "approved",
        "touch_num": {"$in": sorted(invites.INVITE_TOUCHES)}, "channels": "email",
        "scheduled_at": {"$gt": t.get("scheduled_at") or "", "$lte": now}}, {"_id": 0, "id": 1})
    return bool(newer)


MAX_SEND_ATTEMPTS = 3
RETRY_DELAY = timedelta(minutes=15)
SENDING_STALE_AFTER = timedelta(minutes=30)


async def scheduler_tick():
    now = datetime.now(timezone.utc).isoformat()
    sent_count = 0
    stale = (datetime.now(timezone.utc) - SENDING_STALE_AFTER).isoformat()
    candidates = await db.touches.find({"approval_status": "approved", "scheduled_at": {"$lte": now},
                                        "$or": [
                                            {"sent_status": "planned",
                                             "$or": [{"retry_at": None}, {"retry_at": {"$lte": now}}]},
                                            # A send cut off by a restart: resume it (people already
                                            # emailed are skipped, see invites.invite_targets).
                                            {"sent_status": "sending", "sending_started_at": {"$lte": stale}},
                                        ]},
                                       {"_id": 0}).to_list(200)
    for t in candidates:
        settings = await _user_settings_decrypted(t["owner_id"])
        if t.get("invite_backlog") and await _superseded(t, now):
            await db.touches.update_one({"id": t["id"], "owner_id": t.get("owner_id", "")},
                                        {"$set": {"sent_status": "sent", "invite_backlog": False,
                                                  "backlog_superseded": True}})
            continue
        if touch_auto_send(t, settings) or t.get("invite_backlog"):
            # Claim it first, so a second tick or a Send-now can't start the same send.
            claimed = await db.touches.update_one(
                {"id": t["id"], "sent_status": t.get("sent_status"),
                 "sending_started_at": t.get("sending_started_at")},
                {"$set": {"sent_status": "sending", "sending_started_at": now_iso()}})
            if not claimed.modified_count:
                continue
            public_url = os.environ.get("PUBLIC_BACKEND_URL", "")
            result = await _deliver_touch(t, settings, public_backend_url=public_url)
            attempts = int(t.get("send_attempts") or 0) + 1
            upd: Dict[str, Any] = {"sent_status": "sent" if result["ok"] else "failed",
                                   "sent_at": now_iso(), "send_attempts": attempts,
                                   "delivery_log": result.get("log", [])}
            if not result["ok"] and attempts < MAX_SEND_ATTEMPTS:
                # Nothing went out at all, so a retry can't double-post. Try again shortly.
                upd.update(sent_status="planned", sent_at=None,
                           retry_at=(datetime.now(timezone.utc) + RETRY_DELAY).isoformat())
            upd.update(_backlog_update(result))
            await db.touches.update_one({"id": t["id"], "owner_id": t.get("owner_id", "")}, {"$set": upd})
            if result.get("ok"):
                sent_count += 1
        else:
            await db.touches.update_one({"id": t["id"], "owner_id": t.get("owner_id", "")},
                                          {"$set": {"sent_status": "queued", "sent_at": now_iso()}})

    # Auto-archive webinars 2 days after event date
    try:
        from datetime import timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        archived = await db.webinars.update_many(
            {"starts_at": {"$lt": cutoff}, "status": {"$nin": ["archived", "completed"]}},
            {"$set": {"status": "archived"}}
        )
        if archived.modified_count:
            logger.info(f"Auto-archived {archived.modified_count} webinars")
    except Exception as e:
        logger.error(f"Auto-archive error: {e}")

    logger.info(f"Scheduler tick: {sent_count} touches delivered")


# ---------- Schedule overview (calendar feed) ----------
@router.get("/schedule")
async def get_schedule(user=Depends(get_user)):
    """Return all pending/planned touches with scheduling info for the calendar view."""
    touches = await db.touches.find(
        {"owner_id": user["id"], "sent_status": {"$in": ["planned", "queued"]}},
        {"_id": 0}
    ).to_list(1000)
    settings = await db.settings.find_one({"owner_id": user["id"]}, {"_id": 0, "per_touch_auto_send": 1}) or {}

    # Bulk fetch webinars (no N+1)
    wid_set = list({t["webinar_id"] for t in touches})
    webinars_list = await db.webinars.find(
        {"id": {"$in": wid_set}}, {"_id": 0, "id": 1, "title": 1, "starts_at": 1, "status": 1}
    ).to_list(500)
    wmap = {w["id"]: w for w in webinars_list}

    result = []
    for t in touches:
        w = wmap.get(t["webinar_id"], {})
        result.append({
            "touch_id": t["id"],
            "touch_num": t["touch_num"],
            "touch_name": t["name"],
            "trigger": t["trigger"],
            "scheduled_at": t.get("scheduled_at"),
            "approval_status": t["approval_status"],
            "sent_status": t["sent_status"],
            "channels": t.get("channels", []),
            "auto_send": touch_auto_send(t, settings),
            "send_attempts": t.get("send_attempts") or 0,
            "webinar_id": t["webinar_id"],
            "webinar_title": w.get("title", "?"),
            "webinar_starts_at": w.get("starts_at"),
            "webinar_status": w.get("status", "?"),
        })

    result.sort(key=lambda x: (x.get("scheduled_at") or "9999"))
    return result


# ══════════════════════════════════════════════
# EMAIL ANALYTICS — open, click, bounce, unsub
# ══════════════════════════════════════════════

@router.get("/email-analytics")
async def email_analytics(user=Depends(get_user)):
    """Aggregate email stats across all sent touches — pulled from Brevo."""
    import httpx
    from datetime import datetime, timedelta

    settings = await db.settings.find_one({"owner_id": user["id"]}, {"_id": 0})
    if not settings or not settings.get("brevo_api_key"):
        return {"error": "Brevo not configured", "stats": {}, "touches": []}

    api_key = settings["brevo_api_key"]

    # Get all sent email touches for this user
    sent_touches = await db.touches.find(
        {"owner_id": user["id"], "sent_status": "sent", "channels": {"$in": ["email"]}},
        {"_id": 0}
    ).sort("updated_at", -1).to_list(100)

    # Pull Brevo campaign/transactional stats
    headers = {"api-key": api_key, "Content-Type": "application/json"}

    # Overall transactional stats last 30 days
    start_date = (datetime.utcnow() - timedelta(days=30)).strftime("%Y-%m-%d")
    end_date = datetime.utcnow().strftime("%Y-%m-%d")

    aggregate = {
        "sent": 0, "delivered": 0, "opens": 0, "unique_opens": 0,
        "clicks": 0, "unique_clicks": 0, "bounces": 0,
        "soft_bounces": 0, "hard_bounces": 0, "unsubscribes": 0,
        "spam": 0,
    }

    touch_stats = []
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            # Overall transactional email stats
            r = await client.get(
                "https://api.brevo.com/v3/smtp/statistics/aggregatedReport",
                headers=headers,
                params={"startDate": start_date, "endDate": end_date, "days": 30}
            )
            if r.status_code == 200:
                data = r.json()
                aggregate["sent"]          = data.get("requests", 0)
                aggregate["delivered"]     = data.get("delivered", 0)
                aggregate["opens"]         = data.get("opens", 0)
                aggregate["unique_opens"]  = data.get("uniqueOpens", 0)
                aggregate["clicks"]        = data.get("clicks", 0)
                aggregate["unique_clicks"] = data.get("uniqueClicks", 0)
                aggregate["bounces"]       = data.get("hardBounces", 0) + data.get("softBounces", 0)
                aggregate["hard_bounces"]  = data.get("hardBounces", 0)
                aggregate["soft_bounces"]  = data.get("softBounces", 0)
                aggregate["unsubscribes"]  = data.get("unsubscribes", 0)
                aggregate["spam"]          = data.get("spamReports", 0)

            # Per-day stats for chart
            r2 = await client.get(
                "https://api.brevo.com/v3/smtp/statistics/reports",
                headers=headers,
                params={"startDate": start_date, "endDate": end_date, "days": 30}
            )
            daily = []
            if r2.status_code == 200:
                reports = r2.json().get("reports", [])
                for day in reports:
                    daily.append({
                        "date": day.get("date", ""),
                        "sent": day.get("requests", 0),
                        "opens": day.get("opens", 0),
                        "clicks": day.get("clicks", 0),
                        "bounces": day.get("hardBounces", 0) + day.get("softBounces", 0),
                        "unsubscribes": day.get("unsubscribes", 0),
                    })

            # Per-touch stats — enrich with webinar info
            for t in sent_touches[:20]:
                w = await db.webinars.find_one({"id": t["webinar_id"]}, {"_id": 0, "title": 1})
                touch_stats.append({
                    "touch_id": t["id"],
                    "touch_num": t["touch_num"],
                    "touch_name": t["name"],
                    "touch_type": t.get("ai_copy", {}).get("touch_type", "reminder"),
                    "webinar_title": w["title"] if w else "?",
                    "webinar_id": t["webinar_id"],
                    "sent_at": t.get("updated_at"),
                    "registrant_count": t.get("registrant_count", 0),
                    "delivery_log": t.get("delivery_log", []),
                    # Individual stats not available in transactional free plan
                    # but message IDs stored for webhook enrichment
                    "message_ids": [
                        log.get("external_id") for log in t.get("delivery_log", [])
                        if log.get("channel") == "email" and log.get("external_id")
                    ],
                })

    except Exception as e:
        return {"error": str(e), "stats": aggregate, "touches": touch_stats, "daily": []}

    # Computed rates
    sent = aggregate["sent"] or 1
    rates = {
        "open_rate":    round(aggregate["unique_opens"] / sent * 100, 1),
        "click_rate":   round(aggregate["unique_clicks"] / sent * 100, 1),
        "bounce_rate":  round(aggregate["bounces"] / sent * 100, 1),
        "unsub_rate":   round(aggregate["unsubscribes"] / sent * 100, 1),
        "delivery_rate":round(aggregate["delivered"] / sent * 100, 1),
    }

    return {
        "stats": aggregate,
        "rates": rates,
        "daily": daily,
        "touches": touch_stats,
        "period": f"{start_date} to {end_date}",
    }


# ══════════════════════════════════════════════
# WE'RE LIVE — instant broadcast to all registrants
# ══════════════════════════════════════════════
async def _send_each(settings: Dict[str, Any], w: Dict[str, Any], regs: List[Dict[str, Any]],
                     subject: str, body: str, whatsapp: str = "") -> int:
    """Personalised email (and WhatsApp when a template is given) to each registrant."""
    sent = 0
    labels = link_labels(w, (settings.get("_brand") or {}).get("cta_label") or "")
    for reg in regs:
        if reg.get("email"):
            res = await send_dispatch("email", settings, to_email=reg["email"], to_phone=None,
                                      subject=render(subject, w, "email", reg), body=render(body, w, "email", reg),
                                      link_labels=labels)
            sent += bool(res.get("ok"))
        if whatsapp and reg.get("phone"):
            await send_dispatch("whatsapp", settings, to_email=None, to_phone=reg["phone"],
                                subject="", body=render(whatsapp, w, "whatsapp", reg))
    return sent


@router.post("/webinars/{wid}/go-live")
async def go_live(wid: str, user=Depends(get_user)):
    """Send instant 'We are live!' message to all registrants who haven't joined."""
    w = await db.webinars.find_one({"id": wid, "owner_id": user["id"]}, {"_id": 0})
    if not w:
        raise HTTPException(404)
    registrants = await db.registrants.find({"webinar_id": wid, "attended": {"$ne": True}},
                                            {"_id": 0}).to_list(5000)
    if not registrants:
        return {"ok": True, "sent": 0, "message": "No registrants to notify"}

    settings = await _user_settings_decrypted(user["id"])
    sent = await _send_each(
        settings, w, registrants,
        "We're live now: {{webinar_title}}",
        "Hi {{first_name}},\n\nWe've just started. Jump in here: {{join_link}}\n\n"
        "You haven't missed anything that matters yet.\n\n{{speaker}}",
        whatsapp="{{first_name}}, we're live now. Join here: {{join_link}}")

    await db.webinars.update_one({"id": wid}, {"$set": {"went_live_at": now_iso()}})
    # The scheduled "live now" touch would say the same thing again.
    await db.touches.update_many({"webinar_id": wid, "touch_num": 12, "sent_status": {"$in": ["planned", "queued"]}},
                                 {"$set": {"sent_status": "sent", "sent_at": now_iso(),
                                           "delivery_log": [{"channel": "email", "ok": True, "detail": "Sent by Go live"}]}})
    return {"ok": True, "sent": sent, "total": len(registrants)}


# ══════════════════════════════════════════════
# POST-WEBINAR — no-show FOMO + takeaways
# ══════════════════════════════════════════════
@router.post("/webinars/{wid}/post-webinar")
async def post_webinar_sequence(wid: str, payload: dict = Body(default={}), user=Depends(get_user)):
    """Send post-webinar sequences to attendees and no-shows separately."""
    w = await db.webinars.find_one({"id": wid, "owner_id": user["id"]}, {"_id": 0})
    if not w:
        raise HTTPException(404)

    recording = (payload.get("recording_url") or "").strip()
    if recording:
        # Stored so touches 10/11 can use {{recording_link}} too.
        await db.webinars.update_one({"id": wid}, {"$set": {"recording_url": recording}})
        w["recording_url"] = recording

    settings = await _user_settings_decrypted(user["id"])
    registrants = await db.registrants.find({"webinar_id": wid}, {"_id": 0}).to_list(5000)
    attendees = [r for r in registrants if r.get("attended")]
    no_shows = [r for r in registrants if not r.get("attended")]
    rec_line = ("Here's the recording if you want to rewatch any part: {{recording_link}}" if recording
                else "I'll send the recording as soon as it's ready.")
    from ai import load_kit
    takeaways = (await load_kit(wid)).get("takeaways") or []
    topics = [x.strip() for x in re.split(r"[,\n;]", w.get("key_topics") or "") if x.strip()][:3]
    todo = ("Three things worth doing this week:\n" + "\n".join(f"- {x}" for x in takeaways[:3]) + "\n\n"
            ) if takeaways else ""
    covered = todo.replace("Three things worth doing this week", "The short version, so you can use it today") or (
        ("We covered:\n" + "\n".join(f"- {x}" for x in topics) + "\n\n") if topics else "")

    sent_att = await _send_each(
        settings, w, attendees, "Thanks for coming: {{webinar_title}}",
        "Hi {{first_name}},\n\nThanks for spending the time with us today.\n\n" + todo + rec_line +
        "\n\nWhat was the one thing you're going to try first? Hit reply, I read every answer.\n\n{{speaker}}")
    sent_ns = await _send_each(
        settings, w, no_shows, "Sorry we missed you: {{webinar_title}}",
        "Hi {{first_name}},\n\nWe missed you today. No stress, it happens.\n\n" + covered +
        ("Watch the recording here: {{recording_link}}" if recording
         else "I'll send you the recording as soon as it's ready.") +
        "\n\n{{speaker}}")

    return {
        "ok": True,
        "attendees_emailed": sent_att,
        "no_shows_emailed": sent_ns,
        "total_registrants": len(registrants)
    }


@router.post("/webinars/{wid}/carousel/generate")
async def generate_carousel(wid: str, payload: Dict[str, Any] = Body(default={}), user=Depends(get_user)):
    """Generate full carousel (all slides) as ZIP download."""
    w = await db.webinars.find_one({"id": wid, "owner_id": user["id"]}, {"_id": 0})
    if not w:
        raise HTTPException(404)
    
    from image_gen import make_carousel_preview, make_slide, brand_context
    import asyncio, zipfile, io, base64
    brand = await brand_context(db, w)
    
    groq_key = os.environ.get("GROQ_API_KEY", "")
    slides_content = []
    
    if groq_key:
        try:
            from groq import Groq as G
            def _gen():
                g = G(api_key=groq_key)
                resp = g.chat.completions.create(
                    model="openai/gpt-oss-20b", extra_body={"reasoning_effort": "low"},
                    messages=[{"role": "user", "content": f"""Create 4 LinkedIn carousel slides about: {w.get('title','')}
Audience: {w.get('target_audience','webinar hosts')}
Return ONLY JSON: {{"slides": [{{"heading": "max 40 chars", "body": "max 120 chars"}}]}}"""}],
                    max_tokens=2000, temperature=0.7,
                )
                return resp.choices[0].message.content
            import json, re
            loop = asyncio.get_event_loop()
            raw = await loop.run_in_executor(None, _gen)
            m = re.search(r'\{.*\}', raw, re.DOTALL)
            if m:
                slides_content = json.loads(m.group()).get("slides", [])
        except Exception as e:
            logger.error(f"Carousel gen: {e}")
    
    if not slides_content:
        slides_content = [
            {"heading": "Why it matters", "body": "What changes for you once this is sorted."},
            {"heading": "Where it goes wrong", "body": "The mistake most people make, and how to spot it early."},
            {"heading": "What works instead", "body": "A simple approach you can use straight away."},
            {"heading": "Go further, live", "body": "We walk through it step by step in the session."},
        ]
    
    total = len(slides_content) + 2
    loop = asyncio.get_event_loop()
    all_slides = []
    
    # Cover
    cover = await loop.run_in_executor(None, make_slide, 0, total, 
                                        w.get('title',''), 
                                        f"For {w.get('target_audience','')}" if w.get('target_audience') else "Swipe →",
                                        True, False, brand)
    all_slides.append(("slide_01_cover.png", cover))
    
    # Content slides
    for i, s in enumerate(slides_content):
        slide = await loop.run_in_executor(None, make_slide, i+1, total,
                                           s["heading"], s["body"], False, False, brand)
        all_slides.append((f"slide_{i+2:02d}.png", slide))

    # CTA
    cta = await loop.run_in_executor(None, make_slide, total-1, total, "", "", False, True, brand)
    all_slides.append((f"slide_{total:02d}_cta.png", cta))
    
    # Pack ZIP
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        for name, data in all_slides:
            zf.writestr(name, data)
    
    zip_bytes = zip_buf.getvalue()
    b64 = base64.b64encode(zip_bytes).decode()
    
    return {
        "ok": True,
        "slides": len(all_slides),
        "base64": f"data:application/zip;base64,{b64}",
        "filename": f"carousel-{w.get('title','webinar')[:30]}.zip"
    }


# ---------- Campaign status (Status tab) ----------
@router.get("/webinars/{wid}/campaign-status")
async def campaign_status(wid: str, user=Depends(get_user)):
    """Schedule, email results, live send progress and posts for every touch of a webinar."""
    import campaign_status as cs
    w = await db.webinars.find_one({"id": wid, "owner_id": user["id"]}, {"_id": 0})
    if not w:
        raise HTTPException(404)
    settings = await _user_settings_decrypted(user["id"])
    return await cs.build(db, w, settings, touch_auto_send)


@router.post("/webinars/{wid}/linkedin-stats/refresh")
async def linkedin_stats_refresh(wid: str, user=Depends(get_user)):
    """Re-read likes/comments of this webinar's LinkedIn posts (cached 30 min per touch)."""
    import campaign_status as cs
    w = await db.webinars.find_one({"id": wid, "owner_id": user["id"]}, {"_id": 1})
    if not w:
        raise HTTPException(404)
    settings = await _user_settings_decrypted(user["id"])
    return {"ok": True, "refreshed": await cs.refresh_linkedin_stats(db, user["id"], wid, settings)}
