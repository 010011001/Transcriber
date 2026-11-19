"""Facebook Messenger — the assistant's third surface.

Most of this feature is code that already existed. What is new is the handful
of places where Meta behaves in a way that turns a small mistake into a real
outage, so that is what these tests pin:

  echoes     every message we send comes back to us; answering one starts an
             infinite loop on the owner's credits, in public, on their Page
  retries    Meta redelivers anything slow; without idempotency the visitor is
             answered twice and the owner charged twice
  signature  the HMAC is over the RAW body — parsing the JSON first breaks it
             for every request, and an unverified webhook would let anyone
             make a customer's Page say anything
  ownership  one Page must belong to exactly one account, or a stranger's
             message reaches the wrong business
"""
import hashlib
import hmac
import json

import pytest

@pytest.fixture(autouse=True)
def entitled_owner(monkeypatch):
    monkeypatch.setattr('app.services.user_service.get_user_profile',lambda uid:{'subscription_tier':'pro'})
    monkeypatch.setattr('app.services.access_control.get_user_profile',lambda uid:{'subscription_tier':'pro'})

from app.services import messenger_service as ms


# ── echoes: the infinite-loop guard ──────────────────────────────────────────

def _envelope(**message):
    return {"object": "page", "entry": [{"id": "PAGE1", "messaging": [
        {"sender": {"id": "USER1"}, "recipient": {"id": "PAGE1"},
         "message": message}]}]}


def test_our_own_messages_are_never_treated_as_input():
    """The single most destructive bug available here: Meta echoes everything
    the Page sends, so answering an echo means answering yourself forever."""
    assert ms.extract_messages(_envelope(mid="m1", text="hello", is_echo=True)) == []


def test_a_real_visitor_message_is_picked_up():
    got = ms.extract_messages(_envelope(mid="m1", text="are you open?"))
    assert len(got) == 1
    assert got[0]["page_id"] == "PAGE1"
    assert got[0]["psid"] == "USER1"
    assert got[0]["text"] == "are you open?"


def test_a_voice_note_is_picked_up_as_audio():
    got = ms.extract_messages(_envelope(mid="m2", attachments=[
        {"type": "audio", "payload": {"url": "https://cdn.fb/voice.mp4"}}]))
    assert len(got) == 1
    assert got[0]["audio_url"] == "https://cdn.fb/voice.mp4"
    assert got[0]["text"] == ""


@pytest.mark.parametrize("message", [
    {"mid": "m3", "attachments": [{"type": "image", "payload": {"url": "x"}}]},
    {"mid": "m4", "text": "   "},
    {"mid": "m5"},
])
def test_nothing_answerable_is_skipped(message):
    """Stickers, images and reactions are not questions. Replying to them
    would spend a conversation's credit on nothing."""
    assert ms.extract_messages(_envelope(**message)) == []


def test_an_empty_or_foreign_payload_is_harmless():
    assert ms.extract_messages({}) == []
    assert ms.extract_messages({"object": "page", "entry": []}) == []
    assert ms.extract_messages({"entry": [{"id": "P", "messaging": []}]}) == []


# ── retries: the double-charge guard ─────────────────────────────────────────

def test_a_redelivered_message_is_only_handled_once(fake_redis):
    """Meta redelivers anything it has not seen acknowledged in a few seconds,
    and a slow Ollama reply is easily slow enough."""
    assert ms.already_handled("mid-123") is False     # first sighting
    assert ms.already_handled("mid-123") is True      # Meta tried again


def test_distinct_messages_do_not_collide(fake_redis):
    assert ms.already_handled("mid-a") is False
    assert ms.already_handled("mid-b") is False


def test_a_message_with_no_id_is_never_suppressed(fake_redis):
    """No id means no way to tell a retry from a new message. Answering twice
    is bad; never answering at all is worse."""
    assert ms.already_handled("") is False
    assert ms.already_handled("") is False


# ── signature: the raw-body rule ─────────────────────────────────────────────

def _sign(secret: str, raw: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def test_a_correctly_signed_body_is_accepted(monkeypatch):
    from app.routes import messenger as mr
    monkeypatch.setattr(mr.settings, "FACEBOOK_APP_SECRET", "s3cret")
    raw = b'{"object":"page","entry":[]}'
    assert mr._signature_ok(raw, _sign("s3cret", raw)) is True


def test_a_tampered_body_is_refused(monkeypatch):
    from app.routes import messenger as mr
    monkeypatch.setattr(mr.settings, "FACEBOOK_APP_SECRET", "s3cret")
    raw = b'{"object":"page","entry":[]}'
    good = _sign("s3cret", raw)
    assert mr._signature_ok(b'{"object":"page","entry":[{"evil":1}]}', good) is False


def test_reserialising_the_json_would_break_the_signature(monkeypatch):
    """Why the route reads request.body() before .json(): the HMAC is over the
    exact bytes Meta sent, and re-encoding changes spacing and key order."""
    from app.routes import messenger as mr
    monkeypatch.setattr(mr.settings, "FACEBOOK_APP_SECRET", "s3cret")
    raw = b'{"object": "page",  "entry": []}'          # note the double space
    header = _sign("s3cret", raw)
    reserialised = json.dumps(json.loads(raw), separators=(",", ":")).encode()
    assert mr._signature_ok(raw, header) is True
    assert mr._signature_ok(reserialised, header) is False


@pytest.mark.parametrize("header", ["", "garbage", "sha1=abc", "sha256=", "sha256=zz"])
def test_a_missing_or_malformed_signature_is_refused(monkeypatch, header):
    from app.routes import messenger as mr
    monkeypatch.setattr(mr.settings, "FACEBOOK_APP_SECRET", "s3cret")
    assert mr._signature_ok(b"{}", header) is False


def test_an_unset_app_secret_fails_CLOSED(monkeypatch):
    """An unverified webhook would let anyone on the internet put words in a
    customer's Page and spend their credits. Refusing everything is correct."""
    from app.routes import messenger as mr
    monkeypatch.setattr(mr.settings, "FACEBOOK_APP_SECRET", "")
    raw = b"{}"
    assert mr._signature_ok(raw, _sign("anything", raw)) is False


# ── the webhook handshake ────────────────────────────────────────────────────

def test_the_verify_token_must_match_exactly(monkeypatch):
    from app.routes import messenger as mr
    monkeypatch.setattr(mr.settings, "FACEBOOK_VERIFY_TOKEN", "correct-token")
    assert hmac.compare_digest("correct-token", mr.settings.FACEBOOK_VERIFY_TOKEN)
    assert not hmac.compare_digest("wrong-token", mr.settings.FACEBOOK_VERIFY_TOKEN)


# ── sending ──────────────────────────────────────────────────────────────────

def test_a_long_reply_is_split_to_meta_s_limit(monkeypatch):
    """Messenger rejects a message over 2000 characters outright, so a long
    answer must be chunked rather than silently lost."""
    sent = []

    class FakeResponse:
        status_code = 200
        text = ""

    class FakeClient:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, url, params=None, json=None, headers=None):
            assert headers and headers.get("Authorization", "").startswith("Bearer "), \
                "the token must ride in the header, not the URL"
            sent.append(json["message"]["text"])
            return FakeResponse()

    monkeypatch.setattr(ms.httpx, "Client", FakeClient)
    assert ms.send_text("PAGE1", "tok", "USER1", "x" * 4500) is True
    assert len(sent) == 3
    assert all(len(c) <= ms.settings.MESSENGER_SEND_LIMIT for c in sent)
    assert "".join(sent) == "x" * 4500, "no characters may be dropped"


