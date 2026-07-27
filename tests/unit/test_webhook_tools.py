"""The bring-your-own-webhook TRANSPORT.

Provider choice and the owner's per-tool toggles live in booking.py (and are
tested in test_calcom_tools.py); this file covers the wire itself.

The customer's workflow is an untrusted, unreliable dependency on someone
else's infrastructure. Every failure mode has to become a sentence the
assistant can say out loud, because a person is waiting in real time.
"""
import json

import pytest

import app.services.voice_tools.providers.webhook as wh
from app.services.voice_tools.base import ToolContext

CTX = ToolContext(user_id="owner-1", timezone="Asia/Manila", channel="chat", surface="widget")
CONN = {
    "config": {"tools": ["check_availability", "book_appointment"]},
    "secrets": {"url": "https://n8n.example.com/webhook/x", "signing_secret": "s3cr3t"},
}


class _Resp:
    def __init__(self, status=200, body="", payload=None):
        self.status_code = status
        self._payload = payload
        self.text = body if payload is None else json.dumps(payload)

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


@pytest.fixture
def wired(monkeypatch):
    state = {
        "sent": {},
        "response": _Resp(payload={"result": "FREE — Wed 2 PM is open."}),
        "raise": None,
        "used": [],
    }

    import app.services.connection_service as cs
    monkeypatch.setattr(
        cs, "mark_used",
        lambda u, p, error=None: state["used"].append(error), raising=False,
    )

    class _Client:
        def __init__(self, timeout=None):
            state["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, content=None, headers=None):
            state["sent"] = {"url": url, "content": content, "headers": headers or {}}
            if state["raise"]:
                raise state["raise"]
            return state["response"]

    import httpx
    monkeypatch.setattr(httpx, "Client", _Client, raising=False)
    return state


# ── Request shape ─────────────────────────────────────────────────────────

def test_posts_the_documented_envelope(wired):
    wh.post_to_webhook(
        "check_availability", {"startDateTime": "2026-07-29T14:00:00+08:00"}, CTX, CONN
    )
    body = json.loads(wired["sent"]["content"].decode())

    assert body["event"] == "tool.call"
    assert body["tool"] == "check_availability"
    assert body["arguments"]["startDateTime"] == "2026-07-29T14:00:00+08:00"
    assert body["conversation"] == {
        "channel": "chat", "surface": "widget", "timezone": "Asia/Manila",
    }


def test_signs_the_exact_bytes_sent(wired):
    """HMAC over the serialised body, so the workflow can verify without
    guessing at how we re-encode it."""
    import hashlib
    import hmac as _hmac

    wh.post_to_webhook("check_availability", {"startDateTime": "x"}, CTX, CONN)
    sent = wired["sent"]
    expected = "sha256=" + _hmac.new(b"s3cr3t", sent["content"], hashlib.sha256).hexdigest()
    assert sent["headers"]["X-SoundInked-Signature"] == expected


def test_no_signature_header_without_a_secret(wired):
    conn = {**CONN, "secrets": {**CONN["secrets"], "signing_secret": ""}}
    wh.post_to_webhook("check_availability", {"startDateTime": "x"}, CTX, conn)
    assert "X-SoundInked-Signature" not in wired["sent"]["headers"]


def test_uses_the_short_tool_timeout(wired):
    from app.config import settings
    wh.post_to_webhook("check_availability", {"startDateTime": "x"}, CTX, CONN)
    assert wired["timeout"] == settings.VOICE_TOOL_TIMEOUT_SEC


def test_missing_url_is_handled(wired):
    conn = {**CONN, "secrets": {}}
    assert "NOT CONNECTED" in wh.post_to_webhook("check_availability", {}, CTX, conn)


# ── Response parsing is forgiving on purpose ──────────────────────────────

@pytest.mark.parametrize("payload,expected", [
    ({"result": "FREE — 2 PM is open."}, "FREE — 2 PM is open."),
    ({"message": "BUSY — try 3 PM."}, "BUSY — try 3 PM."),
    ({"text": "from text"}, "from text"),
    ({"output": "from output"}, "from output"),
    ([{"result": "from an n8n array"}], "from an n8n array"),
    (["a bare string in an array"], "a bare string in an array"),
])
def test_accepts_the_shapes_workflows_actually_return(wired, payload, expected):
    """n8n users return whatever their last node produced. A workflow that
    'worked' but used the wrong envelope would be miserable to debug from
    inside a live conversation."""
    wired["response"] = _Resp(payload=payload)
    assert wh.post_to_webhook("check_availability", {}, CTX, CONN) == expected


def test_accepts_a_plain_text_body(wired):
    wired["response"] = _Resp(body="Wednesday at 2 is free.")
    assert wh.post_to_webhook("check_availability", {}, CTX, CONN) == "Wednesday at 2 is free."


def test_unrecognised_json_is_handed_over_rather_than_erroring(wired):
    """The model can usually still answer from raw JSON; a dead end helps nobody."""
    wired["response"] = _Resp(payload={"slots": ["14:00", "15:00"]})
    assert "14:00" in wh.post_to_webhook("check_availability", {}, CTX, CONN)


def test_empty_body_becomes_speakable(wired):
    wired["response"] = _Resp(body="")
    assert "couldn't check" in wh.post_to_webhook("check_availability", {}, CTX, CONN).lower()


# ── Failure modes all stay speakable ──────────────────────────────────────

def test_unreachable_endpoint(wired):
    wired["raise"] = RuntimeError("connection refused")
    out = wh.post_to_webhook("check_availability", {}, CTX, CONN)
    assert "UNAVAILABLE" in out and "didn't respond" in out
    assert wired["used"] and "unreachable" in wired["used"][0]


def test_http_error_is_recorded_and_spoken(wired):
    wired["response"] = _Resp(status=500, body="boom")
    out = wh.post_to_webhook("check_availability", {}, CTX, CONN)
    assert "UNAVAILABLE" in out
    assert wired["used"] == ["HTTP 500"]


def test_success_clears_the_error_marker(wired):
    wh.post_to_webhook("check_availability", {}, CTX, CONN)
    assert wired["used"] == [None]


# ── Secret storage ────────────────────────────────────────────────────────

def test_secret_box_round_trip(monkeypatch):
    from app.services import secret_box
    monkeypatch.setattr(secret_box, "_fernet", None, raising=False)
    key = secret_box.generate_key()
    monkeypatch.setattr(secret_box.settings, "CONNECTION_SECRET_KEY", key, raising=False)

    blob = secret_box.encrypt_dict({"url": "https://x.example", "signing_secret": "abc"})
    assert "https://x.example" not in blob          # actually encrypted
    assert secret_box.decrypt_dict(blob)["signing_secret"] == "abc"


def test_secret_box_fails_closed_without_a_key(monkeypatch):
    """A missing key must never mean 'store it in plaintext instead'."""
    from app.services import secret_box
    monkeypatch.setattr(secret_box, "_fernet", None, raising=False)
    monkeypatch.setattr(secret_box.settings, "CONNECTION_SECRET_KEY", "", raising=False)
    with pytest.raises(secret_box.SecretBoxError):
        secret_box.encrypt_dict({"a": 1})
    assert secret_box.is_configured() is False


def test_tampered_ciphertext_returns_none_not_garbage(monkeypatch):
    from app.services import secret_box
    monkeypatch.setattr(secret_box, "_fernet", None, raising=False)
    monkeypatch.setattr(
        secret_box.settings, "CONNECTION_SECRET_KEY",
        secret_box.generate_key(), raising=False,
    )
    blob = secret_box.encrypt_dict({"url": "https://x.example"})
    assert secret_box.decrypt_dict(blob[:-4] + "AAAA") is None


def test_webhook_url_must_be_public_https(monkeypatch):
    """We POST from inside the deployment, so an unchecked URL is a straight
    SSRF at the private network or the metadata endpoint."""
    import app.services.connection_service as cs

    with pytest.raises(cs.ConnectionError_) as e:
        cs.save_webhook_connection("u1", "http://example.com/hook")
    assert e.value.code == "bad_url"

    from app.services.url_security import UnsafeURLError
    monkeypatch.setattr(
        "app.services.url_security.validate_public_url",
        lambda u: (_ for _ in ()).throw(UnsafeURLError("private range")),
    )
    with pytest.raises(cs.ConnectionError_) as e:
        cs.save_webhook_connection("u1", "https://169.254.169.254/latest/meta-data")
    assert e.value.code == "unsafe_url"


def test_booking_tool_descriptions_carry_the_rules():
    """The description IS the routing logic — these rules are the only thing
    stopping it booking a slot it never verified."""
    from app.services.voice_tools.providers.booking import (
        _BOOK_APPOINTMENT, _CHECK_AVAILABILITY,
    )
    assert "check_availability" in _BOOK_APPOINTMENT.description
    assert "confirmed" in _BOOK_APPOINTMENT.description.lower()
    assert "ALWAYS call this" in _CHECK_AVAILABILITY.description
    assert "never guess" in _CHECK_AVAILABILITY.description.lower()
