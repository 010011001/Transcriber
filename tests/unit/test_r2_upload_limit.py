"""The upload cap must be enforced by R2, not merely requested of the browser.

BACKGROUND, 2026-08-20. The presigned URL signed only content-type and host, so
the server's size limit was a promise rather than a rule: declare 1 MB, pass
validation, then PUT any volume you liked for the next hour. Nothing checked the
real size afterwards, and R2 is a cost-capped free tier.

Measured against real R2 with a URL signed for 100 bytes:
    honest 100-byte body, header 100      -> 200, stored 100
    5 MB body with an honest 5 MB header  -> 403, nothing stored
    5 MB body lying that it is 100        -> 200, but only 100 bytes stored
The signed length is a ceiling that cannot be exceeded in either direction.
"""
import inspect
import pathlib
from unittest.mock import MagicMock, patch

from app.config import settings
from app.services import r2_service


def test_default_limit_is_one_gigabyte():
    """Asserted on the DEFAULT, not the resolved value.

    R2_MAX_UPLOAD_MB is deliberately env-tunable, so a machine with it set (this
    repo's own .env carries the old 1500) would make an assertion on
    settings.R2_MAX_UPLOAD_MB pass or fail for reasons unrelated to the code.
    The default is the thing this commit changes; the deployed value is patched
    separately in the environment.
    """
    import re
    src = pathlib.Path("app/config/__init__.py").read_text()
    m = re.search(r'R2_MAX_UPLOAD_MB[^=]*=\s*int\(os\.getenv\("R2_MAX_UPLOAD_MB",\s*"(\d+)"\)\)', src)
    assert m, "could not find the R2_MAX_UPLOAD_MB default"
    assert int(m.group(1)) == 1024, f"default is {m.group(1)}, expected 1024 (1 GB)"


def test_presigned_url_signs_the_content_length():
    """Without ContentLength in Params the cap is unenforceable."""
    fake = MagicMock()
    fake.generate_presigned_url.return_value = "https://r2.example/signed"
    with patch.object(r2_service, "_get_r2_client", return_value=fake):
        r2_service.generate_presigned_upload_url("t1", "clip.mp4", "video/mp4", 12345)

    params = fake.generate_presigned_url.call_args.kwargs["Params"]
    assert params["ContentLength"] == 12345, "size must be part of the signature"
    assert params["ContentType"] == "video/mp4"


def test_content_length_is_a_required_argument():
    """A caller must not be able to omit it and silently lose enforcement."""
    sig = inspect.signature(r2_service.generate_presigned_upload_url)
    p = sig.parameters["content_length"]
    assert p.default is inspect.Parameter.empty


def test_get_object_size_reports_absence_rather_than_raising():
    from botocore.exceptions import ClientError
    fake = MagicMock()
    fake.head_object.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadObject")
    with patch.object(r2_service, "_get_r2_client", return_value=fake):
        assert r2_service.get_object_size("uploads/missing") == -1


def test_get_object_size_returns_actual_bytes():
    fake = MagicMock()
    fake.head_object.return_value = {"ContentLength": 987}
    with patch.object(r2_service, "_get_r2_client", return_value=fake):
        assert r2_service.get_object_size("uploads/x") == 987


def test_finalize_verifies_actual_size_and_bins_oversized_uploads():
    """Defence in depth: the check that still holds if signing is loosened.

    Asserted on the source because the route is heavily auth-wrapped; what
    matters is that finalize consults the REAL size and deletes on rejection
    rather than trusting the number the client sent at init.
    """
    from app.routes import transcribe
    src = inspect.getsource(transcribe.finalize_r2_upload)
    assert "get_object_size" in src, "finalize must check what actually landed"
    assert "delete_object" in src, "a rejected upload must not squat on the quota"
    assert "R2_MAX_UPLOAD_MB" in src
    assert "413" in src


def test_init_route_rejects_before_signing():
    from app.routes import transcribe
    src = inspect.getsource(transcribe)
    assert "R2_MAX_UPLOAD_MB * 1024 * 1024" in src
    assert "file_too_large" in src
