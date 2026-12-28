"""Pure-logic checks for alternate-day publishing and trending keyword picking (no server, Mongo or network)."""
import os
import sys
import types
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.modules.setdefault("database", types.SimpleNamespace(db=None))
import pseo  # noqa: E402
import trending_keywords as tk  # noqa: E402


def test_every_second_day_from_anchor(monkeypatch):
    monkeypatch.setattr(pseo, "PSEO_PUBLISH_EVERY_N_DAYS", 2)
    monkeypatch.setattr(pseo, "PSEO_PUBLISH_ANCHOR_DATE", "2026-12-28")
    assert pseo.is_publish_day(date(2026, 12, 28))
    assert not pseo.is_publish_day(date(2026, 12, 29))
    assert pseo.is_publish_day(date(2026, 12, 30))
    assert pseo.is_publish_day(date(2026, 12, 26))  # works before the anchor too
    assert pseo.next_publish_day(date(2026, 12, 29)) == date(2026, 12, 30)


def test_every_day_by_default(monkeypatch):
    monkeypatch.setattr(pseo, "PSEO_PUBLISH_EVERY_N_DAYS", 1)
    assert all(pseo.is_publish_day(date(2026, 12, d)) for d in range(1, 31))


def test_autocomplete_scoring_drops_seeds_off_topic_and_years():
    res = {
        "webinar no show": ["webinar no show", "webinar no show email template", "webinar no show rate 2026",
                            "nfc badge webinar no show"],
        "webinar reminder": ["webinar reminder email template", "webinar no show email template"],
    }
    got = [q for q, _ in tk.score_autocomplete(res)]
    assert got[0] == "webinar no show email template"  # seen under two seeds
    assert "webinar no show" not in got
    assert not any("2026" in q or "nfc" in q for q in got)


def test_rising_only_keeps_growing_on_topic_queries():
    recent = {"webinar reminder sequence for b2b": 9, "webinar attendance tips": 3, "pizza near me now": 50}
    previous = {"webinar reminder sequence for b2b": 2, "webinar attendance tips": 5}
    assert tk.score_rising(recent, previous) == [("webinar reminder sequence for b2b", 7)]


def test_pick_prefers_rising_and_skips_overlaps():
    rising = [("webinar reminder sequence for b2b", 7)]
    auto = [("webinar reminder sequence for b2b teams", 20), ("virtual event promotion checklist", 15)]
    existing = ["how to increase webinar attendance"]
    got = tk.pick(rising, auto, existing, 3)
    assert got[0] == ("webinar reminder sequence for b2b", "gsc_rising")
    assert ("virtual event promotion checklist", "autocomplete") in got
    assert all(q != "webinar reminder sequence for b2b teams" for q, _ in got)
