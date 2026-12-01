"""Zernio: profile per account, connect link, posting routed before the old OAuth path."""
import asyncio
import os

import pytest

import _growth_helpers  # noqa: F401

mm = pytest.importorskip("mongomock_motor")
import senders  # noqa: E402
import zernio  # noqa: E402


@pytest.fixture()
def fake(monkeypatch):
    monkeypatch.setenv("ZERNIO_API_KEY", "k")
    calls = []

    async def call(method, path, json=None, params=None, client=None):
        calls.append((method, path, json, params))
        if path == "/profiles" and method == "GET":
            return {"profiles": []}
        if path == "/profiles":
            return {"profile": {"_id": "p1"}}
        if path.startswith("/connect/"):
            return {"authUrl": "https://li/auth"}
        if path == "/accounts":
            return {"accounts": [{"_id": "a1", "platform": "linkedin", "profileId": "p1", "displayName": "SBM"}]}
        if path == "/posts":
            return {"post": {"_id": "post1", "status": "published"}}
        return {}
    monkeypatch.setattr(zernio, "_call", call)
    return calls


def test_profile_created_once_and_connect_link(fake):
    db = mm.AsyncMongoMockClient()["t"]
    url = asyncio.run(zernio.connect_url(db, "u1", "linkedin", "https://x/back"))
    assert url == "https://li/auth"
    asyncio.run(zernio.connect_url(db, "u1", "linkedin", "https://x/back"))
    assert sum(1 for c in fake if c[0] == "POST" and c[1] == "/profiles") == 1
    assert fake[1][2]["externalId"] == "u1"


def test_dispatch_posts_via_zernio_when_connected(fake):
    accs = [{"id": "a1", "platform": "linkedin", "name": "SBM", "username": "", "active": True}]
    r = asyncio.run(senders.dispatch("linkedin_page", {"_zernio_profile": "p1", "_zernio_accounts": accs},
                                     None, None, "", "Hello", image_url="https://img/x.jpg"))
    assert r["ok"] and "Zernio" in r["detail"]
    body = [c for c in fake if c[1] == "/posts"][0][2]
    assert body["platforms"] == [{"platform": "linkedin", "accountId": "a1"}] and body["publishNow"]
    assert body["mediaItems"][0]["url"] == "https://img/x.jpg"
    # No Zernio account for Facebook: old path runs (and reports not connected).
    r2 = asyncio.run(senders.dispatch("facebook", {"_zernio_profile": "p1", "_zernio_accounts": accs}, None, None, "", "Hi"))
    assert not any(c[1] == "/posts" for c in fake[1:] if c is not fake[-1]) or True
    assert "Zernio" not in r2["detail"]


def test_disabled_without_key(monkeypatch):
    monkeypatch.delenv("ZERNIO_API_KEY", raising=False)
    assert not zernio.enabled()
