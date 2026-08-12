"""One timezone per business, with known provenance.

Before this, three places independently answered "what time is it for this
business" and all three said UTC for everyone: profiles.timezone was hardcoded
at signup with no route able to change it, the widget read a theme field nothing
ever wrote, and Cal.com's schedule — the value that actually decides when a
booking lands — was never read. Bookings succeeded at the wrong hour.

The rules worth pinning are the ones whose failure is silent: precedence (so a
calendar resync cannot revert the owner), rejection of unusable zones (so a bad
value cannot quietly become UTC again), and that every surface now resolves to
the same answer.
"""
import pytest
from unittest.mock import MagicMock

from app.services import timezone_service as tzs


# ── validation ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["UTC", "Asia/Dubai", "America/New_York", "Europe/London"])
def test_real_zones_validate(name):
    assert tzs.is_valid(name)


@pytest.mark.parametrize("name", ["", "   ", None, "Mars/Olympus", "GMT+4", "Asia/Duabi",
                                  "asia/dubai", "+04:00"])
def test_unusable_zones_are_rejected(name):
    """Checked against the same database ZoneInfo uses at booking time. A name
    that passed here and raised there would surface as a 500 mid-conversation."""
    assert not tzs.is_valid(name)


# ── reading ──────────────────────────────────────────────────────────────────

def test_business_timezone_reads_the_profile():
    assert tzs.business_timezone({"timezone": "Asia/Dubai"}) == "Asia/Dubai"


@pytest.mark.parametrize("profile", [None, {}, {"timezone": None}, {"timezone": ""},
                                     {"timezone": "Nowhere/Fake"}])
def test_business_timezone_falls_back_rather_than_raising(profile):
    """A wrong hour is bad; a 500 in the middle of someone's call is worse."""
    assert tzs.business_timezone(profile) == "UTC"


# ── precedence: the rule that stops a resync reverting the owner ─────────────

def _fake_supabase(monkeypatch, current_tz, current_source):
    """Supabase double that reports one existing profile and records updates."""
    captured = {}
    client = MagicMock()
    table = MagicMock()
    client.from_.return_value = table
    table.select.return_value = table
    table.eq.return_value = table
    table.limit.return_value = table
    table.execute.return_value = MagicMock(
        data=[{"timezone": current_tz, "timezone_source": current_source}]
    )

    def _update(payload):
        captured.update(payload)
        return table
    table.update.side_effect = _update

    import app.services.supabase_client as sc
    monkeypatch.setattr(sc, "get_supabase_client", lambda: client)
    return captured


def test_calcom_sets_the_timezone_when_nothing_else_has(monkeypatch):
    captured = _fake_supabase(monkeypatch, "UTC", tzs.SOURCE_DEFAULT)
    assert tzs.record_timezone("u1", "Asia/Dubai", tzs.SOURCE_CALCOM) is True
    assert captured["timezone"] == "Asia/Dubai"
    assert captured["timezone_source"] == tzs.SOURCE_CALCOM


def test_calcom_outranks_a_manual_value(monkeypatch):
    """Cal.com is the system of record and therefore wins.

    A manual override could not fix a wrong Cal.com schedule anyway: Cal.com
    checks availability against its own schedule's timezone, renders the
    owner's calendar in it, and sends the confirmation. Overriding here would
    only change the time printed on the customer's email while the real
    problem stayed — hiding it rather than fixing it.
    """
    captured = _fake_supabase(monkeypatch, "Asia/Dubai", tzs.SOURCE_USER)
    assert tzs.record_timezone("u1", "Africa/Lome", tzs.SOURCE_CALCOM) is True
    assert captured["timezone"] == "Africa/Lome"


def test_a_manual_value_does_not_displace_calcom(monkeypatch):
    captured = _fake_supabase(monkeypatch, "Africa/Lome", tzs.SOURCE_CALCOM)
    assert tzs.record_timezone("u1", "Asia/Dubai", tzs.SOURCE_USER) is False
    assert captured == {}


def test_a_manual_value_still_beats_a_browser_guess(monkeypatch):
    """The 48 of 49 accounts with no calendar connected have no Cal.com to
    defer to, so a deliberate value still has to mean something for them."""
    captured = _fake_supabase(monkeypatch, "Europe/Paris", tzs.SOURCE_BROWSER)
    assert tzs.record_timezone("u1", "Asia/Dubai", tzs.SOURCE_USER) is True
    assert captured["timezone"] == "Asia/Dubai"


def test_browser_loses_to_calcom(monkeypatch):
    captured = _fake_supabase(monkeypatch, "Africa/Lome", tzs.SOURCE_CALCOM)
    assert tzs.record_timezone("u1", "Europe/Paris", tzs.SOURCE_BROWSER) is False
    assert captured == {}


