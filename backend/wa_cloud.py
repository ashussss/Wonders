"""WhatsApp Cloud API (Meta), called directly with the tenant's own phone number ID and token.

No middleman: the tenant pays Meta directly. Replies inside the 24h customer-service window are
free (first 1,000 per month per number, per Meta). Messages outside the window must use an approved
template (settings wa_template_name, one body variable). Also parses Meta's webhook payloads."""
import hashlib
import hmac
import logging
import re
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger("showup.wa")
GRAPH = "https://graph.facebook.com/v21.0"
OUTSIDE_WINDOW = {131047, 131026}        # re-engagement message / undeliverable outside the window
STOP_WORDS = {"stop", "unsubscribe", "cancel", "end", "quit", "stop all"}
START_WORDS = {"start", "unstop", "subscribe"}


def digits(phone: Any) -> str:
    return re.sub(r"\D", "", str(phone or ""))


def configured(s: Dict[str, Any]) -> bool:
    return bool(s.get("wa_phone_number_id") and s.get("wa_token"))


def verify_signature(app_secret: str, raw: bytes, header: str) -> bool:
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    want = hmac.new(app_secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header.split("=", 1)[1])


def _param(text: str) -> str:
    """Template variables can't hold newlines, tabs or 4+ spaces in a row."""
    return re.sub(r"\s{2,}", " ", text.replace("\n", " ").replace("\t", " ")).strip()[:1000]


async def _post(s: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    url = f"{GRAPH}/{s['wa_phone_number_id']}/messages"
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(url, json={"messaging_product": "whatsapp", **payload},
                             headers={"Authorization": f"Bearer {s['wa_token']}"})
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"WhatsApp didn't answer: {str(e)[:120]}"}
    j: Dict[str, Any] = {}
    try:
        j = r.json()
    except Exception:  # noqa: BLE001
        pass
    if r.status_code < 300 and j.get("messages"):
        return {"ok": True, "id": j["messages"][0].get("id", "")}
    err = j.get("error") or {}
    return {"ok": False, "code": err.get("code"), "detail": f"{r.status_code}: {str(err.get('message') or r.text)[:200]}"}


async def send(s: Dict[str, Any], to: str, body: str, allow_template: bool = True) -> Dict[str, Any]:
    """Free text first (works inside the 24h window), then the approved template if Meta refuses."""
    if not configured(s):
        return {"ok": False, "detail": "Add your WhatsApp Cloud API phone number ID and token in Settings"}
    to = digits(to)
    res = await _post(s, {"to": to, "type": "text", "text": {"body": body[:4000], "preview_url": True}})
    if res["ok"] or res.get("code") not in OUTSIDE_WINDOW:
        return res
    tpl = (s.get("wa_template_name") or "").strip()
    if not (allow_template and tpl):
        return {"ok": False, "code": res.get("code"), "outside_window": True,
                "detail": "This person hasn't messaged in the last 24 hours, so WhatsApp only allows an approved "
                          "template. Add a template name in Settings."}
    res = await _post(s, {"to": to, "type": "template", "template": {
        "name": tpl, "language": {"code": (s.get("wa_template_lang") or "en_GB").strip()},
        "components": [{"type": "body", "parameters": [{"type": "text", "text": _param(body)}]}]}})
    res["template"] = True
    return res


def parse_webhook(body: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Meta's payload -> {"messages": [...], "statuses": [...]} for one or more numbers."""
    msgs: List[Dict[str, Any]] = []
    stats: List[Dict[str, Any]] = []
    for entry in body.get("entry") or []:
        for ch in entry.get("changes") or []:
            v = ch.get("value") or {}
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in v.get("contacts") or []}
            pid = (v.get("metadata") or {}).get("phone_number_id", "")
            for m in v.get("messages") or []:
                kind = m.get("type")
                text = (m.get("text") or {}).get("body") if kind == "text" else \
                    ((m.get("button") or {}).get("text") or
                     ((m.get("interactive") or {}).get("button_reply") or {}).get("title") or f"[{kind}]")
                msgs.append({"id": m.get("id"), "from": m.get("from"), "name": names.get(m.get("from"), ""),
                             "text": text or "", "at": m.get("timestamp"), "phone_number_id": pid})
            for st in v.get("statuses") or []:
                stats.append({"id": st.get("id"), "status": st.get("status"), "to": st.get("recipient_id"),
                              "error": ((st.get("errors") or [{}])[0].get("title") or "")[:200]})
    return {"messages": msgs, "statuses": stats}
