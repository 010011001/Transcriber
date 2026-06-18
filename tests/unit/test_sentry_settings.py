from hermes.sentry import settings as s


def test_defaults_present():
    cfg = s.scfg()
    assert cfg["stuck_pending_sec"] >= 1
    assert cfg["min_workers"] >= 1
    assert cfg["enabled"] in (True, False)
    assert cfg["recall_count"] >= 1
