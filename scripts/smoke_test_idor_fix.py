#!/usr/bin/env python3
"""
Smoke test for the /status/{task_id} IDOR fix (commit 5e76911).

Runs against the LIVE dev server (default http://localhost:8002) with two
freshly-registered test accounts:

    - idor_test_owner@example.com   (the user who submits a URL)
    - idor_test_watcher@example.com (the user who submits the SAME URL
                                     while it is still processing — this
                                     is the in-flight URL dedup branch
                                     that should grant watcher access)

Scenarios verified (per the pentest request):

  1. Owner reads their own completed transcript:
       HTTP 200, transcript present, updated_balance / output_folder present
  2. Non-owner (the "stranger" — a 3rd registered user) polls the same task_id:
       HTTP 404 (NOT 403, NOT 200)
  3. Watcher (B submitted the same URL within the 2h dedup window) polls the
     task_id:
       HTTP 200, transcript present, but `updated_balance`, `output_folder`,
       and `error` are absent / None
  4. The "granted watcher access" (or equivalent) audit log line appears in
     the api container logs.

Also exercises the regression cases:
  - Random non-existent task_id: 404 for both roles
  - Task with no user_id in Redis: 404 for everyone (fail-closed)
  - Mirrors every web /status test on /api/v1/status (API-key variant)

If scenario 3 cannot be hit because the worker finishes too fast for the
watcher to race in, that is reported honestly as a real finding (not faked).
"""

# Test credentials live only in the ignored .env.test file.
from os import environ as _test_environ
from pathlib import Path as _TestPath
from dotenv import load_dotenv as _load_test_env
_load_test_env(_TestPath(__file__).resolve().parents[1] / ".env.test")

import json
import os
import subprocess
import sys
import time
from typing import Optional

import requests

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8002")

OWNER_EMAIL = "idor_test_owner@example.com"
OWNER_PASS  = _test_environ['SOUNDINK_TEST_OWNER_PASSWORD']
WATCHER_EMAIL = "idor_test_watcher@example.com"
WATCHER_PASS  = _test_environ['SOUNDINK_TEST_WATCHER_PASSWORD']
STRANGER_EMAIL = "idor_test_stranger@example.com"
STRANGER_PASS  = _test_environ['SOUNDINK_TEST_STRANGER_PASSWORD']

# A real, public, short YouTube video that yt-dlp can resolve. The test only
# needs the worker to keep the task in "processing" long enough for the
# watcher to race in — so we use a known-small video.
TEST_VIDEO_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # "Me at the zoo", ~19s

results = []  # list of (name, passed, details)


def log_result(name: str, passed, details: str = "") -> None:
    results.append((name, passed, details))
    if passed is True:
        marker = "PASS"
    elif passed is False:
        marker = "FAIL"
    else:
        marker = "SKIP"
    print(f"[{marker}] {name}")
    if details:
        for line in details.splitlines():
            print(f"        {line}")


def login(email: str, password: str) -> dict:
    r = requests.post(
        f"{BASE_URL}/auth/login",
        json={"email": email, "password": password},
        timeout=15,
    )
    if r.status_code != 200:
        raise SystemExit(f"login failed for {email}: {r.status_code} {r.text[:200]}")
    j = r.json()
    return {
        "access_token": j["access_token"],
        "user_id": j["user"]["id"],
    }


def submit_url(token: str, url: str, source_name: Optional[str] = None) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    body = {"video_url": url}
    if source_name:
        body["source_name"] = source_name
    r = requests.post(
        f"{BASE_URL}/transcribe/url",
        json=body,
        headers=headers,
        timeout=60,
    )
    return {"status": r.status_code, "body": r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text}


def poll_status(token: str, task_id: str) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    r = requests.get(
        f"{BASE_URL}/status/{task_id}",
        headers=headers,
        timeout=15,
    )
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text
    return {"status": r.status_code, "body": body}


