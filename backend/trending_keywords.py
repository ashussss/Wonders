"""Trending keywords for the blog queue.

Why: the queue was fed by seed lists, related topics and model brainstorms, so posts followed guesses. Before each
publish day's drafting run (pseo.daily_run) this adds the searches that are picking up right now, ahead of the rest
of the queue, so the next posts chase live demand. Two free sources:

1. Search Console "rising" queries: queries whose impressions for showupai.live in the last 7 days beat the
   7 days before (needs the GSC service account already used by seo_autopilot). This is real demand Google is
   already testing us for.
2. Google Autocomplete for the niche's seed phrases (webinar attendance, no-shows, reminders, virtual events ...).
   Autocomplete reflects what people are searching most right now. A suggestion that shows up under several seed
   phrases scores higher.

Every keyword still goes through pseo.add_keyword (topic guard) and is skipped when it overlaps a post or queued
keyword, so trends can't pull the blog off topic or repeat a post. At most TREND_MAX_PER_RUN are added per run.
"""

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from database import db
import pseo

logger = logging.getLogger("showup.trending_keywords")

TREND_ENABLED = os.environ.get("TREND_KEYWORDS", "true").lower() == "true"
TREND_MAX_PER_RUN = int(os.environ.get("TREND_MAX_PER_RUN", "3"))
TREND_GL = os.environ.get("TREND_COUNTRY", "us")
TREND_SIMILARITY = float(os.environ.get("TREND_SIMILARITY", "0.5"))
# queue order is by created_at, so trending keywords go ahead of the seed/competitor priority (2026-01-01)
TREND_PRIORITY_AT = "2025-12-31T00:00:00+00:00"
STATE_ID = "trending_keywords"

SEED_PHRASES = [
    "webinar attendance", "increase webinar attendance", "webinar no show", "webinar reminder",
    "webinar reminder email", "webinar promotion", "webinar registration", "webinar follow up",
    "virtual event attendance", "virtual event promotion", "webinar invitation", "webinar engagement",
    "webinar roi", "webinar platform", "webinar lead generation", "linkedin live event",
]


def _clean(q: str) -> str:
    return pseo.normalize_text(q or "").strip().lower()


def _is_candidate(q: str) -> bool:
    words = q.split()
    if not (3 <= len(words) <= 9) or len(q) > 90:
        return False
    if "showup" in q.replace(" ", ""):
        return False
    if any(w.isdigit() and len(w) == 4 for w in words):  # drop years: posts must not date themselves
        return False
    return pseo.is_on_topic(q)


def score_autocomplete(results: dict) -> list:
    """results: seed phrase -> list of suggestions. Returns [(keyword, score)] best first; a suggestion seen under
    more seeds and nearer the top of the list scores higher. The bare seed itself is not a topic."""
    scores = {}
    seeds = {_clean(s) for s in results}
    for seed, sugg in results.items():
        for rank, q in enumerate(sugg or []):
            q = _clean(q)
            if q in seeds or not _is_candidate(q):
                continue
            scores[q] = scores.get(q, 0) + (10 - min(rank, 9))
    return sorted(scores.items(), key=lambda kv: -kv[1])


def score_rising(recent: dict, previous: dict) -> list:
    """recent/previous: query -> impressions for two equal windows. Returns [(keyword, gain)] for queries that grew,
    biggest gain first."""
    out = []
    for q, imp in recent.items():
        q2 = _clean(q)
        gain = imp - previous.get(q, 0)
        if gain > 0 and _is_candidate(q2):
            out.append((q2, gain))
    return sorted(out, key=lambda kv: -kv[1])


def pick(rising: list, autocomplete: list, existing: list, limit: int) -> list:
    """Rising Search Console queries first, then autocomplete, skipping anything that overlaps existing topics
    or an earlier pick. Returns [(keyword, source)]."""
    picked, taken = [], []
    for source, rows in (("gsc_rising", rising), ("autocomplete", autocomplete)):
        for q, _ in rows:
            if len(picked) >= limit:
                return picked
            if any(pseo.topic_similarity(q, e) >= TREND_SIMILARITY for e in existing + taken):
                continue
            picked.append((q, source))
            taken.append(q)
    return picked


