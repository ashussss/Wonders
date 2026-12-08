"""Lead magnet goes out with the right touches, once, and can be turned off."""
import _growth_helpers  # noqa: F401
import lead_magnet_touch as lmt

W = {"id": "w1", "title": "T"}
LM = {"ai_content": {"one_pager": {"title": "Budget checklist", "outline": ["a", "b"]}}}
BODY = "Hi Sam,\n\nSome value here.\n\nMore value.\n\nAsh"


def test_default_is_generated_one_pager():
    m = lmt.lead_magnet(W, LM, "https://api.x")
    assert m == {"url": "https://api.x/api/webinars/w1/one-pager.pdf", "title": "Budget checklist"}
    assert lmt.lead_magnet(W, {}, "https://api.x") is None
    assert lmt.lead_magnet({**W, "lead_magnet_in_emails": False}, LM, "https://api.x") is None


def test_host_url_wins_and_bad_url_ignored():
    m = lmt.lead_magnet({**W, "lead_magnet_url": "https://sbm.uk/guide.pdf", "lead_magnet_title": "Supply guide"}, LM, "")
    assert m == {"url": "https://sbm.uk/guide.pdf", "title": "Supply guide"}
    assert lmt.lead_magnet({**W, "lead_magnet_url": "javascript:x"}, LM, "https://api.x")["url"].endswith("one-pager.pdf")


def test_registrant_touches_get_link_before_signoff():
    m = {"url": "https://g/x.pdf", "title": "Guide"}
    out = lmt.add_to_email(BODY, 8, m)
    assert "https://g/x.pdf" in out and out.endswith("Ash") and out.index("Guide") < out.index("Ash")
    assert lmt.add_to_email(BODY, 2, m) == BODY               # not a lead-magnet touch
    assert lmt.add_to_email(out, 8, m) == out                 # never doubled
    assert lmt.add_to_email(BODY + "\n\nhttps://g/x.pdf", 5, m).count("https://g/x.pdf") == 1


def test_invitees_get_teaser_without_link():
    m = {"url": "https://g/x.pdf", "title": "Guide"}
    out = lmt.add_to_email(BODY, 3, m, invite=True)
    assert "registers gets our free guide, Guide" in out and "https://g/x.pdf" not in out
    assert lmt.add_to_email(BODY, 8, m, invite=True) == BODY