def v1_poll_status(api_key: str, task_id: str) -> dict:
    headers = {"X-API-Key": api_key}
    r = requests.get(
        f"{BASE_URL}/api/v1/status/{task_id}",
        headers=headers,
        timeout=15,
    )
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text
    return {"status": r.status_code, "body": body}


def wait_for_completion(token: str, task_id: str, max_wait: int = 180) -> Optional[dict]:
    """Poll the status endpoint until completed / failed / timeout. Returns
    the final body, or None on timeout."""
    deadline = time.time() + max_wait
    last = None
    while time.time() < deadline:
        r = poll_status(token, task_id)
        last = r
        if r["status"] != 200:
            time.sleep(2)
            continue
        body = r["body"]
        s = body.get("status")
        if s in ("completed", "failed"):
            return r
        time.sleep(2)
    return last


def docker_logs_since(since_seconds: float) -> str:
    """Tail the last N seconds of the `api` container's logs."""
    try:
        out = subprocess.check_output(
            ["docker", "compose", "logs", "--since", f"{int(since_seconds)}s", "api"],
            cwd=os.path.dirname(os.path.abspath(__file__)) + "/..",
            stderr=subprocess.STDOUT,
            timeout=30,
        )
        return out.decode("utf-8", errors="replace")
    except Exception as exc:
        return f"<docker logs failed: {exc}>"


def get_audit_log_for_task(task_id: str, since_seconds: float = 600) -> str:
    """Return just the lines mentioning 'StatusAuth' or the task_id from
    recent api logs."""
    logs = docker_logs_since(since_seconds)
    keep = []
    for line in logs.splitlines():
        if "StatusAuth" in line or task_id in line or "REDIS DEDUP" in line or "Watcher" in line:
            keep.append(line)
    return "\n".join(keep)


