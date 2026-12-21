"""Trial lifecycle emails: which email is due when, and the opt-out token. Pure logic, no Mongo."""
import os
from datetime import datetime, timedelta, timezone

import _growth_helpers  # noqa: F401  (puts backend/ on sys.path)

os.environ.setdefault("JWT_SECRET", "test")
import trial_emails as te  # noqa: E402

NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)


def _user(days_ago, **kw):
    return {"id": "u1", "email": "a@b.co", "name": "Dana Lee",
            "created_at": (NOW - timedelta(days=days_ago)).isoformat(), **kw}


def test_welcome_right_after_signup():
    assert te.due_stage(_user(0.01), 0, NOW) == "welcome"


def test_nothing_twice():
    assert te.due_stage(_user(0.01, trial_emails=["welcome"]), 0, NOW) is None


def test_first_webinar_nudge_only_without_webinars():
    u = _user(2.5, trial_emails=["welcome"])
    assert te.due_stage(u, 0, NOW) == "first_webinar"
    assert te.due_stage(u, 1, NOW) is None


def test_trial_ending_and_ended():
    assert te.due_stage(_user(11.2), 3, NOW) == "trial_ending"
    assert te.due_stage(_user(14.1), 3, NOW) == "trial_ended"


def test_subscribers_skip_trial_end_mails():
    paid = {"billing": {"plan": "growth", "status": "ACTIVE"}}
    assert te.due_stage(_user(11.2, **paid), 3, NOW) is None
    assert te.due_stage(_user(14.1, **paid), 3, NOW) is None


def test_old_accounts_get_nothing():
    assert te.due_stage(_user(40), 0, NOW) is None
    assert te.due_stage(_user(18), 0, NOW) is None


def test_admins_clients_and_opted_out_skipped():
    assert te.due_stage(_user(0.01, role="superadmin"), 0, NOW) is None
    assert te.due_stage(_user(0.01, agency_id="ag1"), 0, NOW) is None
    assert te.due_stage(_user(0.01, trial_emails_off=True), 0, NOW) is None


def test_every_stage_renders_with_plain_copy():
    for stage in te.STAGES:
        subject, body = te.render(stage, {"name": "Dana&co Lee"})
        assert subject and "Dana&amp;co" in body and "Ashu" in body


def test_unsubscribe_token_is_per_user():
    assert te.unsubscribe_token("u1") != te.unsubscribe_token("u2")
    assert "u=u1&t=" + te.unsubscribe_token("u1") in te.unsubscribe_url("u1")
