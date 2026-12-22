import pytest

import routes_webinars


class _Req:
    base_url = "https://api.example.com/"


@pytest.mark.asyncio
async def test_share_preview_has_og_tags_and_escapes(monkeypatch):
    class Col:
        def __init__(self, doc): self.doc = doc
        async def find_one(self, *a, **k): return self.doc

    class DB:
        webinars = Col({"title": 'Reminders <script>"x"', "description": "Learn & grow"})
        banners = Col({"_id": 1})

    monkeypatch.setattr(routes_webinars, "db", DB())
    r = await routes_webinars.share_preview("abc", _Req())
    body = r.body.decode()
    assert 'property="og:title"' in body and "<script>\"x\"" not in body
    assert "https://api.example.com/api/webinars/abc/banner.img" in body
    assert 'content="noindex, follow"' in body and "https://showupai.live/r/abc" in body


@pytest.mark.asyncio
async def test_share_preview_unknown_webinar_404(monkeypatch):
    class Col:
        async def find_one(self, *a, **k): return None

    class DB:
        webinars = Col()
        banners = Col()

    monkeypatch.setattr(routes_webinars, "db", DB())
    with pytest.raises(Exception) as e:
        await routes_webinars.share_preview("nope", _Req())
    assert getattr(e.value, "status_code", 404) == 404
