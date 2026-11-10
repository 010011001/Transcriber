"""YouTube request policy after the November 2026 embedded-client 403 rollout.

Full audio downloads need anonymous default clients; a small --test request
can succeed even when the full media request is forbidden.
"""
import os
from unittest.mock import patch

from app.services.downloader import Downloader


def test_player_client_is_pinned_by_default():
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("YTDLP_PLAYER_CLIENTS", None)
        args = Downloader._player_client_args()
    assert args == ["--extractor-args", "youtube:player_client=default,-web_embedded"]


def test_player_client_is_env_tunable():
    """YouTube breaks clients regularly; retuning must not need a redeploy."""
    with patch.dict(os.environ, {"YTDLP_PLAYER_CLIENTS": "web"}):
        assert Downloader._player_client_args() == [
            "--extractor-args", "youtube:player_client=web",
        ]


def test_empty_env_restores_ytdlp_default_selection():
    with patch.dict(os.environ, {"YTDLP_PLAYER_CLIENTS": ""}):
        assert Downloader._player_client_args() == []