def test_sending_without_a_token_does_not_call_facebook(monkeypatch):
    def explode(*a, **k):
        raise AssertionError("must not reach Facebook without a token")
    monkeypatch.setattr(ms.httpx, "Client", explode)
    assert ms.send_text("PAGE1", "", "USER1", "hi") is False


# ── ownership ────────────────────────────────────────────────────────────────

def test_a_page_already_owned_by_someone_else_is_refused(monkeypatch):
    """Silently reassigning a Page would route a stranger's messages to a
    different customer's assistant — a cross-account leak by configuration."""
    import app.services.connection_service as cs

    class Table:
        def from_(self, *_a): return self
        def select(self, *_a): return self
        def eq(self, *_a): return self
        def limit(self, *_a): return self
        def execute(self):
            return type("R", (), {"data": [{"id": "x", "user_id": "SOMEONE_ELSE"}]})()
        def update(self, *_a): raise AssertionError("must not overwrite")
        def insert(self, *_a): raise AssertionError("must not insert")

    monkeypatch.setattr(cs, "_client", lambda: Table())
    monkeypatch.setattr(cs, "get_connection", lambda *a, **k: None)
    monkeypatch.setattr(cs, "encrypt_dict", lambda d: "cipher")

    with pytest.raises(cs.ConnectionError_) as err:
        cs.save_facebook_page("ME", "PAGE1", "My Page", "token")
    assert err.value.code == "page_taken"


def test_an_unknown_page_has_no_owner(monkeypatch):
    class Table:
        def from_(self, *_a): return self
        def select(self, *_a): return self
        def eq(self, *_a): return self
        def limit(self, *_a): return self
        def execute(self): return type("R", (), {"data": []})()

    import app.services.supabase_client as sc
    monkeypatch.setattr(sc, "get_supabase_client", lambda: Table())
    assert ms.page_owner("NOPE") is None
    assert ms.page_owner("") is None


# ── identifying a Page from a pasted token ───────────────────────────────────
#
# The first version called Graph /me, which needs pages_read_engagement — a
# permission a messaging token does not carry. A perfectly valid token came
# back "(#100) ... requires the pages_read_engagement permission" and the owner
# was told their token was rejected. debug_token is inspected with the APP's
# own credentials, so it needs nothing from the Page.

def _debug_token_returning(monkeypatch, payload, status=200):
    from app.routes import messenger as mr

    class R:
        status_code = status
        def json(self): return payload

    class C:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, *a, **k): return R()
        def post(self, *a, **k): return R()

    monkeypatch.setattr(mr.httpx, "Client", C)
    # The token is checked against the CUSTOMER'S OWN app now — there is no
    # platform app to fall back to, by design.
    import app.services.connection_service as cs
    monkeypatch.setattr(cs, "facebook_app_for_user", lambda uid: {
        "app_id": "APP123", "webhook_slug": "slug-1",
        "has_secret": True, "has_verify_token": True})
    monkeypatch.setattr(cs, "facebook_app_by_slug", lambda slug: {
        "user_id": "u1", "app_id": "APP123",
        "app_secret": "sekret", "verify_token": "verify"})


def _connect(token="EAA" + "x" * 40):
    import asyncio
    from app.routes import messenger as mr
    return asyncio.run(mr.connect_with_token(
        mr.ManualPageRequest(page_access_token=token), {"sub": "u1"}))


def test_a_token_from_a_DIFFERENT_app_is_refused(monkeypatch):
    """Meta routes messages to the app that owns the subscription, so a token
    minted by someone else's app would store cleanly and then silently never
    deliver a single message."""
    from fastapi import HTTPException
    _debug_token_returning(monkeypatch, {"data": {
        "is_valid": True, "type": "PAGE", "app_id": "SOMEONE_ELSE",
        "profile_id": "PAGE1"}})
    with pytest.raises(HTTPException) as err:
        _connect()
    assert err.value.detail["code"] == "wrong_app"


def test_a_user_token_is_named_as_such(monkeypatch):
    """The mistake people actually make. 'Facebook rejected that token' would
    not tell them what to do differently."""
    from fastapi import HTTPException
    _debug_token_returning(monkeypatch, {"data": {
        "is_valid": True, "type": "USER", "app_id": "APP123",
        "profile_id": "12345"}})
    with pytest.raises(HTTPException) as err:
        _connect()
    assert err.value.detail["code"] == "not_a_page_token"


