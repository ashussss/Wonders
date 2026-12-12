import _growth_helpers  # noqa: F401
import attendance


def test_consent_ok_rules():
    ok = attendance.consent_ok
    assert ok({}, "email") and ok({}, "whatsapp")                       # imported / older: unchanged
    c = {"consent": {"email": True, "whatsapp": False, "sms": False, "whatsapp_sms": False}}
    assert ok(c, "email") and not ok(c, "whatsapp") and not ok(c, "sms")
    assert ok({"consent": {"email": True, "whatsapp": True}}, "whatsapp")
    assert ok({"consent": {"email": True, "sms": True}}, "whatsapp")     # Twilio channel covers SMS
    assert not ok({"consent": {"email": False}}, "email")
    assert ok({"consent": {"whatsapp_sms": True}}, "whatsapp")           # first version of the form
    assert ok({"consent": {"email": False}}, "linkedin")