async def _autocomplete(client, phrase: str) -> list:
    url = (f"https://suggestqueries.google.com/complete/search?client=firefox&hl=en&gl={TREND_GL}"
           f"&q={quote(phrase)}")
    r = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code >= 400:
        return []
    data = r.json()
    return [s for s in (data[1] if isinstance(data, list) and len(data) > 1 else []) if isinstance(s, str)]


async def fetch_autocomplete() -> dict:
    import httpx
    out = {}
    async with httpx.AsyncClient(timeout=15) as client:
        for phrase in SEED_PHRASES:
            try:
                out[phrase] = await _autocomplete(client, phrase)
            except Exception as e:
                logger.info(f"autocomplete failed for '{phrase}': {e}")
            await asyncio.sleep(0.5)  # be polite: one request at a time
    return out


async def fetch_gsc_windows() -> tuple:
    """query -> impressions for the last 7 days and the 7 days before (GSC data lags ~2 days)."""
    import seo_autopilot as sa
    if not sa.configured():
        return {}, {}
    import httpx
    token = await asyncio.get_running_loop().run_in_executor(None, sa._token, sa._credentials())
    url = (f"https://searchconsole.googleapis.com/webmasters/v3/sites/{quote(sa.GSC_SITE_URL, safe='')}"
           "/searchAnalytics/query")
    end = datetime.now(timezone.utc).date() - timedelta(days=2)

    async def window(stop):
        start = stop - timedelta(days=6)
        r = await client.post(url, headers={"Authorization": f"Bearer {token}"}, json={
            "startDate": start.isoformat(), "endDate": stop.isoformat(), "dimensions": ["query"],
            "rowLimit": 5000, "dataState": "all"})
        if r.status_code >= 400:
            raise RuntimeError(f"Search Console API {r.status_code}: {r.text[:200]}")
        return {x["keys"][0]: x.get("impressions", 0) for x in r.json().get("rows") or []}

    async with httpx.AsyncClient(timeout=60) as client:
        return await window(end), await window(end - timedelta(days=7))


async def refresh(limit: int | None = None) -> dict:
    """Queue up to `limit` trending keywords at the front of the blog queue. Never raises."""
    limit = TREND_MAX_PER_RUN if limit is None else limit
    if not TREND_ENABLED or limit <= 0:
        return {"ok": True, "skipped": "disabled"}
    errors = []
    rising, auto = [], []
    try:
        recent, previous = await fetch_gsc_windows()
        rising = score_rising(recent, previous)
    except Exception as e:
        errors.append(f"gsc: {str(e)[:150]}")
    try:
        auto = score_autocomplete(await fetch_autocomplete())
    except Exception as e:
        errors.append(f"autocomplete: {str(e)[:150]}")
    posts = await db.blog_posts.find({}, {"_id": 0, "keyword": 1, "title": 1}).to_list(5000)
    queued = await db.seo_candidates.find({}, {"_id": 0, "keyword": 1}).to_list(5000)
    existing = [_clean(x) for p in posts for x in (p.get("keyword"), p.get("title")) if x] + \
               [_clean(c["keyword"]) for c in queued]
    added = []
    for q, source in pick(rising, auto, existing, limit):
        if await pseo.add_keyword(q, notes=f"trending ({source})", created_at=TREND_PRIORITY_AT):
            added.append({"keyword": q, "source": source})
    summary = {"at": pseo.now_iso(), "rising_candidates": len(rising), "autocomplete_candidates": len(auto),
               "added": added, "errors": errors}
    await db.site_state.update_one({"_id": STATE_ID}, {"$set": {"last": summary}}, upsert=True)
    logger.info(f"Trending keywords: {summary}")
    return {"ok": True, **summary}
