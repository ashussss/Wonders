"""POST /api/leads/setup-request: validation, honeypot, saving. Mongo is faked."""
import os

import _growth_helpers  # noqa: F401  (puts backend/ on sys.path)
from fastapi import FastAPI
from fastapi.testclient import TestClient

os.environ.setdefault("JWT_SECRET", "test")
import routes_leads  # noqa: E402


class _Coll:
    def __init__(self):
        self.docs = []

    async def insert_one(self, d):
        self.docs.append(d)

    async def update_one(self, q, u, upsert=False):
        self.docs.append(q)


class _DB:
    def __init__(self):
        self.setup_requests = _Coll()
        self.blog_subscribers = _Coll()


def _client(monkeypatch):
    fake = _DB()
    monkeypatch.setattr(routes_leads, "db", fake)
    app = FastAPI()
    app.state.limiter = routes_leads._web_limiter
    app.include_router(routes_leads.router)
    return TestClient(app), fake


def test_saves_a_good_request(monkeypatch):
    c, fake = _client(monkeypatch)
    r = c.post("/api/leads/setup-request", json={"name": "Dana", "email": "Dana@Acme.co",
                                                  "webinar": "https://zoom.us/webinar/register/1", "when": "12 Jan"})
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert fake.setup_requests.docs[0]["email"] == "dana@acme.co"
    assert fake.blog_subscribers.docs == [{"email": "dana@acme.co"}]


def test_rejects_missing_fields(monkeypatch):
    c, fake = _client(monkeypatch)
    assert c.post("/api/leads/setup-request", json={"name": "D", "email": "bad", "webinar": "x y z"}).status_code == 400
    assert c.post("/api/leads/setup-request", json={"name": "D", "email": "d@a.co", "webinar": ""}).status_code == 400
    assert fake.setup_requests.docs == []


def test_honeypot_saves_nothing(monkeypatch):
    c, fake = _client(monkeypatch)
    r = c.post("/api/leads/setup-request", json={"name": "D", "email": "d@a.co", "webinar": "abc", "website": "x"})
    assert r.status_code == 200 and fake.setup_requests.docs == []