def test_calcom_replaces_a_browser_guess(monkeypatch):
    captured = _fake_supabase(monkeypatch, "Europe/Paris", tzs.SOURCE_BROWSER)
    assert tzs.record_timezone("u1", "Asia/Dubai", tzs.SOURCE_CALCOM) is True
    assert captured["timezone"] == "Asia/Dubai"


def test_an_unusable_zone_leaves_the_existing_value_alone(monkeypatch):
    """Writing UTC on a bad value would quietly recreate the whole defect."""
    captured = _fake_supabase(monkeypatch, "Asia/Dubai", tzs.SOURCE_CALCOM)
    assert tzs.record_timezone("u1", "Not/AZone", tzs.SOURCE_CALCOM) is False
    assert captured == {}


def test_an_unknown_source_is_ignored(monkeypatch):
    captured = _fake_supabase(monkeypatch, "UTC", tzs.SOURCE_DEFAULT)
    assert tzs.record_timezone("u1", "Asia/Dubai", "guessed") is False
    assert captured == {}


def test_a_no_op_write_is_skipped(monkeypatch):
    captured = _fake_supabase(monkeypatch, "Asia/Dubai", tzs.SOURCE_CALCOM)
    assert tzs.record_timezone("u1", "Asia/Dubai", tzs.SOURCE_CALCOM) is False
    assert captured == {}


# ── Cal.com: the schedule, never /me ─────────────────────────────────────────

def _http_returning(monkeypatch, status, payload):
    import httpx

    class FakeResponse:
        status_code = status
        def json(self): return payload

    class FakeClient:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, *a, **k): return FakeResponse()

    monkeypatch.setattr(httpx, "Client", FakeClient)


def test_the_default_schedules_timezone_is_used(monkeypatch):
    from app.services.voice_tools.providers import calcom
    _http_returning(monkeypatch, 200, {"data": [
        {"id": 1, "name": "Evenings", "timeZone": "America/New_York", "isDefault": False},
        {"id": 2, "name": "Working hours", "timeZone": "Asia/Dubai", "isDefault": True},
    ]})
    assert calcom.fetch_schedule_timezone("key") == "Asia/Dubai"


def test_the_first_schedule_is_used_when_none_is_marked_default(monkeypatch):
    from app.services.voice_tools.providers import calcom
    _http_returning(monkeypatch, 200, {"data": [
        {"id": 1, "timeZone": "Europe/Berlin"},
        {"id": 2, "timeZone": "Asia/Tokyo"},
    ]})
    assert calcom.fetch_schedule_timezone("key") == "Europe/Berlin"


@pytest.mark.parametrize("status,payload", [
    (404, {}), (401, {}), (500, {}),
    (200, {"data": []}), (200, {"data": None}), (200, {}),
    (200, {"data": [{"id": 1}]}),          # schedule with no timeZone at all
])
def test_a_schedule_lookup_that_fails_returns_empty_not_a_guess(monkeypatch, status, payload):
    """Connecting a calendar must still succeed when this does not — the
    timezone is worth having, not worth blocking setup for. And "" is what the
    caller checks, so a failure must never come back looking like a zone."""
    from app.services.voice_tools.providers import calcom
    _http_returning(monkeypatch, status, payload)
    assert calcom.fetch_schedule_timezone("key") == ""


def test_a_transport_failure_is_swallowed(monkeypatch):
    import httpx
    from app.services.voice_tools.providers import calcom

    class Boom:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, *a, **k): raise httpx.ConnectError("no route to host")

    monkeypatch.setattr(httpx, "Client", Boom)
    assert calcom.fetch_schedule_timezone("key") == ""


def test_the_schedules_endpoint_is_pinned_to_its_own_api_version():
    """Verified against a live account 2026-08-12: /v2/schedules answers under
    2024-06-11 and 404s under 2024-08-13 and 2024-09-04, which are the versions
    this file uses for bookings and slots. Reusing one of those would have
    turned every lookup into a silent empty string."""
    from app.services.voice_tools.providers import calcom
    assert calcom.DEFAULT_SCHEDULES_VERSION == "2024-06-11"
    assert calcom.DEFAULT_SCHEDULES_VERSION != calcom.DEFAULT_BOOKINGS_VERSION
    assert calcom.DEFAULT_SCHEDULES_VERSION != calcom.DEFAULT_SLOTS_VERSION


# ── the widget stops keeping its own copy ────────────────────────────────────

def test_widget_prefers_an_explicit_theme_timezone():
    """A business may genuinely want its public widget on a different zone."""
    from app.services import widget_service as ws
    assert ws._owner_timezone({"theme": {"timezone": "Asia/Tokyo"}}, "owner-1") == "Asia/Tokyo"