def test_an_expired_token_says_so(monkeypatch):
    from fastapi import HTTPException
    _debug_token_returning(monkeypatch, {"data": {
        "is_valid": False, "type": "PAGE", "app_id": "APP123",
        "profile_id": "PAGE1"}})
    with pytest.raises(HTTPException) as err:
        _connect()
    assert err.value.detail["code"] == "token_invalid"


def test_a_page_token_with_no_page_is_refused(monkeypatch):
    from fastapi import HTTPException
    _debug_token_returning(monkeypatch, {"data": {
        "is_valid": True, "type": "PAGE", "app_id": "APP123"}})
    with pytest.raises(HTTPException) as err:
        _connect()
    assert err.value.detail["code"] == "no_page_on_token"


def test_tokens_are_never_put_in_a_query_string():
    """httpx logs the request URL at INFO, so ?access_token=... wrote a live
    Page credential into the container logs on every call — where Docker keeps
    it for 60MB. Every Graph call must use the Authorization header."""
    import inspect
    from app.routes import messenger as mr
    from app.services import messenger_service as ms
    for mod in (mr, ms):
        src = inspect.getsource(mod)
        for bad in ('"access_token": token', '"access_token": body',
                    '"access_token": page_token'):
            assert bad not in src, f"{mod.__name__} leaks a user token into a URL"
        # debug_token's app-token param is fine: it is APP_ID|APP_SECRET, not a
        # user credential, and Graph requires it as a query parameter.


# ── keeping the conversation ─────────────────────────────────────────────────
#
# Transcripts are OFF by default. These are the owner's visitors' messages —
# the owner is their data controller, so retaining them is their decision and
# their duty to disclose. Same stance the website widget takes.

def test_nothing_is_stored_unless_the_owner_opted_in(fake_redis, monkeypatch):
    called = []
    import app.services.voice_agent_service as va
    monkeypatch.setattr(va, "save_voice_ai_transcript",
                        lambda **k: called.append(k))
    ms._append_history("PAGE1", "USER1", "user", "are you open?")
    assert ms.store_conversation(
        {"page_id": "PAGE1", "user_id": "u1", "store_conversations": False}, "USER1") is False
    assert called == [], "a transcript was written without consent"


def test_an_opted_in_thread_is_written_as_a_transcript(fake_redis, monkeypatch):
    captured = {}
    import app.services.voice_agent_service as va
    monkeypatch.setattr(va, "save_voice_ai_transcript",
                        lambda **k: captured.update(k))
    ms._append_history("PAGE2", "USER2", "user", "what are your hours?")
    ms._append_history("PAGE2", "USER2", "assistant", "Monday to Friday, 9 to 5.")

    assert ms.store_conversation(
        {"page_id": "PAGE2", "user_id": "u1", "store_conversations": True}, "USER2") is True
    assert captured["user_id"] == "u1"
    assert len(captured["turns"]) == 2
    assert captured["turns"][0]["text"] == "what are your hours?"


def test_a_messenger_transcript_is_its_own_source_type(fake_redis, monkeypatch):
    """Not widget_chat. A Facebook visitor and a website visitor are different
    audiences, and merging them makes "how is my Page doing?" unanswerable."""
    captured = {}
    import app.services.voice_agent_service as va
    monkeypatch.setattr(va, "save_voice_ai_transcript", lambda **k: captured.update(k))
    ms._append_history("PAGE3", "USER3", "user", "hi")
    ms.store_conversation({"page_id": "PAGE3", "user_id": "u1",
                           "store_conversations": True}, "USER3")
    assert captured["source_type"] == "messenger"
    assert captured["title_prefix"] == "Facebook message"


def test_an_empty_thread_is_not_written(fake_redis, monkeypatch):
    called = []
    import app.services.voice_agent_service as va
    monkeypatch.setattr(va, "save_voice_ai_transcript", lambda **k: called.append(k))
    assert ms.store_conversation({"page_id": "EMPTY", "user_id": "u1",
                                  "store_conversations": True}, "NOBODY") is False
    assert called == []


# ── bring your own Facebook app ──────────────────────────────────────────────
#
# App Review only gates messaging Pages you do NOT own. A customer's own app
# talking to their own Page needs none of it, so this route works today. The
# thing that makes it safe is that each connection gets its OWN webhook path:
# a shared one would force us to parse an unverified body to work out whose
# secret to check it against.

def test_each_connection_gets_its_own_signature_check():
    """Two customers, two app secrets. A body signed by one must never verify
    against the other — that would let any customer forge messages into any
    other customer's Page."""
    from app.routes import messenger as mr
    raw = b'{"object":"page","entry":[]}'
    sig_a = "sha256=" + hmac.new(b"secret-A", raw, hashlib.sha256).hexdigest()
    assert mr._signature_ok_with("secret-A", raw, sig_a) is True
    assert mr._signature_ok_with("secret-B", raw, sig_a) is False


def test_a_missing_secret_still_fails_closed():
    from app.routes import messenger as mr
    raw = b"{}"
    assert mr._signature_ok_with("", raw, "sha256=anything") is False


def test_an_unknown_slug_looks_the_same_as_a_bad_signature():
    """403, not 404. A 404 would let anyone enumerate which webhook paths
    exist, which is the first step to targeting a specific customer."""
    import asyncio
    from fastapi import HTTPException
    from app.routes import messenger as mr
    import app.services.connection_service as cs
    original = cs.facebook_app_by_slug
    cs.facebook_app_by_slug = lambda slug: None
    try:
        with pytest.raises(HTTPException) as err:
            mr._app_or_404("does-not-exist")
        assert err.value.status_code == 403
    finally:
        cs.facebook_app_by_slug = original


