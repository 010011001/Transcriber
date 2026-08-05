"""A connected calendar that cannot actually book anything.

Verifying the API KEY was never enough. A valid key with a stale event type id
saved cleanly, turned the connection green, and then 404'd on every lookup
inside live conversations — the assistant told visitors it couldn't check the
calendar, and nothing anywhere said why.

That is not hypothetical: event type 2193571 was deleted and recreated in
Cal.com, the stored id silently became a number Cal.com had never heard of,
and it stayed that way until someone tried to book by voice.
"""
import pytest

import app.services.voice_tools.providers.calcom as cal
from app.services import connection_service as cs


class _Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload
        self.text = text or str(payload or "")

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


@pytest.fixture
def http(monkeypatch):
    """Serve a queue of responses; one per request, last one repeats."""
    state = {"queue": [], "requests": [], "raise": None}

    class _Client:
        def __init__(self, timeout=None):
            state["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, params=None, headers=None):
            state["requests"].append({"url": url, "params": params, "headers": headers})
            if state["raise"]:
                raise state["raise"]
            q = state["queue"]
            return q.pop(0) if len(q) > 1 else (q[0] if q else _Resp(200, {"data": []}))

    import httpx
    monkeypatch.setattr(httpx, "Client", _Client, raising=False)
    return state


def _flat(*ids):
    return _Resp(200, {"data": [
        {"id": i, "title": f"Event {i}", "slug": f"e{i}", "lengthInMinutes": 30}
        for i in ids
    ]})


# ── Their response shape has moved before and will move again ──────────────

@pytest.mark.parametrize("payload", [
    # flat list under data
    {"data": [{"id": 6559193, "title": "30min", "slug": "30min", "lengthInMinutes": 30}]},
    # grouped by profile/team
    {"data": {"eventTypeGroups": [
        {"eventTypes": [{"id": 6559193, "title": "30min", "slug": "30min", "length": 30}]}
    ]}},
    # eventTypes directly under data
    {"data": {"eventTypes": [{"id": 6559193, "title": "30min", "slug": "30min"}]}},
    # no envelope at all
    [{"id": 6559193, "title": "30min", "slug": "30min"}],
])
def test_every_shape_we_have_seen_parses(payload):
    parsed = cal._parse_event_types(payload)
    assert [t["id"] for t in parsed] == [6559193]


def test_entries_without_a_usable_id_are_dropped():
    """A half-parsed entry is worse than a missing one — it could be stored."""
    parsed = cal._parse_event_types({"data": [
        {"id": 1, "title": "ok"}, {"title": "no id"}, {"id": "abc"}, "junk",
    ]})
    assert [t["id"] for t in parsed] == [1]


# ── "Couldn't ask" must never be read as "you have none" ───────────────────

def test_unreachable_returns_none_not_empty(http):
    """None and [] drive opposite decisions: [] REJECTS the id."""
    http["raise"] = RuntimeError("connection reset")
    assert cal.list_event_types("cal_live_x") is None


def test_an_error_status_returns_none(http):
    http["queue"] = [_Resp(500, None, text="upstream boom")]
    assert cal.list_event_types("cal_live_x") is None


def test_it_retries_on_the_other_api_version(http):
    """Cal.com has moved this header before; one 200-but-unparseable answer
    must not be mistaken for an empty account."""
    http["queue"] = [_Resp(200, {"data": {"weird": 1}}), _flat(6559193)]
    types = cal.list_event_types("cal_live_x")
    assert [t["id"] for t in types] == [6559193]
    assert len(http["requests"]) == 2


def test_event_type_exists_is_tri_state(http):
    http["queue"] = [_flat(6559193)]
    assert cal.event_type_exists("k", 6559193) is True
    assert cal.event_type_exists("k", 2193571) is False
    http["raise"] = RuntimeError("down")
    assert cal.event_type_exists("k", 6559193) is None


# ── The gate that would have caught it ─────────────────────────────────────

def test_a_stale_id_is_refused(http):
    """The exact bug: key is fine, id no longer exists."""
    http["queue"] = [_flat(6559193)]
    with pytest.raises(cs.ConnectionError_) as e:
        cs._assert_event_type_bookable("cal_live_x", 2193571)
    assert e.value.code == "event_type_not_found"


def test_the_refusal_names_what_they_can_use(http):
    """'Not found' alone leaves someone hunting through Cal.com's UI."""
    http["queue"] = [_flat(6559193)]
    with pytest.raises(cs.ConnectionError_) as e:
        cs._assert_event_type_bookable("cal_live_x", 2193571)
    assert "6559193" in str(e.value)


def test_a_real_id_passes(http):
    http["queue"] = [_flat(6559193, 42)]
    cs._assert_event_type_bookable("cal_live_x", 42)   # must not raise


def test_an_account_with_no_event_types_says_so(http):
    http["queue"] = [_Resp(200, {"data": []})]
    with pytest.raises(cs.ConnectionError_) as e:
        cs._assert_event_type_bookable("cal_live_x", 1)
    assert "no event types" in str(e.value).lower()


def test_a_calcom_outage_does_not_block_connecting(http):
    """Rejecting on a failed lookup would turn their outage into 'you cannot
    connect your calendar at all'."""
    http["raise"] = RuntimeError("cal.com is down")
    cs._assert_event_type_bookable("cal_live_x", 2193571)   # must not raise


# ── Editing a live connection ──────────────────────────────────────────────

def test_settings_update_reuses_the_stored_key(http, monkeypatch):
    """Re-pasting a credential to change a number is how connections rot."""
    captured = {}
    monkeypatch.setattr(cs, "get_connection", lambda u, p: {
        "secrets": {"api_key": "cal_live_stored"},
        "config": {"event_type_id": 2193571, "require_email": True},
    })

    class _Q:
        def update(self, row): captured["row"] = row; return self
        def eq(self, *a): return self
        def execute(self): return type("R", (), {"data": [{"config": captured["row"]["config"]}]})()

    monkeypatch.setattr(cs, "_client", lambda: type("C", (), {"from_": lambda s, t: _Q()})())
    http["queue"] = [_flat(6559193)]

    cs.update_calcom_settings("user-1", event_type_id=6559193)

    assert captured["row"]["config"]["event_type_id"] == 6559193
    # the key was used for validation and never rewritten
    assert "secret_ciphertext" not in captured["row"]
    assert http["requests"], "the new id was stored without checking it exists"


def test_settings_update_keeps_untouched_fields(http, monkeypatch):
    captured = {}
    monkeypatch.setattr(cs, "get_connection", lambda u, p: {
        "secrets": {"api_key": "k"},
        "config": {"event_type_id": 42, "require_email": True, "change_cutoff_hours": 24.0},
    })

    class _Q:
        def update(self, row): captured["row"] = row; return self
        def eq(self, *a): return self
        def execute(self): return type("R", (), {"data": []})()

    monkeypatch.setattr(cs, "_client", lambda: type("C", (), {"from_": lambda s, t: _Q()})())
    http["queue"] = [_flat(42, 99)]

    cs.update_calcom_settings("user-1", event_type_id=99)

    cfg = captured["row"]["config"]
    assert cfg["event_type_id"] == 99
    assert cfg["require_email"] is True, "an unrelated setting was silently reset"
    assert cfg["change_cutoff_hours"] == 24.0


def test_a_stale_id_cannot_be_saved_by_editing_either(http, monkeypatch):
    monkeypatch.setattr(cs, "get_connection", lambda u, p: {
        "secrets": {"api_key": "k"}, "config": {"event_type_id": 42},
    })
    http["queue"] = [_flat(42)]
    with pytest.raises(cs.ConnectionError_) as e:
        cs.update_calcom_settings("user-1", event_type_id=2193571)
    assert e.value.code == "event_type_not_found"


def test_editing_an_unconnected_account_is_a_404(monkeypatch):
    monkeypatch.setattr(cs, "get_connection", lambda u, p: None)
    with pytest.raises(cs.ConnectionError_) as e:
        cs.update_calcom_settings("user-1", event_type_id=1)
    assert e.value.status_code == 404


def test_an_unrecognised_shape_is_not_an_empty_account(http):
    """The dangerous confusion: if a shape change read as "you have none", a
    valid event type would be REJECTED and nobody could connect."""
    http["queue"] = [_Resp(200, {"data": {"somethingNew": [1, 2]}})]
    assert cal.list_event_types("k") is None


@pytest.mark.parametrize("payload", [
    {"data": []},
    {"data": {"eventTypeGroups": []}},
    {"data": {"eventTypeGroups": [{"eventTypes": []}]}},
    {"data": {"eventTypes": []}},
])
def test_a_genuinely_empty_account_is_recognised(http, payload):
    http["queue"] = [_Resp(200, payload)]
    assert cal.list_event_types("k") == []


def test_a_partial_settings_change_does_not_reset_the_rest(http, monkeypatch):
    """Changing the cutoff must not quietly stop collecting email addresses.
    _clean_booking_rules fills every field it knows, so a partial dict handed
    straight to it would switch off requirements nobody touched."""
    captured = {}
    monkeypatch.setattr(cs, "get_connection", lambda u, p: {
        "secrets": {"api_key": "k"},
        "config": {"event_type_id": 42, "require_email": True,
                   "require_phone": True, "change_cutoff_hours": 0.0},
    })

    class _Q:
        def update(self, row): captured["row"] = row; return self
        def eq(self, *a): return self
        def execute(self): return type("R", (), {"data": []})()

    monkeypatch.setattr(cs, "_client", lambda: type("C", (), {"from_": lambda s, t: _Q()})())

    cs.update_calcom_settings("user-1", booking_rules={"change_cutoff_hours": 24})

    cfg = captured["row"]["config"]
    assert cfg["change_cutoff_hours"] == 24.0
    assert cfg["require_email"] is True, "an untouched requirement was switched off"
    assert cfg["require_phone"] is True, "an untouched requirement was switched off"
