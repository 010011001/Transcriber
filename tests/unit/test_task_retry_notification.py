"""Regression for the duplicate 'Transcription failed' notification (2026-07-18).

URL/file transcription tasks autoretry (max_retries=3, exp backoff) on
transient errors like DownloaderError. Each retry re-runs the whole task
body, and the except blocks fired a user notification + webhook EVERY time —
so one failed URL produced up to 4 identical "Transcription failed" toasts.
_will_retry gates those user-facing signals to the FINAL attempt only.
"""
from types import SimpleNamespace

from app.worker.tasks import TranscriptionTask
from app.services.exceptions import DownloaderError, NetworkError, ProcessingError


def _task(retries, max_retries=3, autoretry_for=(DownloaderError, NetworkError, ProcessingError)):
    """Minimal stand-in with the attributes _will_retry reads."""
    return SimpleNamespace(
        autoretry_for=autoretry_for,
        max_retries=max_retries,
        request=SimpleNamespace(retries=retries),
    )


# _will_retry is a plain method — bind it to the stand-in via the class.
_will_retry = TranscriptionTask._will_retry


def test_retryable_error_suppresses_until_final_attempt():
    exc = DownloaderError("proxy down")
    assert _will_retry(_task(retries=0), exc) is True   # attempt 1 — will retry
    assert _will_retry(_task(retries=1), exc) is True   # retry 1
    assert _will_retry(_task(retries=2), exc) is True   # retry 2
    assert _will_retry(_task(retries=3), exc) is False  # retry 3 == max → FINAL, notify


def test_non_retryable_error_notifies_immediately():
    # ValueError (insufficient credits) is not in autoretry_for → never retried
    # → must notify on the first (only) attempt.
    assert _will_retry(_task(retries=0), ValueError("no credits")) is False


def test_other_retryable_types_also_gated():
    assert _will_retry(_task(retries=0), NetworkError("blip")) is True
    assert _will_retry(_task(retries=3), NetworkError("blip")) is False
    assert _will_retry(_task(retries=0), ProcessingError("x")) is True


def test_fail_safe_notifies_when_request_state_unavailable():
    # No request/retries attribute → fail safe returns False (notify once)
    broken = SimpleNamespace(autoretry_for=(DownloaderError,), max_retries=3)
    assert _will_retry(broken, DownloaderError("x")) is False


def test_no_autoretry_config_means_always_final():
    t = SimpleNamespace(autoretry_for=(), max_retries=0, request=SimpleNamespace(retries=0))
    assert _will_retry(t, DownloaderError("x")) is False
