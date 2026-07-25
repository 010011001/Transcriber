"""Unit tests for manual-caption parsing in Downloader.

Covers the pure parsing/selection helpers used by fetch_manual_captions:
- json3 (YouTube's primary manual-caption format)
- WebVTT (fallback format), including rolling-duplicate dedupe + tag stripping
- manual-language selection (English exact/prefix; None otherwise)
- integration with the existing segments_to_plain_text contract
"""
import json

from app.services.downloader import Downloader
from app.services.transcript_stitcher import segments_to_plain_text


def test_parse_json3_basic_and_skips_whitespace():
    raw = json.dumps({"events": [
        {"tStartMs": 0, "dDurationMs": 2000, "segs": [{"utf8": "Hello"}, {"utf8": " world"}]},
        {"tStartMs": 2000, "dDurationMs": 3000, "segs": [{"utf8": "This is a test."}]},
        {"tStartMs": 5000, "dDurationMs": 1000, "segs": [{"utf8": "\n"}]},  # whitespace-only → skip
        {"tStartMs": 6000, "dDurationMs": 2000, "segs": [{"utf8": "Final line"}]},
    ]})
    segs = Downloader._parse_json3_captions(raw)
    assert len(segs) == 3
    assert segs[0] == {"start": 0.0, "end": 2.0, "text": "Hello world"}
    assert segs[1]["text"] == "This is a test."
    assert segs[2]["start"] == 6.0 and segs[2]["end"] == 8.0


def test_parse_json3_malformed_returns_empty():
    assert Downloader._parse_json3_captions("not json") == []
    assert Downloader._parse_json3_captions(json.dumps({"events": []})) == []


def test_parse_vtt_dedupes_rolling_and_strips_tags():
    vtt = """WEBVTT

00:00:00.000 --> 00:00:02.000
Hello world

00:00:02.000 --> 00:00:04.000
Hello world

00:00:04.000 --> 00:00:06.000
<c>Second</c> line here

00:00:06.000 --> 00:00:08.000
Second line here
"""
    segs = Downloader._parse_vtt_captions(vtt)
    assert [s["text"] for s in segs] == ["Hello world", "Second line here"]
    assert segs[0]["start"] == 0.0 and segs[0]["end"] == 2.0


def test_parse_vtt_handles_comma_millis():
    # Some VTT/SRT-ish variants use a comma before millis.
    vtt = """WEBVTT

00:00:01,500 --> 00:00:03,000
Comma millis line
"""
    segs = Downloader._parse_vtt_captions(vtt)
    assert len(segs) == 1
    assert segs[0]["start"] == 1.5 and segs[0]["end"] == 3.0


def test_pick_manual_caption_lang():
    assert Downloader._pick_manual_caption_lang({"en": [], "fr": []}) == "en"
    # prefix match when no exact "en"
    assert Downloader._pick_manual_caption_lang({"en-US": [], "es": []}) == "en-US"
    # no english → None (falls through to download+Whisper)
    assert Downloader._pick_manual_caption_lang({"fr": [], "de": []}) is None
    assert Downloader._pick_manual_caption_lang({}) is None
    assert Downloader._pick_manual_caption_lang(None) is None


def test_captions_look_unpunctuated():
    punctuated = [{"text": ("Hello there. How are you today? I am doing fine, thanks. "
                            "Let us begin the lesson now. ") * 4}]
    unpunct = [{"text": ("hello there how are you today i am doing fine thanks "
                         "let us begin the lesson now ") * 6}]
    short = [{"text": "just a handful of words with no marks"}]
    assert Downloader._captions_look_unpunctuated(unpunct) is True
    assert Downloader._captions_look_unpunctuated(punctuated) is False
    # too little text to judge reliably → keep (don't force a Whisper re-run)
    assert Downloader._captions_look_unpunctuated(short) is False


def test_segments_feed_plain_text_pipeline():
    raw = json.dumps({"events": [
        {"tStartMs": 0, "dDurationMs": 1000, "segs": [{"utf8": "Alpha"}]},
        {"tStartMs": 1000, "dDurationMs": 1000, "segs": [{"utf8": "Beta gamma"}]},
    ]})
    segs = Downloader._parse_json3_captions(raw)
    plain = segments_to_plain_text(json.dumps(segs))
    assert plain == "Alpha Beta gamma"