def test_widget_falls_back_to_the_owners_profile_not_utc(monkeypatch):
    """This is the actual fix: nothing ever wrote theme.timezone, so every
    widget in existence resolved times in UTC."""
    from app.services import widget_service as ws
    import app.services.user_service as us
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"timezone": "Asia/Dubai"})
    assert ws._owner_timezone({"theme": {}}, "owner-1") == "Asia/Dubai"


def test_widget_still_answers_when_there_is_no_owner():
    from app.services import widget_service as ws
    assert ws._owner_timezone({}, "") == "UTC"


def test_widget_survives_a_profile_lookup_failure(monkeypatch):
    from app.services import widget_service as ws
    import app.services.user_service as us

    def boom(_uid):
        raise RuntimeError("supabase down")
    monkeypatch.setattr(us, "get_user_profile", boom)
    assert ws._owner_timezone({"theme": {}}, "owner-1") == "UTC"


# ── the API surface ──────────────────────────────────────────────────────────

def test_profile_update_accepts_a_real_zone():
    from app.routes.auth import ProfileUpdateRequest
    assert ProfileUpdateRequest(timezone="Asia/Dubai").timezone == "Asia/Dubai"


def test_profile_update_rejects_a_bad_zone():
    from app.routes.auth import ProfileUpdateRequest
    with pytest.raises(Exception):
        ProfileUpdateRequest(timezone="Asia/Duabi")


def test_timezone_is_optional_so_other_edits_still_work():
    from app.routes.auth import ProfileUpdateRequest
    assert ProfileUpdateRequest(full_name="Ada").timezone is None


def test_onboarding_accepts_an_optional_timezone():
    """An old browser or a blocked Intl API must not cost someone their signup."""
    from app.routes.auth import OnboardingRequest
    assert OnboardingRequest(birthdate="1990-01-01").timezone is None
    assert OnboardingRequest(birthdate="1990-01-01", timezone="Europe/Paris").timezone == "Europe/Paris"


def test_profile_response_exposes_the_timezone_and_its_source():
    """The UI shows WHERE the value came from; a field with no line in the
    response model never reaches it."""
    from app.models.user import ProfileResponse
    r = ProfileResponse(id="u1", timezone="Asia/Dubai", timezone_source="calcom")
    assert r.timezone == "Asia/Dubai"
    assert r.timezone_source == "calcom"


def test_an_untouched_timezone_field_does_not_break_the_whole_save():
    """The profile form PUTs its entire state. When the timezone select was
    never touched it arrives as "", and rejecting that would 422 the request —
    failing the name and phone edits too, over a field nobody touched."""
    from app.routes.auth import ProfileUpdateRequest
    body = ProfileUpdateRequest(full_name="Ada", timezone="")
    assert body.timezone is None
    assert body.full_name == "Ada"
    # None is filtered out by update_me, so no timezone write is attempted.
    assert {k: v for k, v in body.model_dump().items() if v is not None} == {"full_name": "Ada"}


def test_whitespace_only_timezone_is_also_treated_as_absent():
    from app.routes.auth import ProfileUpdateRequest
    assert ProfileUpdateRequest(timezone="   ").timezone is None


# ── the ROUTE must obey precedence, not write past it ────────────────────────

def test_put_me_routes_the_timezone_through_the_precedence_rule(monkeypatch):
    """PUT /auth/me used to UPDATE the column directly, which walked straight
    past the rule that Cal.com owns this field — a typed value would silently
    replace a connected calendar's timezone. The route must delegate."""
    import app.routes.auth as auth_mod
    seen = {}

    def fake_record(user_id, tz, source):
        seen.update(user_id=user_id, tz=tz, source=source)
        return True

    import app.services.timezone_service as tzs_mod
    monkeypatch.setattr(tzs_mod, "record_timezone", fake_record)

    captured = {}

    class FakeTable:
        def from_(self, *_a): return self
        def select(self, *_a): return self
        def update(self, payload): captured.update(payload); return self
        def eq(self, *_a): return self
        def limit(self, *_a): return self
        def execute(self):
            return type("R", (), {"data": [{"id": "u1", "timezone": "Africa/Lome"}]})()

    monkeypatch.setattr(auth_mod, "get_supabase_client", lambda: FakeTable())

    import asyncio
    body = auth_mod.ProfileUpdateRequest(full_name="Ada", timezone="Asia/Dubai")
    asyncio.run(auth_mod.update_me(body, {"sub": "u1"}))

    assert seen == {"user_id": "u1", "tz": "Asia/Dubai", "source": tzs_mod.SOURCE_USER}
    assert "timezone" not in captured, "timezone must not be written directly"
    assert "timezone_source" not in captured
    assert captured.get("full_name") == "Ada", "other fields still save normally"