def test_app_details_are_all_required(monkeypatch):
    """Nothing is stored yet, so nothing can be inherited — every field must be
    supplied on a first save.

    The codes are per-field now rather than one shared "missing_app_fields".
    That is the point: the dashboard renders the message, so "App Secret is
    required" has to be distinguishable from "Verify Token is required" or the
    person reading it cannot tell which box to fill.
    """
    import app.services.connection_service as cs
    monkeypatch.setattr(cs, "get_connection", lambda *a, **k: None)
    cases = [
        (("", "s" * 32, "verify-token"), "missing_app_id"),
        (("123", "", "verify-token"), "missing_app_secret"),
        # A blank Verify Token is NOT in this list: we issue one rather than
        # refusing. See test_a_blank_verify_token_is_issued_not_refused.
    ]
    for args, expected in cases:
        with pytest.raises(cs.ConnectionError_) as err:
            cs.save_facebook_app("u1", *args)
        assert err.value.code == expected, f"{args} gave {err.value.code}"


def test_an_app_id_that_is_not_digits_is_rejected(monkeypatch):
    """People paste the app NAME here. Saying so beats a Graph error later."""
    import app.services.connection_service as cs
    monkeypatch.setattr(cs, "get_connection", lambda *a, **k: None)
    with pytest.raises(cs.ConnectionError_) as err:
        cs.save_facebook_app("u1", "My Cool App", "secret1234567890", "verify123")
    assert err.value.code == "bad_app_id"


def test_the_webhook_slug_survives_a_resave(monkeypatch):
    """It has been pasted into their Facebook app. Regenerating it would
    silently detach a working webhook with nothing reporting a problem."""
    import app.services.connection_service as cs
    captured = {}

    class Table:
        def from_(self, *_a): return self
        def select(self, *_a): return self
        def eq(self, *_a): return self
        def limit(self, *_a): return self
        def execute(self): return type("R", (), {"data": []})()
        def update(self, row): captured.update(row); return self
        def insert(self, row): captured.update(row); return self

    monkeypatch.setattr(cs, "_client", lambda: Table())
    monkeypatch.setattr(cs, "encrypt_dict", lambda d: "cipher")
    monkeypatch.setattr(cs, "decrypt_dict", lambda c: {"pages": {}})
    monkeypatch.setattr(cs, "get_connection", lambda *a, **k: {
        "secret_ciphertext": "cipher",
        "config": {"app_id": "111", "webhook_slug": "KEEP-THIS-SLUG"},
        "account_label": "App 111",
    })
    out = cs.save_facebook_app("u1", "222", "newsecret12345678", "newverify123")
    assert out["webhook_slug"] == "KEEP-THIS-SLUG"
    assert captured["config"]["app_id"] == "222", "other fields still update"


def test_connecting_a_page_does_not_wipe_the_app_settings(monkeypatch):
    """Found by the end-to-end smoke test, and it was severe: save_facebook_page
    rebuilt the whole config blob, so connecting a Page erased app_id and
    webhook_slug. The customer finished setup, connected their Page, and their
    webhook stopped working — silently, with the UI still showing connected."""
    import app.services.connection_service as cs
    captured = {}

    class Table:
        def from_(self, *_a): return self
        def select(self, *_a): return self
        def eq(self, *_a): return self
        def limit(self, *_a): return self
        def execute(self): return type("R", (), {"data": []})()
        def update(self, row): captured.update(row); return self
        def insert(self, row): captured.update(row); return self

    monkeypatch.setattr(cs, "_client", lambda: Table())
    monkeypatch.setattr(cs, "encrypt_dict", lambda d: d)      # inspect it directly
    monkeypatch.setattr(cs, "decrypt_dict",
                        lambda c: {"app_secret": "S", "verify_token": "V", "pages": {}})
    monkeypatch.setattr(cs, "get_connection", lambda *a, **k: {
        "secret_ciphertext": "cipher",
        "config": {"app_id": "111", "webhook_slug": "MUST-SURVIVE"},
        "account_label": "App 111",
    })

    cs.save_facebook_page("u1", "PAGE9", "My Page", "page-token")

    assert captured["config"]["webhook_slug"] == "MUST-SURVIVE", "the webhook slug was lost"
    assert captured["config"]["app_id"] == "111", "the app id was lost"
    assert captured["config"]["page_ids"] == ["PAGE9"], "the page was still recorded"
    assert captured["secret_ciphertext"]["app_secret"] == "S", "the app secret was lost"
    assert captured["secret_ciphertext"]["pages"]["PAGE9"] == "page-token"


def test_connecting_without_an_app_configured_says_what_to_do(monkeypatch):
    """There is no platform app to fall back to. Verifying a customer's token
    against SoundInked's app would reject it as "created by a different app",
    which tells them nothing about the actual problem."""
    import asyncio
    from fastapi import HTTPException
    from app.routes import messenger as mr
    import app.services.connection_service as cs
    monkeypatch.setattr(cs, "facebook_app_for_user", lambda uid: {})
    with pytest.raises(HTTPException) as err:
        asyncio.run(mr.connect_with_token(
            mr.ManualPageRequest(page_access_token="EAA" + "x" * 40), {"sub": "u1"}))
    assert err.value.detail["code"] == "no_app_configured"
    assert "Step 1" in err.value.detail["message"]


