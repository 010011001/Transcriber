"""One upload limit, agreed on by the backend, the browser and the copy.

BACKGROUND, 2026-08-20. Four numbers disagreed at once: R2_MAX_UPLOAD_MB=1500 in
the environment, 700 in the code default, 1500 hardcoded in r2Upload.ts, and
"500 MB" printed across /how-it-works, the /for/* pages and the API docs (taken
from MAX_FILE_SIZE_MB, which governs a different and older upload path). An
error message told users the cap was 1.5 GB.

The owner uploaded 1.2 GB expecting a 500 MB limit and it went through, which is
how all of this surfaced.

The backend is the enforcement — the byte count is signed into the presigned R2
URL, so R2 refuses anything larger. The frontend constant exists only so the
browser check and every user-facing sentence read from one place. This test is
what stops the two halves drifting apart again.
"""
import pathlib
import re

from app.config import settings

FRONTEND_PLANS = pathlib.Path("frontend/src/lib/plans.ts")
BACKEND_CONFIG = pathlib.Path("app/config/__init__.py")


def _frontend_max_mb() -> int:
    m = re.search(r"const MAX_UPLOAD_MB\s*=\s*(\d+)", FRONTEND_PLANS.read_text())
    assert m, "MAX_UPLOAD_MB not found in frontend/src/lib/plans.ts"
    return int(m.group(1))


def _backend_default_mb() -> int:
    m = re.search(
        r'R2_MAX_UPLOAD_MB[^=]*=\s*int\(os\.getenv\("R2_MAX_UPLOAD_MB",\s*"(\d+)"\)\)',
        BACKEND_CONFIG.read_text(),
    )
    assert m, "R2_MAX_UPLOAD_MB default not found in app/config/__init__.py"
    return int(m.group(1))


def test_frontend_and_backend_agree_on_the_limit():
    fe, be = _frontend_max_mb(), _backend_default_mb()
    assert fe == be, (
        f"frontend says {fe} MB, backend default says {be} MB. The browser check "
        "and the copy would then promise a different limit from the one R2 enforces."
    )


def test_the_limit_is_one_gigabyte():
    assert _backend_default_mb() == 1024


def test_no_hardcoded_size_claims_remain_in_user_facing_copy():
    """Every sentence quoting a limit must render from UPLOAD.label.

    A hardcoded "500 MB" is how the marketing pages ended up understating the
    real cap by half while an error message overstated it by 50%.
    """
    offenders = []
    for path in list(pathlib.Path("frontend/src/pages").rglob("*.tsx")) + \
                list(pathlib.Path("frontend/src/data").rglob("*.ts")):
        for i, line in enumerate(path.read_text().splitlines(), 1):
            # Tailwind classes like `text-red-500 mb-2` are not size claims.
            if re.search(r"\b(500|700|1500)\s?MB\b|\b1\.5\s?GB\b", line):
                offenders.append(f"{path}:{i}: {line.strip()[:70]}")
    assert not offenders, "hardcoded size claims found:\n  " + "\n  ".join(offenders)


def test_frontend_upload_check_uses_the_shared_constant():
    src = pathlib.Path("frontend/src/lib/r2Upload.ts").read_text()
    assert "UPLOAD.maxBytes" in src, "r2Upload must not carry its own number"
    assert not re.search(r"MAX_FILE_BYTES\s*=\s*\d+\s*\*", src)
