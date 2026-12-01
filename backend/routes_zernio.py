"""Social accounts through Zernio: connect, list, disconnect (Integrations page).

Every ShowUp account, including an agency's client workspace (its token acts as the
client), gets its own Zernio profile, so each client's posts go to their own accounts.
"""
import os

from fastapi import APIRouter, Body, Depends, HTTPException

import zernio
from auth_utils import get_user
from database import db

router = APIRouter(prefix="/api")
FRONTEND_URL = os.environ.get("FRONTEND_URL", "https://showupai.live").rstrip("/")


def _fail(e: zernio.ZernioError):
    raise HTTPException(502 if getattr(e, "status", 0) >= 500 or not getattr(e, "status", 0) else 400, str(e))


@router.get("/zernio/status")
async def zernio_status(user=Depends(get_user)):
    if not zernio.enabled():
        return {"enabled": False, "accounts": [], "platforms": zernio.CONNECTABLE}
    try:
        accs = await zernio.accounts(db, user["id"])
    except zernio.ZernioError as e:
        return {"enabled": True, "accounts": [], "platforms": zernio.CONNECTABLE, "error": str(e)}
    return {"enabled": True, "accounts": accs, "platforms": zernio.CONNECTABLE}


@router.post("/zernio/connect/{platform}")
async def zernio_connect(platform: str, payload: dict = Body(default={}), user=Depends(get_user)):
    """Returns the network's login link. After login the browser comes back to
    /app/integrations?zernio=connected&platform=..."""
    back = (payload.get("return_path") or "/app/integrations").strip()
    if not back.startswith("/") or back.startswith("//"):
        back = "/app/integrations"
    sep = "&" if "?" in back else "?"
    redirect = f"{FRONTEND_URL}{back}{sep}zernio=connected&platform={platform}"
    try:
        url = await zernio.connect_url(db, user["id"], platform, redirect, name=user.get("name") or user.get("email") or "")
    except zernio.ZernioError as e:
        _fail(e)
    return {"auth_url": url}


@router.delete("/zernio/accounts/{account_id}")
async def zernio_disconnect(account_id: str, user=Depends(get_user)):
    try:
        await zernio.disconnect(db, user["id"], account_id)
    except zernio.ZernioError as e:
        _fail(e)
    return {"ok": True}