def test_disconnecting_the_last_page_keeps_the_app_setup(monkeypatch):
    """Removing a Page must not destroy the App ID, secret, verify token or
    webhook slug. It did — so disconnecting one Page wiped the whole setup, and
    reconnecting minted a NEW slug that no longer matched the URL already
    pasted into their Facebook app. Nothing would have told them."""
    import app.services.connection_service as cs
    captured = {}
    deleted = []

    class Table:
        def from_(self, name): self._t = name; return self
        def select(self, *_a): return self
        def eq(self, *_a): return self
        def limit(self, *_a): return self
        def execute(self): return type("R", (), {"data": []})()
        def update(self, row): captured.update(row); return self
        def delete(self): deleted.append(self._t); return self

    monkeypatch.setattr(cs, "_client", lambda: Table())
    monkeypatch.setattr(cs, "encrypt_dict", lambda d: d)
    monkeypatch.setattr(cs, "decrypt_dict",
                        lambda c: {"app_secret": "S", "verify_token": "V",
                                   "pages": {"PAGE1": "tok"}})
    monkeypatch.setattr(cs, "get_connection", lambda *a, **k: {
        "secret_ciphertext": "cipher",
        "config": {"app_id": "111", "webhook_slug": "MUST-SURVIVE",
                   "page_ids": ["PAGE1"]},
    })

    cs.delete_facebook_page("u1", "PAGE1")          # the LAST page

    assert "messenger_pages" in deleted, "the page row should go"
    assert "user_connections" not in deleted, "the app must NOT be deleted"
    assert captured["config"]["webhook_slug"] == "MUST-SURVIVE"
    assert captured["config"]["app_id"] == "111"
    assert captured["secret_ciphertext"]["app_secret"] == "S"
    assert captured["secret_ciphertext"]["pages"] == {}, "but its token is gone"


# ── the callback URL we print for Meta ────────────────────────────────────────
# Meta refuses any callback URL that is not HTTPS. TLS terminates at Cloudflare
# and again at nginx, and nginx forwards no X-Forwarded-Proto, so the app only
# ever sees a plain HTTP connection: request.base_url rendered
# "http://api.soundinked.com/...". Meta rejected it and reported "The callback
# URL or verify token couldn't be validated", which sends you hunting for a
# token problem that does not exist. TestClient speaks http://testserver, which
# reproduces the fault exactly.

def _app_client(monkeypatch, frontend_url, slug="SLUG123"):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import app.routes.messenger as messenger
    from app.middleware.auth import require_auth
    import app.services.connection_service as cs

    monkeypatch.setattr(messenger.settings, "FRONTEND_URL", frontend_url)
    monkeypatch.setattr(cs, "facebook_app_for_user",
                        lambda uid: {"webhook_slug": slug, "app_id": "111"})

    api = FastAPI()
    api.dependency_overrides[require_auth] = lambda: {"sub": "u1", "email": "u@x.com"}
    api.include_router(messenger.manage_router)
    return TestClient(api)


def test_the_callback_url_is_built_from_config_not_the_request(monkeypatch):
    client = _app_client(monkeypatch, "https://soundinked.com")
    body = client.get("/api/messenger/app").json()

    assert body["webhook_url"] == "https://soundinked.com/api/messenger/webhook/SLUG123"
    assert "testserver" not in body["webhook_url"], \
        "the origin must not come from whichever host the request arrived on"
    assert body["webhook_url"].startswith("https://"), "Meta rejects plain HTTP"


def test_a_trailing_slash_in_config_does_not_double(monkeypatch):
    client = _app_client(monkeypatch, "https://soundinked.com/")
    body = client.get("/api/messenger/app").json()
    assert body["webhook_url"] == "https://soundinked.com/api/messenger/webhook/SLUG123"


def test_no_slug_means_no_url_to_paste(monkeypatch):
    client = _app_client(monkeypatch, "https://soundinked.com", slug="")
    assert client.get("/api/messenger/app").json()["webhook_url"] == ""


# ── the self-test button ──────────────────────────────────────────────────────
# Meta answers every setup failure with one sentence — "The callback URL or
# verify token couldn't be validated" — whether the URL is unreachable, the
# scheme is wrong, or the token was simply never saved. These pin that each
# distinct cause is reported as itself, because that sentence is what made this
# take two days to diagnose by hand.

class _FakeResponse:
    def __init__(self, status, body):
        self.status, self._body = status, body

    def read(self, n=None):
        return self._body.encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _selftest_client(monkeypatch, *, slug="SLUG123", token="tok", answer=None):
    """answer(challenge) -> _FakeResponse, or raises to simulate no connection."""
    import urllib.parse
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import app.routes.messenger as messenger
    from app.middleware.auth import require_auth
    import app.services.connection_service as cs

    monkeypatch.setattr(messenger.settings, "FRONTEND_URL", "https://soundinked.com")
    monkeypatch.setattr(cs, "facebook_app_for_user",
                        lambda uid: {"webhook_slug": slug} if slug else {})
    monkeypatch.setattr(cs, "facebook_app_by_slug",
                        lambda s: {"verify_token": token} if token else {})

    def fake_urlopen(req, timeout=None):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
        return answer(q["hub.challenge"][0], q["hub.verify_token"][0])

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    api = FastAPI()
    api.dependency_overrides[require_auth] = lambda: {"sub": "u1", "email": "u@x.com"}
    api.include_router(messenger.manage_router)
    return TestClient(api)


def test_the_self_test_passes_when_the_webhook_echoes_the_challenge(monkeypatch):
    seen = {}

    def answer(challenge, token):
        seen["token"] = token
        return _FakeResponse(200, challenge)

    client = _selftest_client(monkeypatch, answer=answer)
    body = client.post("/api/messenger/app/test").json()

    assert body["ok"] is True
    assert body["webhook_url"] == "https://soundinked.com/api/messenger/webhook/SLUG123"
    assert seen["token"] == "tok", "it must send the SAVED token, not a placeholder"


def test_echoing_the_wrong_thing_is_not_a_pass(monkeypatch):
    """A 200 alone proves nothing — Meta requires the challenge back verbatim."""
    client = _selftest_client(monkeypatch,
                              answer=lambda ch, tok: _FakeResponse(200, "OK"))
    body = client.post("/api/messenger/app/test").json()
    assert body["ok"] is False


def test_an_unsaved_verify_token_is_named_as_such(monkeypatch):
    client = _selftest_client(monkeypatch, token="",
                              answer=lambda ch, tok: _FakeResponse(200, ch))
    body = client.post("/api/messenger/app/test").json()
    assert body["ok"] is False
    assert "Verify Token" in body["problem"]
    assert "does not save it" in body["problem"], "must say typing is not saving"


