"""The public API's URL endpoint must refuse internal addresses.

THE BUG THIS GUARDS (found 2026-08-18)
--------------------------------------
POST /api/v1/transcribe/url checked only that the string parsed as a URL, then
handed it straight to yt_dlp.extract_info — which fetches it from inside the
container, and (unlike the download stage) is NOT routed through YTDLP_PROXY.
So a caller could make the server issue arbitrary GETs to the cloud metadata
endpoint, sibling containers, or localhost.

The guard already existed and was already wired into the browser route
(routes/transcribe.py::_validate_url_format). This one route was missed. It
mattered because Service.API_ACCESS has allow_trial=True, so any free signup
reaches it for 7 days.
"""
import pytest

from app.services.url_security import UnsafeURLError, validate_public_url


BLOCKED = [
    ("http://169.254.169.254/latest/meta-data/", "AWS instance metadata"),
    ("http://127.0.0.1:6379/", "loopback"),
    ("http://localhost:8002/health", "loopback by name"),
    ("http://10.0.0.5/admin", "private 10/8"),
    ("http://192.168.1.1/", "private 192.168/16"),
    ("http://172.17.0.1:8890/", "the docker bridge — our own proxy hop"),
    ("http://[::1]/", "IPv6 loopback"),
    ("file:///etc/passwd", "non-http scheme"),
]


@pytest.mark.parametrize("url,why", BLOCKED)
def test_internal_targets_are_refused(url, why):
    with pytest.raises(UnsafeURLError):
        validate_public_url(url)


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://example.com/talk.mp3",
])
def test_public_urls_still_pass(url):
    """The guard must not break the actual product."""
    validate_public_url(url)


def test_the_api_v1_route_actually_calls_the_guard():
    """Route-level wiring, not just the helper.

    Asserting on the source keeps this honest: the helper passing its own unit
    tests is exactly the state the codebase was already in while the route was
    wide open.
    """
    import inspect
    from app.routes import api_v1

    src = inspect.getsource(api_v1.api_transcribe_url)
    # Match the CALLS, not the words — comments and imports mention both names.
    guard = src.index("validate_public_url(body.url)")
    fetch = src.index("ydl.extract_info(")
    assert guard < fetch, "the guard has to run BEFORE the URL is fetched"
