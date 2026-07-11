"""F-2: unmatched /api/* GETs return a JSON 404, never the SPA shell HTML.

The SPA catch-all (app.main.serve_spa, @app.get("/{full_path:path}")) used to
serve a 200 HTML page for ANY unmatched GET, including /api/... paths — so a
browser-UA GET to e.g. /api/transcripts/abc read back 200 text/html instead of
a 404. These call the REAL handler and assert it short-circuits /api/* to a JSON
404 while still booting the SPA for real client routes.
"""
import asyncio

import pytest
from fastapi.responses import FileResponse, JSONResponse

import app.main as main


@pytest.mark.parametrize("full_path", [
    "api",
    "api/transcripts/abc",
    "api/does/not/exist",
    "api/v1/nonexistent",
    "api/payments/whatever",
])
def test_unmatched_api_get_returns_json_404(full_path):
    resp = asyncio.run(main.serve_spa(full_path))
    assert isinstance(resp, JSONResponse)
    assert resp.status_code == 404
    assert resp.media_type == "application/json"


@pytest.mark.parametrize("full_path", [
    "",            # "/" root
    "signin",
    "admin/overview",
    "live",
    "transcript/xyz",
    "apiary",      # NOT under /api/ — a made-up SPA-shaped path stays the shell
    "api-docs",    # hyphen, not the /api/ segment — stays the shell
])
def test_real_spa_routes_still_boot(full_path):
    resp = asyncio.run(main.serve_spa(full_path))
    assert isinstance(resp, FileResponse)
    # FileResponse of the SPA shell — not a JSON error.
    assert not isinstance(resp, JSONResponse)
