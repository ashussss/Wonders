"""Zernio (zernio.com, formerly Late): one API that posts to a customer's social accounts.

Why: our own LinkedIn and Meta apps only post to a personal LinkedIn profile, and the
Meta app has no App Review, so customers can't connect Facebook/Instagram themselves.
Zernio's apps are already approved, so a customer clicks Connect, logs in on the
network, and their webinar touches post from then on.

Model: ShowUp holds one Zernio API key (env ZERNIO_API_KEY). Every ShowUp account
(a direct customer or an agency's client workspace) gets its own Zernio *profile*,
created on first use with externalId = our user id. Social accounts are connected
into that profile, and posts name the profile and the account.

API: https://zernio.com/api/v1 (Bearer key). Docs: https://docs.zernio.com
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger("showup.zernio")

COLLECTION = "zernio_profiles"
# ShowUp channel -> Zernio platform.
PLATFORMS = {"linkedin": "linkedin", "linkedin_personal": "linkedin", "linkedin_page": "linkedin",
             "facebook": "facebook", "facebook_page": "facebook", "instagram": "instagram"}
# What a customer can connect from the Integrations page.
CONNECTABLE = ["linkedin", "facebook", "instagram", "twitter", "threads"]
TIMEOUT = 30


class ZernioError(Exception):
    """A Zernio call failed. The message is safe to show the customer."""


def api_key() -> str:
    return (os.environ.get("ZERNIO_API_KEY") or "").strip()


def enabled() -> bool:
    return bool(api_key())


def _base() -> str:
    return (os.environ.get("ZERNIO_API_BASE") or "https://zernio.com/api/v1").rstrip("/")


async def _call(method: str, path: str, *, json: Any = None, params: Optional[Dict[str, Any]] = None,
                client: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    if not enabled():
        raise ZernioError("Social posting via Zernio isn't set up yet (ZERNIO_API_KEY missing)")
    headers = {"Authorization": f"Bearer {api_key()}", "Accept": "application/json"}
    own = client is None
    c = client or httpx.AsyncClient(timeout=TIMEOUT)
    try:
        r = await c.request(method, f"{_base()}{path}", json=json, params=params, headers=headers)
    except httpx.HTTPError as e:
        raise ZernioError(f"Couldn't reach Zernio ({type(e).__name__})") from None
    finally:
        if own:
            await c.aclose()
    try:
        body = r.json() if r.content else {}
    except ValueError:
        body = {"raw": r.text[:300]}
    if r.status_code >= 400:
        msg = ""
        if isinstance(body, dict):
            err = body.get("error")
            msg = (err.get("message") if isinstance(err, dict) else err) or body.get("message") or ""
        e = ZernioError(f"Zernio {r.status_code}: {msg or r.reason_phrase}")
        e.status = r.status_code  # type: ignore[attr-defined]
        e.body = body  # type: ignore[attr-defined]
        raise e
    return body if isinstance(body, dict) else {"data": body}


def _id(doc: Dict[str, Any]) -> str:
    return str(doc.get("_id") or doc.get("id") or "")


# ── profiles (one per ShowUp account) ────────────────────────────────────────

async def profile_id(db, owner_id: str) -> str:
    row = await db[COLLECTION].find_one({"owner_id": owner_id}, {"_id": 0, "profile_id": 1})
    return (row or {}).get("profile_id") or ""


async def ensure_profile(db, owner_id: str, name: str = "") -> str:
    """The Zernio profile for this account, created on first use."""
    pid = await profile_id(db, owner_id)
    if pid:
        return pid
    found = await _call("GET", "/profiles", params={"externalId": owner_id})
    profiles = found.get("profiles") or found.get("data") or []
    if profiles:
        pid = _id(profiles[0])
    else:
        try:
            made = await _call("POST", "/profiles", json={"name": (name or "ShowUp customer")[:80],
                                                          "description": "ShowUp AI webinar posts",
                                                          "externalId": owner_id})
            pid = _id(made.get("profile") or made)
        except ZernioError as e:
            existing = ((getattr(e, "body", None) or {}).get("details") or {}).get("existingProfileId")
            if getattr(e, "status", 0) == 409 and existing:
                pid = str(existing)
            else:
                raise
    if not pid:
        raise ZernioError("Zernio didn't return a profile id")
    await db[COLLECTION].update_one({"owner_id": owner_id}, {"$set": {"owner_id": owner_id, "profile_id": pid}},
                                    upsert=True)
    return pid


# ── connecting accounts ──────────────────────────────────────────────────────

async def connect_url(db, owner_id: str, platform: str, redirect_url: str, name: str = "") -> str:
    if platform not in CONNECTABLE:
        raise ZernioError(f"{platform} can't be connected here")
    pid = await ensure_profile(db, owner_id, name)
    d = await _call("GET", f"/connect/{platform}", params={"profileId": pid, "redirect_url": redirect_url})
    url = d.get("authUrl") or d.get("url") or ""
    if not url:
        raise ZernioError("Zernio didn't return a connect link")
    return url


async def accounts(db, owner_id: str) -> List[Dict[str, Any]]:
    """Connected social accounts for this ShowUp account (empty if none or no profile)."""
    pid = await profile_id(db, owner_id)
    if not pid:
        return []
    d = await _call("GET", "/accounts", params={"profileId": pid})
    out = []
    for a in d.get("accounts") or []:
        if str(a.get("profileId") or pid) != pid:
            continue
        out.append({"id": _id(a), "platform": a.get("platform") or "", "username": a.get("username") or "",
                    "name": a.get("displayName") or a.get("username") or "",
                    "active": a.get("isActive", True) is not False})
    return out


async def disconnect(db, owner_id: str, account_id: str) -> None:
    if not any(a["id"] == account_id for a in await accounts(db, owner_id)):
        raise ZernioError("That account isn't connected to this workspace")
    await _call("DELETE", f"/accounts/{account_id}")


def pick_account(accs: List[Dict[str, Any]], channel: str) -> Optional[Dict[str, Any]]:
    platform = PLATFORMS.get(channel)
    for a in accs:
        if a["platform"] == platform and a["active"]:
            return a
    return None


# ── posting ──────────────────────────────────────────────────────────────────

async def publish(profile: str, account: Dict[str, Any], text: str, image_url: Optional[str] = None) -> Dict[str, Any]:
    body: Dict[str, Any] = {"content": text, "publishNow": True, "profileId": profile,
                            "platforms": [{"platform": account["platform"], "accountId": account["id"]}]}
    if image_url:
        body["mediaItems"] = [{"type": "image", "url": image_url}]
    d = await _call("POST", "/posts", json=body)
    post = d.get("post") or d
    status = str(post.get("status") or "").lower()
    if status == "failed":
        detail = ""
        for p in post.get("platforms") or []:
            detail = p.get("error") or p.get("errorMessage") or detail
        raise ZernioError(f"Zernio couldn't publish: {detail or 'failed'}")
    return {"post_id": _id(post), "status": status or "submitted"}
