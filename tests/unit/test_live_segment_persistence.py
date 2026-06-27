"""Part A: live segments are persisted to Redis continuously (durable write).

These guard the fix where a dropped/crashed live WS connection no longer loses
already-spoken transcript: each finalized segment is written to Redis in
on_final (via persist_segment), and finalize reads from Redis — so there is no
in-memory-only window and no double-write.
"""
import fakeredis
import app.services.live_transcription_service as live_svc


def _fake_redis(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(live_svc, "get_redis_client", lambda: r)
    return r


def test_persist_segment_appends_to_redis(monkeypatch):
    r = _fake_redis(monkeypatch)
    sid = "sess-1"
    live_svc.persist_segment(sid, {"start": 0.0, "end": 1.0, "text": "Hello there."})
    live_svc.persist_segment(sid, {"start": 1.0, "end": 2.0, "text": "How are you?"})

    got = live_svc.get_all_segments(sid)
    assert [s["text"] for s in got] == ["Hello there.", "How are you?"]


def test_persist_segment_sets_rolling_ttl(monkeypatch):
    r = _fake_redis(monkeypatch)
    sid = "sess-ttl"
    live_svc.persist_segment(sid, {"start": 0.0, "end": 1.0, "text": "x"})
    ttl = r.ttl(f"{live_svc.SEGMENTS_PREFIX}{sid}")
    # TTL is set and within the heartbeat window (not -1 = no expiry, not -2 = gone)
    assert 0 < ttl <= live_svc.SESSION_HEARTBEAT_TTL


def test_persist_then_read_is_in_order_no_dupes(monkeypatch):
    r = _fake_redis(monkeypatch)
    sid = "sess-order"
    texts = ["One.", "Two.", "Three.", "Four."]
    for i, t in enumerate(texts):
        live_svc.persist_segment(sid, {"start": float(i), "end": float(i + 1), "text": t})

    got = [s["text"] for s in live_svc.get_all_segments(sid)]
    assert got == texts            # in order
    assert len(got) == len(texts)  # no duplicates


def test_persist_segment_survives_redis_error(monkeypatch):
    # A Redis hiccup must never raise into the live stream.
    class Boom:
        def rpush(self, *a, **k):
            raise RuntimeError("redis down")

        def expire(self, *a, **k):
            raise RuntimeError("redis down")

    monkeypatch.setattr(live_svc, "get_redis_client", lambda: Boom())
    # Should swallow the error, not raise.
    live_svc.persist_segment("sess-err", {"start": 0.0, "end": 1.0, "text": "x"})
