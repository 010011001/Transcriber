"""The YouTube player client must stay pinned on every yt-dlp invocation.

REGRESSION GUARD, 2026-08-19. Left to choose for itself, yt-dlp falls back to
the `android_vr` client, whose media URLs need a GVS PO Token; without one every
media fetch returns HTTP 403. That took URL transcription down for every YouTube
video — through a working residential proxy, with unexpired cookies, and with
the JS challenge solved, so none of the usual suspects looked wrong.

These tests fail if someone drops the flag from an invocation, or "improves" the
client list by adding a PO-Token client back into it.
"""
import inspect
import os
from unittest.mock import patch

from app.services.downloader import Downloader


def test_player_client_is_pinned_by_default():
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("YTDLP_PLAYER_CLIENTS", None)
        args = Downloader._player_client_args()
    assert args == ["--extractor-args", "youtube:player_client=web_embedded,web_safari"]


def test_player_client_is_env_tunable():
    """YouTube breaks clients regularly; retuning must not need a redeploy."""
    with patch.dict(os.environ, {"YTDLP_PLAYER_CLIENTS": "web"}):
        assert Downloader._player_client_args() == [
            "--extractor-args", "youtube:player_client=web",
        ]


def test_empty_env_restores_ytdlp_default_selection():
    with patch.dict(os.environ, {"YTDLP_PLAYER_CLIENTS": ""}):
        assert Downloader._player_client_args() == []


def test_default_list_excludes_po_token_clients():
    """`mweb` and `default` reintroduce the 403.

    yt-dlp merges formats across every client in the list, then happily selects
    format 139 from a PO-Token-requiring one. Verified on the box: adding them
    made the download fail again. A longer list is not a safer list.
    """
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("YTDLP_PLAYER_CLIENTS", None)
        value = Downloader._player_client_args()[1]
    clients = value.split("=", 1)[1].split(",")
    assert "mweb" not in clients
    assert "default" not in clients
    assert "tv_embedded" not in clients
    # web_embedded must lead: it is the only client offering audio-only formats.
    # Without it the format selector falls through to combined video, 10-20x the
    # bytes over the residential proxy.
    assert clients[0] == "web_embedded"


def test_every_ytdlp_invocation_pins_the_client():
    """Each command that shells out to yt-dlp must include the pin.

    The proxy is the right structural marker: every YouTube-bound invocation
    already routes through it, so a site with _proxy_args() and no
    _player_client_args() is one that will 403.
    """
    source = inspect.getsource(Downloader)
    proxy_sites = source.count("*self._proxy_args()")
    pinned_sites = source.count("*self._player_client_args()")
    assert proxy_sites > 0, "sanity: expected proxied yt-dlp invocations"
    assert pinned_sites == proxy_sites, (
        f"{proxy_sites} proxied yt-dlp invocation(s) but only {pinned_sites} pin "
        "the player client — an unpinned one will fall back to android_vr and 403"
    )