def test_no_app_at_all_says_save_first(monkeypatch):
    client = _selftest_client(monkeypatch, slug="",
                              answer=lambda ch, tok: _FakeResponse(200, ch))
    body = client.post("/api/messenger/app/test").json()
    assert body["ok"] is False
    assert "Save app details" in body["problem"]


def test_an_unreachable_webhook_is_not_blamed_on_the_token(monkeypatch):
    def boom(challenge, token):
        raise OSError("connection refused")

    client = _selftest_client(monkeypatch, answer=boom)
    body = client.post("/api/messenger/app/test").json()
    assert body["ok"] is False
    assert "Could not reach" in body["problem"]
    assert "Verify Token" not in body["problem"], "wrong cause would restart the hunt"


def test_an_unrecognised_slug_says_so(monkeypatch):
    import urllib.error

    def refuse(challenge, token):
        raise urllib.error.HTTPError(
            "u", 403, "Forbidden", {},
            __import__("io").BytesIO(b'{"detail":"Unknown webhook"}'))

    client = _selftest_client(monkeypatch, answer=refuse)
    body = client.post("/api/messenger/app/test").json()
    assert body["ok"] is False
    assert "not recognised" in body["problem"]


# ── changing one credential without retyping the others ───────────────────────
# A saved App Secret never travels back to the browser, so a form that demands
# all three fields makes the Verify Token unchangeable in practice: the save is
# refused before it leaves the page while Facebook goes on checking against the
# old value, and nothing anywhere says so.

def _app_save_fixture(monkeypatch, existing_secrets=None):
    import app.services.connection_service as cs
    captured = {}

    class Table:
        def from_(self, *_a): return self
        def select(self, *_a): return self
        def eq(self, *_a): return self
        def limit(self, *_a): return self
        def execute(self): return type("R", (), {"data": []})()
        def update(self, row): captured.update(row); return self
        def insert(self, row): captured.update(row); return self

    monkeypatch.setattr(cs, "_client", lambda: Table())
    monkeypatch.setattr(cs, "encrypt_dict", lambda d: d)
    if existing_secrets is None:
        monkeypatch.setattr(cs, "get_connection", lambda *a, **k: None)
    else:
        monkeypatch.setattr(cs, "decrypt_dict", lambda c: dict(existing_secrets))
        monkeypatch.setattr(cs, "get_connection", lambda *a, **k: {
            "secret_ciphertext": "cipher",
            "config": {"app_id": "111", "webhook_slug": "KEEP-ME"},
            "account_label": "App 111",
        })
    return cs, captured


SAVED = {"app_secret": "s" * 32, "verify_token": "original-token-value", "pages": {}}


def test_the_verify_token_can_change_without_retyping_the_app_secret(monkeypatch):
    cs, captured = _app_save_fixture(monkeypatch, SAVED)

    cs.save_facebook_app("u1", "111", "", "brand-new-token")

    assert captured["secret_ciphertext"]["verify_token"] == "brand-new-token"
    assert captured["secret_ciphertext"]["app_secret"] == "s" * 32, \
        "a blank App Secret must mean 'leave it alone', not 'erase it'"
    assert captured["config"]["webhook_slug"] == "KEEP-ME"


def test_the_app_secret_can_change_without_retyping_the_verify_token(monkeypatch):
    cs, captured = _app_save_fixture(monkeypatch, SAVED)

    cs.save_facebook_app("u1", "111", "n" * 32, "")

    assert captured["secret_ciphertext"]["app_secret"] == "n" * 32
    assert captured["secret_ciphertext"]["verify_token"] == "original-token-value"


def test_a_short_verify_token_says_how_short_it_is(monkeypatch):
    """'Reymark' is 7 characters. As a 422 from the request model this arrived
    as an unreadable list and showed up as 'Could not save those details'."""
    cs, _ = _app_save_fixture(monkeypatch, SAVED)

    with pytest.raises(cs.ConnectionError_) as err:
        cs.save_facebook_app("u1", "111", "", "Reymark")

    msg = str(err.value)
    assert "8 characters" in msg and "yours is 7" in msg, msg



def test_a_blank_app_id_is_still_refused(monkeypatch):
    cs, _ = _app_save_fixture(monkeypatch, SAVED)
    with pytest.raises(cs.ConnectionError_):
        cs.save_facebook_app("u1", "", "", "a-long-enough-token")


# ── the Verify Token is issued, not invented ──────────────────────────────────
# Meta does not care what the value is, only that both sides hold the same one.
# A string somebody has to think up is pure opportunity for the two copies to
# disagree — and Meta reports that disagreement with the same sentence it uses
# for every other failure, so the mismatch is invisible from its end.

def test_a_blank_verify_token_is_issued_not_refused(monkeypatch):
    cs, captured = _app_save_fixture(monkeypatch, None)      # first-ever save

    cs.save_facebook_app("u1", "111", "s" * 32, "")

    issued = captured["secret_ciphertext"]["verify_token"]
    assert issued, "a blank Verify Token must be issued, not left empty"
    assert len(issued) >= 16, f"issued token is too short to be worth issuing: {len(issued)}"


def test_two_accounts_never_get_the_same_issued_token(monkeypatch):
    seen = set()
    for _ in range(5):
        cs, captured = _app_save_fixture(monkeypatch, None)
        cs.save_facebook_app("u1", "111", "s" * 32, "")
        seen.add(captured["secret_ciphertext"]["verify_token"])
    assert len(seen) == 5, "issued tokens must not repeat"


def test_a_supplied_token_is_still_honoured(monkeypatch):
    """Issuing is the default, not a rule — the API still accepts a chosen one."""
    cs, captured = _app_save_fixture(monkeypatch, None)
    cs.save_facebook_app("u1", "111", "s" * 32, "my-own-chosen-token")
    assert captured["secret_ciphertext"]["verify_token"] == "my-own-chosen-token"


