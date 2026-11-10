"""Guard public YouTube ingestion and failure on incomplete media."""
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.downloader import Downloader
from app.services.exceptions import NetworkError


@pytest.fixture
def configured_cookies(monkeypatch, tmp_path):
    path = tmp_path / "cookies.txt"
    path.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setenv("YTDLP_COOKIES_FILE", str(path))
    monkeypatch.delenv("YTDLP_YOUTUBE_COOKIES_ENABLED", raising=False)
    monkeypatch.delenv("YTDLP_PLAYER_CLIENTS", raising=False)
    return path


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=abc123XYZ_-",
    "https://youtu.be/abc123XYZ_-",
    "https://m.youtube.com/shorts/abc123XYZ_-",
    "https://www.youtube-nocookie.com/embed/abc123XYZ_-",
])
def test_public_youtube_does_not_send_account_cookies(configured_cookies, url):
    assert Downloader._cookies_args(url) == []


def test_youtube_cookies_require_explicit_opt_in(monkeypatch, configured_cookies):
    monkeypatch.setenv("YTDLP_YOUTUBE_COOKIES_ENABLED", "true")
    assert Downloader._cookies_args("https://youtu.be/abc123XYZ_-") == [
        "--cookies", str(configured_cookies),
    ]


@pytest.mark.parametrize("url", [
    "https://www.instagram.com/p/example/",
    "https://notyoutube.com/video",
    "https://youtube.com.example.org/video",
])
def test_other_sites_keep_configured_cookies(configured_cookies, url):
    assert Downloader._cookies_args(url) == ["--cookies", str(configured_cookies)]


def test_caption_and_audio_paths_share_anonymous_policy(monkeypatch, tmp_path, configured_cookies):
    downloader = Downloader(tmp_path / "media")
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if "-J" in cmd:
            return SimpleNamespace(stdout=json.dumps({
                "title": "Example", "duration": 20, "subtitles": {},
            }))
        Path(cmd[cmd.index("--output") + 1] + ".mp4").write_bytes(b"audio")
        return SimpleNamespace(stdout="download complete")

    monkeypatch.setattr("app.services.downloader.subprocess.run", run)
    monkeypatch.setattr(downloader, "_convert_to_wav", lambda src, dst: Path(dst).write_bytes(b"wav"))
    url = "https://www.youtube.com/watch?v=abc123XYZ_-"
    assert downloader.fetch_manual_captions(url, "job") is None
    path, title = downloader.download_audio_from_url(url, "job", downloader.last_probed_title)
    assert title == "Example"
    assert Path(path).read_bytes() == b"wav"
    assert len(calls) == 2  # the caption metadata prevents a redundant title lookup
    for cmd in calls:
        assert "--cookies" not in cmd
        assert cmd[cmd.index("--extractor-args") + 1] == "youtube:player_client=default,-web_embedded"
    assert "--abort-on-unavailable-fragments" in calls[1]
    assert calls[1][calls[1].index("--fragment-retries") + 1] == "5"


def test_missing_fragment_fails_without_converting_partial_audio(monkeypatch, tmp_path):
    downloader = Downloader(tmp_path)
    converted = []

    def run(cmd, **kwargs):
        partial = Path(cmd[cmd.index("--output") + 1] + ".mp4.part")
        partial.write_bytes(b"incomplete")
        raise subprocess.CalledProcessError(1, cmd, stderr="fragment unavailable")

    monkeypatch.setattr("app.services.downloader.subprocess.run", run)
    monkeypatch.setattr(downloader, "_convert_to_wav", lambda *args: converted.append(args))
    with pytest.raises(NetworkError, match="fragment unavailable"):
        downloader.download_audio_from_url("https://youtu.be/abc123XYZ_-", "failed-job", "Example")
    assert converted == []
    assert not list(tmp_path.glob("temp_audio_failed-job*"))
