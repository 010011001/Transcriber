"""Regression tests for the Orpheus streaming-WAV header fix.

Groq Orpheus returns a streamed WAV whose RIFF and `data` chunk sizes are the
0xFFFFFFFF placeholder (observed on prod: b'RIFF\\xff\\xff\\xff\\xffWAVEfmt ').
Android Chrome rejects such files with MediaError code 4. _normalize_wav must
rewrite the sizes so the file is spec-correct, and must leave sane WAVs and
non-WAV bytes untouched.
"""
import struct

from app.services.orpheus_service import _normalize_wav


def _streaming_wav(pcm: bytes) -> bytes:
    """Build a WAV like Orpheus streams it: 0xFFFFFFFF RIFF + data sizes."""
    fmt = struct.pack("<HHIIHH", 1, 1, 24000, 48000, 2, 16)
    return (
        b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE"
        + b"fmt " + struct.pack("<I", len(fmt)) + fmt
        + b"data" + struct.pack("<I", 0xFFFFFFFF) + pcm
    )


def _good_wav(pcm: bytes) -> bytes:
    fmt = struct.pack("<HHIIHH", 1, 1, 24000, 48000, 2, 16)
    body = (
        b"WAVE"
        + b"fmt " + struct.pack("<I", len(fmt)) + fmt
        + b"data" + struct.pack("<I", len(pcm)) + pcm
    )
    return b"RIFF" + struct.pack("<I", len(body)) + body


def test_streaming_header_is_fixed():
    pcm = b"\x00\x01" * 500
    fixed = _normalize_wav(_streaming_wav(pcm))
    assert fixed[:4] == b"RIFF" and fixed[8:12] == b"WAVE"
    riff_size = struct.unpack_from("<I", fixed, 4)[0]
    assert riff_size == len(fixed) - 8
    # data chunk starts after 12-byte RIFF header + 8+16 fmt chunk
    data_off = 12 + 8 + 16
    assert fixed[data_off:data_off + 4] == b"data"
    data_size = struct.unpack_from("<I", fixed, data_off + 4)[0]
    assert data_size == len(pcm)


def test_prod_observed_header_shape():
    # Exact head observed on prod: RIFF size placeholder, mono 16-bit 24kHz.
    pcm = b"\x00" * 64
    raw = _streaming_wav(pcm)
    assert raw[4:8] == b"\xff\xff\xff\xff"
    fixed = _normalize_wav(raw)
    assert b"\xff\xff\xff\xff" not in fixed[:44]


def test_valid_wav_unchanged():
    wav = _good_wav(b"\x01\x02" * 100)
    assert _normalize_wav(wav) == wav


def test_non_wav_passthrough():
    assert _normalize_wav(b"OggS notawav") == b"OggS notawav"
    assert _normalize_wav(b"") == b""