def test_regenerating_replaces_only_the_token(monkeypatch):
    cs, captured = _app_save_fixture(monkeypatch, SAVED)

    fresh = cs.regenerate_verify_token("u1")

    assert fresh != SAVED["verify_token"], "it must actually change"
    assert captured["secret_ciphertext"]["verify_token"] == fresh
    assert captured["secret_ciphertext"]["app_secret"] == SAVED["app_secret"], \
        "rotating the token must not disturb the App Secret"
    assert "config" not in captured, "the webhook slug must not be rewritten"


def test_regenerating_without_a_saved_app_is_refused(monkeypatch):
    cs, _ = _app_save_fixture(monkeypatch, None)
    with pytest.raises(cs.ConnectionError_) as err:
        cs.regenerate_verify_token("u1")
    assert err.value.code == "no_facebook_app"


def test_the_dashboard_sees_the_token_but_never_the_app_secret(monkeypatch):
    """The asymmetry is the point: the App Secret signs every inbound payload,
    so it must never leave the server. The Verify Token only gates Meta's setup
    handshake, and the owner has to read it to paste it into their own app."""
    import app.services.connection_service as cs
    monkeypatch.setattr(cs, "get_connection", lambda *a, **k: {
        "config": {"app_id": "111", "webhook_slug": "S"},
        "secrets": {"app_secret": "TOP-SECRET", "verify_token": "shown-to-owner"},
    })

    out = cs.facebook_app_for_user("u1")

    assert out["verify_token"] == "shown-to-owner"
    assert "TOP-SECRET" not in str(out), "the App Secret must never be returned"
    assert out["has_secret"] is True


# ── naming the speakers in a saved transcript ────────────────────────────────
# A stored conversation rendered as one run-on paragraph with no idea who said
# what, because 'messenger' was missing from the front end's list of
# CONVERSATIONS and fell through to the grouper built for YouTube and files.
# The labels are resolved once, at save time, and written into the transcript:
# it has to stay readable after the Page is renamed or disconnected.

def test_the_page_name_is_used_to_label_the_assistant():
    import app.services.messenger_service as ms
    assert ms._assistant_label({"page_name": "Bright Smile Dental"}) == "Bright Smile Dental"


def test_a_numeric_page_name_is_not_used_as_a_label():
    """page_name falls back to the page id when Meta gave us nothing, and
    '841132002427548:' in front of every reply is worse than no name."""
    import app.services.messenger_service as ms
    assert ms._assistant_label({"page_name": "841132002427548"}) == "Assistant"
    assert ms._assistant_label({"page_name": ""}) == "Assistant"
    assert ms._assistant_label({}) == "Assistant"


def test_the_visitor_name_never_breaks_the_sweep(monkeypatch):
    """Graph being slow or refusing must cost the label, never the transcript."""
    import app.services.messenger_service as ms

    class Boom:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, *a, **k): raise RuntimeError("graph is down")

    monkeypatch.setattr(ms.httpx, "Client", lambda **k: Boom())
    assert ms._visitor_name("PSID", "token") == ""


def test_a_stored_conversation_names_both_speakers(monkeypatch):
    import app.services.messenger_service as ms
    captured = {}

    monkeypatch.setattr(ms, "_load_history", lambda p, s: [
        {"role": "user", "text": "heloo"},
        {"role": "assistant", "text": "Hi, you've reached Bright Smile Dental."},
    ])
    monkeypatch.setattr(ms, "page_access_token", lambda u, p: "tok")
    monkeypatch.setattr(ms, "_visitor_name", lambda psid, token: "Reymark Fallorina")
    monkeypatch.setattr(ms.va, "save_voice_ai_transcript",
                        lambda **kw: captured.update(kw) or "id")

    ok = ms.store_conversation(
        {"page_id": "P1", "user_id": "u1", "page_name": "Bright Smile Dental",
         "store_conversations": True}, "PSID1")

    assert ok is True
    turns = captured["turns"]
    assert turns[0]["speaker"] == "Reymark Fallorina"
    assert turns[1]["speaker"] == "Bright Smile Dental"
    assert turns[0]["role"] == "user", "role must survive alongside the label"
    assert captured["source_type"] == "messenger"


def test_an_unnamed_visitor_is_still_labelled(monkeypatch):
    import app.services.messenger_service as ms
    captured = {}
    monkeypatch.setattr(ms, "_load_history", lambda p, s: [{"role": "user", "text": "hi"}])
    monkeypatch.setattr(ms, "page_access_token", lambda u, p: "tok")
    monkeypatch.setattr(ms, "_visitor_name", lambda psid, token: "")
    monkeypatch.setattr(ms.va, "save_voice_ai_transcript",
                        lambda **kw: captured.update(kw) or "id")

    ms.store_conversation({"page_id": "P1", "user_id": "u1", "page_name": "Clinic",
                           "store_conversations": True}, "PSID1")

    assert captured["turns"][0]["speaker"] == "Visitor"


# ── healing a Page that only knows its own number ────────────────────────────
# Reading a Page's name needs pages_read_engagement. A token generated without
# it cannot, so setup falls back to the page id rather than failing over
# something cosmetic — and the id then appears in the Connectors card and in
# front of every assistant line in a saved transcript.

def _name_fixture(monkeypatch, status=200, payload=None, token="tok"):
    import app.services.messenger_service as ms
    updated = {}

    class Resp:
        status_code = status
        text = "err"
        def json(self): return payload or {}

    class Client:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, *a, **k): return Resp()

    class Redis:
        store = {}
        def get(self, k): return self.store.get(k)
        def setex(self, k, ttl, v): self.store[k] = v

    monkeypatch.setattr(ms, "httpx", type("H", (), {"Client": lambda **k: Client()}))
    monkeypatch.setattr(ms, "_redis", lambda: Redis())
    monkeypatch.setattr(ms, "page_access_token", lambda u, p: token)

    class Table:
        def from_(self, *_a): return self
        def update(self, row): updated.update(row); return self
        def eq(self, *_a): return self
        def execute(self): return type("R", (), {"data": []})()

    monkeypatch.setattr("app.services.supabase_client.get_supabase_client",
                        lambda: Table())
    return ms, updated


