from unittest.mock import patch
from hermes.sentry import sweep, checks
from hermes.sentry.checks import Incident


def test_high_incident_alerts_immediately(monkeypatch):
    crit = Incident("x_crit", "infra", "critical", "T", "d")
    monkeypatch.setattr(sweep, "REGISTRY", [checks.Check("x_crit", "infra", lambda: crit)])
    with patch.object(sweep, "scfg", return_value={"enabled": True}), \
         patch.object(sweep.incidents, "should_alert", return_value=True), \
         patch.object(sweep.incidents, "record", return_value="i1"), \
         patch.object(sweep.incidents, "recall", return_value=[]), \
         patch.object(sweep.incidents, "open_incident"), \
         patch.object(sweep.incidents, "active_keys", return_value=[]), \
         patch.object(sweep, "explain", return_value="because reasons"), \
         patch.object(sweep.alerting, "send_incident") as send, \
         patch.object(sweep.incidents, "mark_for_digest") as dig:
        sweep.run_sweep()
    send.assert_called_once()
    dig.assert_not_called()


def test_low_incident_goes_to_digest(monkeypatch):
    low = Incident("x_low", "pipeline", "low", "T", "d")
    monkeypatch.setattr(sweep, "REGISTRY", [checks.Check("x_low", "pipeline", lambda: low)])
    with patch.object(sweep, "scfg", return_value={"enabled": True}), \
         patch.object(sweep.incidents, "should_alert", return_value=True), \
         patch.object(sweep.incidents, "record", return_value="i1"), \
         patch.object(sweep.incidents, "recall", return_value=[]), \
         patch.object(sweep.incidents, "open_incident"), \
         patch.object(sweep.incidents, "active_keys", return_value=[]), \
         patch.object(sweep.alerting, "send_incident") as send, \
         patch.object(sweep.incidents, "mark_for_digest") as dig:
        sweep.run_sweep()
    send.assert_not_called()
    dig.assert_called_once()


def test_resolution_emitted_for_cleared_check(monkeypatch):
    monkeypatch.setattr(sweep, "REGISTRY", [])  # no checks fire
    with patch.object(sweep, "scfg", return_value={"enabled": True}), \
         patch.object(sweep.incidents, "active_keys", return_value=["was_open"]), \
         patch.object(sweep.incidents, "resolve") as res, \
         patch.object(sweep.alerting, "send_resolution") as sr:
        sweep.run_sweep()
    res.assert_called_once_with("was_open")
    sr.assert_called_once()


def test_disabled_is_noop(monkeypatch):
    monkeypatch.setattr(sweep, "REGISTRY",
                        [checks.Check("x", "i", lambda: Incident("x", "i", "critical", "T", "d"))])
    with patch.object(sweep, "scfg", return_value={"enabled": False}), \
         patch.object(sweep.alerting, "send_incident") as send:
        sweep.run_sweep()
    send.assert_not_called()
