#!/usr/bin/env python3
"""Cleanup stress-test accounts from Supabase.

Usage:
    python3 cleanup.py              # delete all test accounts
    python3 cleanup.py --dry-run    # preview only, no deletions
"""
import argparse
import os
import sys
from dotenv import load_dotenv
from supabase import create_client

ENV_PATH = "/mnt/external/Projects/Transcriber/.env"
TEST_PREFIX = "soundink_test_"


def main():
    parser = argparse.ArgumentParser(description="Cleanup stress-test accounts")
    parser.add_argument("--dry-run", action="store_true", help="Preview only, no deletions")
    args = parser.parse_args()

    load_dotenv(ENV_PATH)
    url = os.getenv("SUPABASE_URL")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

    if not url or not service_key:
        print("❌ SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY not found in .env")
        sys.exit(1)

    supabase = create_client(url, service_key)

    # ── Find test accounts in profiles table ──
    print(f"🔍 Searching for accounts with email prefix: {TEST_PREFIX}")
    try:
        result = supabase.from_("profiles").select("id, email").like("email", f"{TEST_PREFIX}%").execute()
        profiles = result.data or []
    except Exception as e:
        print(f"⚠️  Could not query profiles table: {e}")
        profiles = []

    # ── Also check auth.users via admin API ──
    auth_users = []
    try:
        page = 1
        per_page = 100
        while True:
            resp = supabase.auth.admin.list_users(page=page, per_page=per_page)
            # resp is a list of User objects
            users_page = resp if isinstance(resp, list) else (resp.users if hasattr(resp, 'users') else [])
            if not users_page:
                break
            for u in users_page:
                email = getattr(u, 'email', '') or ''
                uid = getattr(u, 'id', '') or ''
                if email.startswith(TEST_PREFIX):
                    auth_users.append({"id": uid, "email": email})
            if len(users_page) < per_page:
                break
            page += 1
    except Exception as e:
        print(f"⚠️  Could not list auth users: {e}")

    # ── Merge unique user IDs ──
    all_ids = {}
    for p in profiles:
        all_ids[p["id"]] = p.get("email", "unknown")
    for u in auth_users:
        all_ids[u["id"]] = u.get("email", "unknown")

    print(f"📋 Found {len(all_ids)} test account(s)")

    if not all_ids:
        print("✅ Nothing to clean up")
        return

    for uid, email in all_ids.items():
        print(f"  • {email} ({uid})")

    if args.dry_run:
        print("\n🏁 Dry run — no deletions performed")
        return

    # ── Delete ──
    deleted = 0
    failed = 0

    for uid, email in all_ids.items():
        try:
            # Delete profile row first
            try:
                supabase.from_("profiles").delete().eq("id", uid).execute()
            except Exception:
                pass  # May not exist

            # Delete from auth
            supabase.auth.admin.delete_user(uid)
            deleted += 1
            print(f"  ✅ Deleted: {email}")
        except Exception as e:
            failed += 1
            print(f"  ❌ Failed to delete {email}: {e}")

    print(f"\n🏁 Summary: {deleted} deleted, {failed} failed, {len(all_ids)} total found")


if __name__ == "__main__":
    main()