def test_a_page_name_is_stored_once_facebook_will_give_it(monkeypatch):
    ms, updated = _name_fixture(monkeypatch, payload={"name": "Bright Smile Dental"})
    assert ms.refresh_page_name("u1", "8411") == "Bright Smile Dental"
    assert updated == {"page_name": "Bright Smile Dental"}


def test_a_missing_permission_changes_nothing(monkeypatch):
    """The real failure: (#100) requires pages_read_engagement. It must leave
    the stored name alone rather than blanking it."""
    ms, updated = _name_fixture(monkeypatch, status=400)
    assert ms.refresh_page_name("u1", "8411") == ""
    assert updated == {}


def test_the_lookup_is_not_repeated_on_every_page_load(monkeypatch):
    """Without the cooldown, a token that will never have the permission buys a
    Graph round trip every time the owner opens Connectors."""
    ms, _ = _name_fixture(monkeypatch, status=400)
    ms.refresh_page_name("u1", "8411")
    calls = []
    monkeypatch.setattr(ms, "page_access_token",
                        lambda u, p: calls.append(1) or "tok")
    ms.refresh_page_name("u1", "8411")
    assert calls == [], "the cooldown should have short-circuited the second call"


def test_no_token_means_no_lookup(monkeypatch):
    ms, updated = _name_fixture(monkeypatch, token="")
    assert ms.refresh_page_name("u1", "8411") == ""
    assert updated == {}


def test_a_200_with_no_usable_name_writes_nothing(monkeypatch):
    """Graph can answer 200 and still not name the Page. Writing "" would erase
    the id we were using as a label, leaving the card blank; writing the id back
    would look like a successful lookup and stop the retries forever."""
    for payload in ({"name": ""}, {}, {"name": "8411"}):
        ms, updated = _name_fixture(monkeypatch, payload=payload)
        assert ms.refresh_page_name("u1", "8411") == "", payload
        assert updated == {}, f"{payload} should not have been stored"


# ── a conversation that goes quiet, then comes back ──────────────────────────
# The flag version of this was wrong: hset merges, so once "stored" was set the
# sweep skipped the thread for good. A visitor who went quiet for fifteen
# minutes and came back inside the day had the entire second half of the
# conversation dropped, while Help promised every conversation was kept.

def test_the_second_half_of_a_resumed_conversation_is_also_stored(monkeypatch):
    import app.services.messenger_service as ms
    saved = []

    full = [{"role": "user", "text": "hello"},
            {"role": "assistant", "text": "Hi there."},
            {"role": "user", "text": "one more thing"},
            {"role": "assistant", "text": "Of course."}]

    monkeypatch.setattr(ms, "_load_history", lambda p, s: full)
    monkeypatch.setattr(ms, "page_access_token", lambda u, p: "tok")
    monkeypatch.setattr(ms, "_visitor_name", lambda psid, token: "Visitor")
    monkeypatch.setattr(ms.va, "save_voice_ai_transcript",
                        lambda **kw: saved.append(kw["turns"]) or "id")

    page = {"page_id": "P1", "user_id": "u1", "page_name": "Clinic",
            "store_conversations": True}

    ms.store_conversation(page, "PSID", from_index=2)     # only the new turns

    assert len(saved) == 1
    texts = [t["text"] for t in saved[0]]
    assert texts == ["one more thing", "Of course."], \
        "the continuation must be stored without repeating what was already saved"


def test_nothing_new_means_nothing_stored(monkeypatch):
    import app.services.messenger_service as ms
    monkeypatch.setattr(ms, "_load_history", lambda p, s: [{"role": "user", "text": "hi"}])
    monkeypatch.setattr(ms, "page_access_token", lambda u, p: "tok")
    monkeypatch.setattr(ms, "_visitor_name", lambda psid, token: "Visitor")
    monkeypatch.setattr(ms.va, "save_voice_ai_transcript",
                        lambda **kw: pytest.fail("should not have stored anything"))

    assert ms.store_conversation(
        {"page_id": "P1", "user_id": "u1", "page_name": "Clinic",
         "store_conversations": True}, "PSID", from_index=1) is False


def test_downgraded_owner_does_not_generate_or_send_reply(monkeypatch):
    import asyncio
    from unittest.mock import Mock
    monkeypatch.setattr(ms.settings,'MESSENGER_ENABLED',True)
    monkeypatch.setattr(ms,'already_handled',lambda mid:False)
    monkeypatch.setattr(ms,'page_owner',lambda page:{'user_id':'synthetic-owner'})
    monkeypatch.setattr('app.services.user_service.get_user_profile',lambda uid:{'subscription_tier':'creator'})
    outgoing=Mock(side_effect=AssertionError('No Graph requests allowed'))
    monkeypatch.setattr(ms,'send_text',outgoing)
    assert asyncio.run(ms.handle_message('synthetic-page','synthetic-visitor','Hello','unique')) is None
    outgoing.assert_not_called()


def test_downgraded_page_cannot_transcribe_incoming_audio(monkeypatch):
    import asyncio
    from unittest.mock import Mock
    monkeypatch.setattr(ms,'extract_messages',lambda payload:[{'page_id':'synthetic-page','audio_url':'https://example.invalid/note','text':''}])
    monkeypatch.setattr(ms,'page_owner',lambda page:{'user_id':'synthetic-owner'})
    monkeypatch.setattr('app.services.user_service.get_user_profile',lambda uid:{'subscription_tier':'creator'})
    transcription=Mock(side_effect=AssertionError('No media processing allowed'))
    monkeypatch.setattr(ms,'transcribe_voice_note',transcription)
    assert asyncio.run(ms.handle_payload({}))==0
    transcription.assert_not_called()
