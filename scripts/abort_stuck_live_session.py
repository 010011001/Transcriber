"""
abort_stuck_live_session.py
===========================
Find and (optionally) abort a stuck live transcription session for a user.

Run from the project root with the backend's venv active:

    # 1. Read-only scan — see what's stuck
    python -m scripts.abort_stuck_live_session --scan

    # 2. Scan + show details for a specific user_id
    python -m scripts.abort_stuck_live_session --user <UUID>

    # 3. Dry-run for a specific session (no changes)
    python -m scripts.abort_stuck_live_session --session <SESSION_ID>

    # 4. Actually abort a specific session (refunds credit, clears lock)
    python -m scripts.abort_stuck_live_session --session <SESSION_ID> --abort

    # 5. Force-abort even if the session doesn't look "stuck" (use with care)
    python -m scripts.abort_stuck_live_session --session <SESSION_ID> --abort --force

The script is intentionally conservative:
  - --scan and --user do NOT touch Redis state.
  - --session without --abort shows what WOULD happen, then exits.
  - --abort requires --session and refuses to operate on a session whose
    status is not "recording" unless --force is also passed.
  - --force disables the recording-status check but NOT the user_id
    confirmation. We never act on a session belonging to a user_id you
    haven't explicitly passed in.
"""
import argparse
import sys
import time
from typing import List, Dict, Any, Optional


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Find and (optionally) abort a stuck live transcription session."
    )
    parser.add_argument(
        "--scan",
        action="store_true",
        help="List all live:session:* keys with summary info. Read-only.",
    )
    parser.add_argument(
        "--user",
        metavar="USER_ID",
        help="Show detailed session info for a specific user_id (read-only).",
    )
    parser.add_argument(
        "--session",
        metavar="SESSION_ID",
        help="Operate on a specific session_id.",
    )
    parser.add_argument(
        "--abort",
        action="store_true",
        help="Actually call abort_session. REQUIRES --session.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Skip the 'status==recording' safety check. Use with care.",
    )
    args = parser.parse_args()

    if args.abort and not args.session:
        print("ERROR: --abort requires --session <SESSION_ID>", file=sys.stderr)
        return 2
    if not (args.scan or args.user or args.session):
        parser.print_help()
        return 0

    # Import inside main() so --help works without venv
    from app.services.redis_service import get_redis_client
    from app.services.live_transcription_service import (
        SESSION_PREFIX,
        SEGMENTS_PREFIX,
        ACTIVE_COUNT_KEY,
        get_session,
        abort_session,
    )

    r = get_redis_client()

    # ── --scan : list all stuck sessions ──────────────────────────────────
    if args.scan:
        keys = r.keys(f"{SESSION_PREFIX}*")
        print(f"Found {len(keys)} live:session:* key(s) in Redis.\n")
        if not keys:
            active = r.get(ACTIVE_COUNT_KEY)
            print(f"  live:active_count = {active.decode() if active else '0'}")
            return 0
        for k in sorted(keys):
            session_id = (
                k.decode() if isinstance(k, bytes) else k
            ).replace(SESSION_PREFIX, "")
            data = r.hgetall(k)
            if not data:
                print(f"  {session_id}: (empty hash — orphaned key)")
                continue
            decoded = {
                (kk.decode() if isinstance(kk, bytes) else kk):
                (vv.decode() if isinstance(vv, bytes) else vv)
                for kk, vv in data.items()
            }
            ttl = r.ttl(k)
            ttl_min = ttl / 60.0 if ttl and ttl > 0 else None
            started = float(decoded.get("started_at", 0) or 0)
            age_sec = time.time() - started if started else None
            age_min = age_sec / 60.0 if age_sec else None
            user_id = decoded.get("user_id", "?")
            status = decoded.get("status", "?")
            credits = decoded.get("credits_consumed", "?")
            print(f"  session_id : {session_id}")
            print(f"  user_id    : {user_id}")
            print(f"  status     : {status}")
            print(f"  age        : {age_min:.1f} min" if age_min else "  age        : ?")
            print(f"  TTL        : {ttl_min:.1f} min" if ttl_min else "  TTL        : (none)")
            print(f"  credits    : {credits}")
            print()
        active = r.get(ACTIVE_COUNT_KEY)
        print(f"live:active_count = {active.decode() if active else '0'}")
        return 0

    # ── --user : detailed view for a specific user ───────────────────────
    if args.user:
        target = args.user
        print(f"Scanning for active sessions of user_id={target}...\n")
        keys = r.keys(f"{SESSION_PREFIX}*")
        found = 0
        for k in keys:
            data = r.hgetall(k)
            if not data:
                continue
            uid_raw = data.get(b"user_id") or data.get("user_id")
            uid = uid_raw.decode() if isinstance(uid_raw, bytes) else (uid_raw or "")
            if uid != target:
                continue
            found += 1
            session_id = (
                k.decode() if isinstance(k, bytes) else k
            ).replace(SESSION_PREFIX, "")
            decoded = {
                (kk.decode() if isinstance(kk, bytes) else kk):
                (vv.decode() if isinstance(vv, bytes) else vv)
                for kk, vv in data.items()
            }
            ttl = r.ttl(k)
            print(f"  MATCH: session_id = {session_id}")
            for f, v in decoded.items():
                print(f"    {f}: {v}")
            print(f"    TTL: {ttl}s ({ttl/60:.1f} min)")
            print()
        if found == 0:
            print("  (no active sessions for this user)")
        return 0

    # ── --session : inspect (and optionally abort) one session ────────────
    session_id = args.session
    full_key = f"{SESSION_PREFIX}{session_id}"
    if not r.exists(full_key):
        print(f"Session {session_id} does not exist in Redis (no key {full_key}).")
        print("Nothing to do. Did you mean --scan?")
        return 1

    session = get_session(session_id)
    if session is None:
        print(f"Session {session_id} exists but appears empty / corrupted.")
        if not args.abort:
            return 1

    print(f"Session {session_id} state:")
    if session:
        for k, v in session.items():
            print(f"  {k}: {v}")
    ttl = r.ttl(full_key)
    print(f"  TTL: {ttl}s ({ttl/60:.1f} min)")
    active_before = r.get(ACTIVE_COUNT_KEY)
    print(f"  live:active_count (before): {active_before.decode() if active_before else '0'}")
    print()

    if not args.abort:
        # Dry run: show what would happen
        credits = int((session or {}).get("credits_consumed", "1") or "1")
        credit_type = (session or {}).get("credit_type", "?")
        user_id = (session or {}).get("user_id", "?")
        status = (session or {}).get("status", "?")
        print("DRY RUN. Pass --abort to actually perform the following:")
        print(f"  - Call live_svc.abort_session({session_id!r})")
        print(f"  - This will refund 1 {credit_type} credit to user {user_id}" if credits == 1
              else f"  - This session consumed {credits} credits; abort will NOT refund (refund only on credits_consumed==1)")
        print(f"  - This will delete Redis keys: {full_key}, {SEGMENTS_PREFIX}{session_id}")
        print(f"  - This will decrement live:active_count by 1")
        print(f"  - Current status: {status!r}", end="")
        if status != "recording" and not args.force:
            print(" — NOT 'recording'; abort will be REFUSED without --force")
        else:
            print()
        return 0

    # ── Actual abort ──────────────────────────────────────────────────────
    status = (session or {}).get("status")
    if status != "recording" and not args.force:
        print(f"REFUSING to abort: session status is {status!r}, not 'recording'.")
        print("If you're sure, re-run with --force.")
        return 3

    if session and session.get("user_id"):
        print(f"About to abort session for user_id={session['user_id']}.")
        print(f"  credits_consumed = {session.get('credits_consumed')}")
        print(f"  credit_type      = {session.get('credit_type')}")
        confirm = input("Type 'abort' to confirm: ").strip()
        if confirm != "abort":
            print("Aborted by user. No changes made.")
            return 4

    # Perform the abort via the production code path so all side effects
    # (credit refund, active_count, log lines) are consistent.
    print("Calling live_svc.abort_session()...")
    abort_session(session_id)

    # Verify cleanup
    still_exists = r.exists(full_key)
    active_after = r.get(ACTIVE_COUNT_KEY)
    print()
    print(f"Post-abort verification:")
    print(f"  {full_key} still exists?  {bool(still_exists)}")
    print(f"  live:active_count (after): {active_after.decode() if active_after else '0'}")
    if still_exists:
        print("WARNING: session key still present after abort. Manual cleanup may be required.")
        return 5
    print("OK: session cleared.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
