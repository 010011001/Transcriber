"""The URL cache key must identify the VIDEO, not the click that shared it.

BACKGROUND, 2026-08-19. url_cache held 6 rows and hit_count was 0 on every one:
the global cache had never served a single hit since it was built. Two bugs
compounded to guarantee that.

1. extract_video_id ran yt-dlp WITHOUT the residential proxy, so YouTube replied
   "Sign in to confirm you're not a bot" to the datacenter IP and extraction
   failed on every YouTube URL.
2. The fallback then hashed the raw URL. YouTube's share button appends a fresh
   ?si= tag every time it is pressed, so the same video shared twice produced two
   different hashes and could never match.

These tests cover (2) directly and pin the shape of (1).
"""
import inspect
import pathlib

from app.services.transcription_service import _normalise_url_for_key, extract_video_id


def test_share_tag_does_not_fork_the_key():
    """?si= is regenerated per share — the exact bug seen in production."""
    a = "https://youtu.be/WCrnS09vpfo?si=HePlzrFN9ahnOy6l"
    b = "https://youtu.be/WCrnS09vpfo?si=Zq7YbXk1p0aWmN3d"
    assert _normalise_url_for_key(a) == _normalise_url_for_key(b)


def test_common_tracking_params_are_stripped():
    base = "https://www.youtube.com/watch?v=abc123XYZ_-"
    for noise in ("&feature=share", "&utm_source=newsletter", "&pp=ygUK", "&fbclid=x"):
        assert _normalise_url_for_key(base + noise) == _normalise_url_for_key(base)


def test_param_order_does_not_fork_the_key():
    a = "https://example.com/watch?b=2&a=1"
    b = "https://example.com/watch?a=1&b=2"
    assert _normalise_url_for_key(a) == _normalise_url_for_key(b)


def test_path_case_is_preserved():
    """YouTube IDs are case-sensitive; the old code lowercased the whole URL.

    'WCrnS09vpfo' and 'wcrns09vpfo' are different videos. Folding case would
    have collided them and served the wrong transcript.
    """
    assert "WCrnS09vpfo" in _normalise_url_for_key("https://youtu.be/WCrnS09vpfo")


def test_host_case_and_trailing_slash_are_folded():
    a = _normalise_url_for_key("https://YouTu.BE/WCrnS09vpfo/")
    b = _normalise_url_for_key("https://youtu.be/WCrnS09vpfo")
    assert a == b


def test_different_videos_still_differ():
    """The point is deduplication, not collision."""
    a = _normalise_url_for_key("https://youtu.be/WCrnS09vpfo")
    b = _normalise_url_for_key("https://youtu.be/3tCDSidgro4")
    assert a != b


def test_unknown_params_are_kept():
    """Conservative by design — dropping a meaningful param serves the wrong file."""
    a = _normalise_url_for_key("https://example.com/a?page=2")
    b = _normalise_url_for_key("https://example.com/a")
    assert a != b


def test_extraction_does_NOT_pin_the_player_client():
    """The pin belongs on the media download, not on metadata extraction.

    `--print id` still runs format selection, and the pinned clients expose no
    matching format, so yt-dlp exits 1 with "Requested format is not available".
    Measured 2026-08-20 on four videos: all four failed with the pin, all four
    returned their ID without it. Adding the pin here is what put fresh sha256
    keys back into url_cache after the proxy fix had started producing real IDs.
    """
    src = inspect.getsource(extract_video_id)
    assert "_player_client_args" not in src, (
        "the player-client pin breaks `--print id`; it belongs only on the "
        "media-download calls in downloader.py"
    )


def test_extraction_failure_is_not_cached_for_a_month():
    """A transient failure must not key a video by a hash for 30 days."""
    import re
    src = pathlib.Path("app/services/transcription_service.py").read_text()
    m = re.search(r"setex\(redis_cache_key, (\d+), url_hash\)", src)
    assert m, "fallback caching not found"
    assert int(m.group(1)) <= 3600, (
        f"fallback cached for {m.group(1)}s — one bad extraction would poison "
        "the cache key far beyond the failure itself"
    )


def test_extraction_uses_public_youtube_policy(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import app.services.transcription_service as service

    cookies = tmp_path / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setenv("YTDLP_COOKIES_FILE", str(cookies))
    monkeypatch.setenv("YTDLP_PROXY", "http://proxy.example:8080")
    monkeypatch.delenv("YTDLP_YOUTUBE_COOKIES_ENABLED", raising=False)
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return SimpleNamespace(stdout="abc123XYZ_-\n")

    monkeypatch.setattr(service.subprocess, "run", run)
    assert extract_video_id("https://www.youtube.com/watch?v=abc123XYZ_-") == "abc123XYZ_-"
    cmd = calls[0]
    assert cmd[cmd.index("--proxy") + 1] == "http://proxy.example:8080"
    assert "--cookies" not in cmd
    assert "--extractor-args" not in cmd
    assert "--no-playlist" in cmd


def test_fallback_hashes_the_normalised_url():
    src = inspect.getsource(extract_video_id)
    assert "_normalise_url_for_key(url)" in src
    assert "url.strip().lower()" not in src, "raw-URL hashing was the deduplication bug"