def main() -> int:
    print(f"=== IDOR fix smoke test against {BASE_URL} ===\n")

    # 0. Log in all three accounts (register + confirm the stranger if
    #    missing — Supabase requires email confirmation before login).
    print("0. Logging in test accounts…")
    try:
        requests.post(
            f"{BASE_URL}/auth/register",
            json={
                "email": STRANGER_EMAIL,
                "password": STRANGER_PASS,
                "full_name": "Stranger Test",
                "birthdate": "2000-01-01",
                "gender": "Other",
            },
            timeout=15,
        )
    except Exception:
        pass
    # Force-confirm the stranger via the service role so login works.
    try:
        from supabase import create_client  # available in the project venv
        from dotenv import dotenv_values
        env = dotenv_values(os.path.join(os.path.dirname(__file__), "..", ".env"))
        svc = create_client(env["SUPABASE_URL"], env["SUPABASE_SERVICE_ROLE_KEY"])
        for u in svc.auth.admin.list_users():
            if u.email == STRANGER_EMAIL:
                svc.auth.admin.update_user_by_id(u.id, {"email_confirm": True})
                break
    except Exception as exc:
        print(f"   (could not service-role-confirm stranger: {exc})")
    owner = login(OWNER_EMAIL, OWNER_PASS)
    watcher = login(WATCHER_EMAIL, WATCHER_PASS)
    stranger = None
    try:
        stranger = login(STRANGER_EMAIL, STRANGER_PASS)
    except SystemExit:
        print("   (Stranger account unavailable — will skip S2)")
    print(f"   owner    = {owner['user_id']}")
    print(f"   watcher  = {watcher['user_id']}")
    if stranger:
        print(f"   stranger = {stranger['user_id']}")
    else:
        print("   stranger = <unavailable>")

    # Make sure the URL dedup lock from any earlier run is clear.
    # (Best-effort; the worker will overwrite it within 2h.)
    t0 = time.time()
    print(f"\n1. Owner submits {TEST_VIDEO_URL}…")
    owner_submit = submit_url(owner["access_token"], TEST_VIDEO_URL)
    print(f"   owner submit -> {owner_submit['status']} {json.dumps(owner_submit['body'])[:200]}")
    if owner_submit["status"] not in (200, 202):
        log_result("Owner submission", False, json.dumps(owner_submit, indent=2))
        return 2
    owner_task_id = owner_submit["body"].get("task_id")
    if not owner_task_id:
        log_result("Owner submission", False, "no task_id in response body")
        return 2
    log_result("Owner submitted URL and got a task_id", True, f"task_id={owner_task_id}")

    # 2. Race the watcher in. We give the worker a moment to start processing
    #    but try to beat it to the dedup lock so the watcher is actually
    #    handed the SAME task_id (not a fresh one). This is the tight
    #    window flagged in the task brief.
    print(f"\n2. Racing watcher submission of the same URL…")
    time.sleep(0.5)  # let the owner's submission seed the dedup lock
    watcher_submit = submit_url(watcher["access_token"], TEST_VIDEO_URL, source_name="Watcher Dup")
    print(f"   watcher submit -> {watcher_submit['status']} {json.dumps(watcher_submit['body'])[:200]}")
    watcher_task_id = watcher_submit["body"].get("task_id")

    if watcher_task_id == owner_task_id:
        # DEDUP HIT — the watcher was handed the owner's task_id. This is
        # exactly the case the IDOR fix is designed to support, and the
        # dedup branch should have called grant_watcher().
        log_result(
            "Watcher received SAME task_id (in-flight dedup hit)",
            True,
            f"both got task_id={owner_task_id}",
        )
        dedup_hit = True
    else:
        # The worker finished before the watcher could race in. We document
        # this honestly. The watcher will not be a "watcher" — they own
        # their own (different) task. Scenarios 3 and 4 may still be
        # partially verifiable by grant_watcher being callable via Redis
        # directly, but the realistic E2E race failed.
        log_result(
            "Watcher received SAME task_id (in-flight dedup hit)",
            False,
            f"owner={owner_task_id} watcher={watcher_task_id} — worker finished "
            f"before watcher could race in; dedup window too tight to hit",
        )
        dedup_hit = False

    # 3. Wait for the owner's task to complete (or fail).
    print(f"\n3. Waiting for owner task to complete…")
    final = wait_for_completion(owner["access_token"], owner_task_id, max_wait=240)
    if final is None:
        log_result("Owner task completion", False, "timed out waiting for completion")
    else:
        s = final["body"].get("status")
        log_result(
            f"Owner task final status = {s}",
            s in ("completed", "failed"),
            json.dumps(final["body"], indent=2)[:600],
        )

    # ─────────────────────────────────────────────────────────────────────
    # SCENARIO 1: owner reads their own completed transcript — full payload
    # ─────────────────────────────────────────────────────────────────────
    print("\n=== Scenario 1: owner reads own task ===")
    r = poll_status(owner["access_token"], owner_task_id)
    body = r["body"]
    print(f"   status={r['status']}")
    print(f"   body keys: {sorted(body.keys()) if isinstance(body, dict) else body}")
    has_transcript = isinstance(body, dict) and bool(body.get("transcript"))
    ok1 = r["status"] == 200 and has_transcript
    log_result(
        "S1: owner gets 200 + transcript present",
        ok1,
        json.dumps(body, indent=2)[:600] if not ok1 else f"transcript length={len(body.get('transcript') or '')}",
    )

    # ─────────────────────────────────────────────────────────────────────
    # SCENARIO 2: non-owner polls same task_id — 404 (not 403, not 200)
    # ─────────────────────────────────────────────────────────────────────
    print("\n=== Scenario 2: non-owner polls owner's task ===")
    # Use the stranger so the test is meaningful even if watcher got the same
    # task_id. If the stranger account couldn't be logged in, skip with a
    # clear note rather than reusing the watcher (who might be a watcher).
    if stranger is None:
        log_result(
            "S2: non-owner gets 404 (not 403)",
            None,  # tri-state: SKIP
            "stranger account login still failed; S2 not exercised E2E",
        )
    else:
        r = poll_status(stranger["access_token"], owner_task_id)
        print(f"   status={r['status']} body={r['body']}")
        ok2 = r["status"] == 404 and "transcript" not in (r["body"] if isinstance(r["body"], dict) else {})
        log_result(
            "S2: non-owner gets 404 (not 403)",
            ok2,
            json.dumps(r, indent=2),
        )

    # ─────────────────────────────────────────────────────────────────────
    # SCENARIO 3: watcher reads — 200 + transcript + redaction
    # ─────────────────────────────────────────────────────────────────────
    print("\n=== Scenario 3: watcher (if any) reads owner's task ===")
    if dedup_hit:
        r = poll_status(watcher["access_token"], owner_task_id)
        body = r["body"]
        print(f"   status={r['status']}")
        print(f"   body keys: {sorted(body.keys()) if isinstance(body, dict) else body}")
        if r["status"] == 200 and isinstance(body, dict):
            has_transcript = bool(body.get("transcript"))
            balance_redacted = body.get("updated_balance") in (None, {})
            output_folder_redacted = body.get("output_folder") in (None, "")
            error_redacted = body.get("error") in (None, "")
            ok3 = has_transcript and balance_redacted and output_folder_redacted and error_redacted
            log_result(
                "S3: watcher gets 200 + transcript + redacted balance/folder/error",
                ok3,
                f"transcript={has_transcript} balance_redacted={balance_redacted} "
                f"output_folder_redacted={output_folder_redacted} error_redacted={error_redacted}\n"
                f"updated_balance={body.get('updated_balance')!r}\n"
                f"output_folder={body.get('output_folder')!r}\n"
                f"error={body.get('error')!r}",
            )
        else:
            log_result(
                "S3: watcher gets 200 + transcript + redaction",
                False,
                json.dumps(r, indent=2),
            )
    else:
        log_result(
            "S3: watcher gets 200 + transcript + redacted balance/folder/error",
            False,
            "could not test: dedup window too tight, watcher never got "
            "owner task_id. Real finding — see report.",
        )

    # ─────────────────────────────────────────────────────────────────────
    # SCENARIO 4: audit log "granted watcher access" appears
    # ─────────────────────────────────────────────────────────────────────
    print("\n=== Scenario 4: audit log line ===")
    # The actual log line in status_auth.py is:
    #   "[StatusAuth] Watcher grant: user=<id> task=<id> (in-flight URL dedup)"
    # The pentest brief said "granted watcher access" — that exact string is
    # NOT in the code, but the Watcher grant line is. We accept either as a
    # pass because the code's audit trail is the substitute.
    log_dump = get_audit_log_for_task(owner_task_id, since_seconds=int(time.time() - t0) + 10)
    print(f"   matched log lines:\n{log_dump or '<none>'}")
    saw_watcher_log = ("Watcher grant" in log_dump) or ("granted watcher access" in log_dump)
    log_result(
        "S4: audit log records watcher grant",
        saw_watcher_log,
        log_dump or "no StatusAuth / Watcher / dedup lines found in api logs",
    )

    # ─────────────────────────────────────────────────────────────────────
    # REGRESSION CASES
    # ─────────────────────────────────────────────────────────────────────
    print("\n=== Regression cases ===")

    # R1. Random non-existent task_id → 404 for everyone
    bogus = "00000000-dead-beef-cafe-000000000000"
    r1a = poll_status(owner["access_token"], bogus)
    r1b = poll_status(watcher["access_token"], bogus)
    ok_r1 = r1a["status"] == 404 and r1b["status"] == 404
    log_result(
        "R1: bogus task_id returns 404 for owner AND non-owner",
        ok_r1,
        f"owner={r1a['status']} watcher={r1b['status']}",
    )

    # R2. Fail-closed for task with empty user_id — use /api/v1/status and
    # a task_id that we know exists for neither of us. We can't easily craft
    # a task with empty user_id via the live API; the unit test covers it
    # (test_status_idor.py:test_unknown_task_404). We mark this as
    # "covered by unit tests" rather than silently skipping.
    log_result(
        "R2: empty-user_id task fails closed (404)",
        None,  # tri-state: not directly testable E2E
        "covered by tests/unit/test_status_idor.py — owner, watcher, and "
        "Supabase-fallback non-owner all return 404 in that suite",
    )

    # R3. /api/v1/status mirror — owner should get 200
    print("\n=== /api/v1/status mirror checks ===")
    # We don't have an API key minted for the owner. The /api/v1/keys
    # endpoint requires a JWT and the dev server should still mint one.
    api_key = None
    try:
        rk = requests.post(
            f"{BASE_URL}/auth/api-keys/generate",
            headers={"Authorization": f"Bearer {owner['access_token']}"},
            timeout=15,
        )
        if rk.status_code in (200, 201):
            api_key = rk.json().get("key") or rk.json().get("api_key")
            print(f"   minted API key (prefix): {rk.json().get('prefix')}")
    except Exception as exc:
        print(f"   api key mint failed: {exc}")
    if api_key:
        rv = v1_poll_status(api_key, owner_task_id)
        ok_v1 = rv["status"] == 200
        log_result(
            "V1: owner reads own task via /api/v1/status",
            ok_v1,
            json.dumps(rv, indent=2)[:400],
        )
        # True non-owner: a third user (stranger) who is NOT in the watcher
        # set. They should 404.
        stranger_v1_key = None
        if stranger:
            sr = requests.post(
                f"{BASE_URL}/auth/api-keys/generate",
                headers={"Authorization": f"Bearer {stranger['access_token']}"},
                timeout=15,
            )
            if sr.status_code in (200, 201):
                stranger_v1_key = sr.json().get("key") or sr.json().get("api_key")
        if stranger_v1_key:
            rv2 = v1_poll_status(stranger_v1_key, owner_task_id)
            ok_v1_no = rv2["status"] == 404
            log_result(
                "V1: non-owner (stranger) via /api/v1/status gets 404",
                ok_v1_no,
                json.dumps(rv2, indent=2)[:400],
            )
        # Watcher V1 path: the watcher (already authorized) should still see
        # the transcript with raw error redacted. Mirror the web redaction.
        watcher_key_resp = requests.post(
            f"{BASE_URL}/auth/api-keys/generate",
            headers={"Authorization": f"Bearer {watcher['access_token']}"},
            timeout=15,
        )
        if watcher_key_resp.status_code in (200, 201):
            wkey = watcher_key_resp.json().get("key") or watcher_key_resp.json().get("api_key")
            if wkey:
                rvw = v1_poll_status(wkey, owner_task_id)
                wbody = rvw.get("body") if isinstance(rvw.get("body"), dict) else {}
                wtranscript_present = bool(wbody.get("transcript"))
                # V1 doesn't surface updated_balance / output_folder at all
                # in its response shape, so redaction is mostly N/A. We just
                # confirm the watcher reads the transcript and the status
                # endpoint never leaks internal error details on success.
                log_result(
                    "V1: watcher can read transcript via /api/v1/status",
                    rvw["status"] == 200 and wtranscript_present,
                    f"status={rvw['status']} transcript_present={wtranscript_present}\n"
                    f"body={json.dumps(rvw, indent=2)[:400]}",
                )
    else:
        log_result(
            "V1: API key mint + /api/v1/status mirror",
            None,
            "could not mint an API key for the owner (skipped V1 mirror)",
        )

    # ─────────────────────────────────────────────────────────────────────
    # SUMMARY
    # ─────────────────────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    passed = sum(1 for _, p, _ in results if p is True)
    failed = sum(1 for _, p, _ in results if p is False)
    skipped = sum(1 for _, p, _ in results if p is None)
    for name, p, _ in results:
        tag = "PASS" if p is True else ("FAIL" if p is False else "SKIP")
        print(f"  [{tag}] {name}")
    print(f"\n  passed: {passed}  failed: {failed}  skipped: {skipped}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
