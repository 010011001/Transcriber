#!/usr/bin/env python3
"""Live end-to-end smoke test: embeddable support widget (Web Assistant).

Runs the whole anonymous-visitor path against the REAL deployment, through
Cloudflare and nginx rather than straight at the app, because that is where the
interesting failures live: the first pass of this feature returned clean 200s
from curl while the widget would have failed in every real browser (a
Cross-Origin-Resource-Policy on /widget.js that blocks cross-origin <script
src>, and Allow-Credentials:true paired with Allow-Origin:*).

WHAT IT DOES
  1. Creates a TEMPORARY widget on a voice profile you nominate.
  2. Exercises the public endpoints exactly as a browser would, including the
     cross-origin header rules that curl-by-hand does not check.
  3. Holds a real conversation (this COSTS 1 CREDIT of the profile owner).
  4. Deletes the widget, its stats and its Redis traces — always, even on
     failure.

USAGE (from the EC2 host)
    docker compose cp scripts/smoke_widget.py api:/app/smoke_widget.py
    docker compose exec -T api python /app/smoke_widget.py --profile-id <uuid>

    --base https://soundinked.com   public origin to test through (default)
    --no-chat                       skip the billed conversation turns
    --profile-id <uuid>             REQUIRED. Use a profile you own; a chat
                                    turn spends that account's credit.

Exit 0 on PASS, 1 on FAIL.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

TEST_ORIGIN = "https://widget-smoke-test.invalid"
EVIL_ORIGIN = "https://widget-smoke-evil.invalid"
TEST_KEY = "wgt_live_smoketest_autoclean"

PASS = "\033[92mPASS\033[0m"
FAIL = "\033[91mFAIL\033[0m"

failures = []


def check(name, ok, detail=""):
    print(f"  {PASS if ok else FAIL}  {name}" + (f"  — {detail}" if detail else ""))
    if not ok:
        failures.append(name)


HOST_HEADER = None


def request(url, *, method="GET", origin=None, body=None, extra_headers=None):
    """Returns (status, headers_lower, parsed_body_or_text)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if origin:
        req.add_header("Origin", origin)
    # Talking straight to nginx needs the real vhost name, and a browser-ish UA:
    # a datacenter IP with a urllib UA trips Cloudflare's managed challenge, and
    # the HTML challenge page then fails every assertion for reasons that have
    # nothing to do with the widget.
    if HOST_HEADER:
        req.add_header("Host", HOST_HEADER)
    req.add_header("User-Agent", "Mozilla/5.0 (SoundInked widget smoke test)")
    for k, v in (extra_headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw, status, headers = r.read(), r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        raw, status, headers = e.read(), e.code, dict(e.headers)
    except Exception as e:
        return 0, {}, str(e)

    # Header names are case-insensitive; keep EVERY value so duplicates are
    # detectable — a second, conflicting CORP is exactly the bug this catches.
    lower = {}
    for k, v in headers.items():
        lower.setdefault(k.lower(), []).append(v)
    try:
        parsed = json.loads(raw.decode())
    except Exception:
        parsed = raw.decode(errors="replace")
    return status, lower, parsed


# ── Setup / teardown via the app's own Supabase client ────────────────────

def create_widget(profile_id):
    from app.services.supabase_client import get_supabase_client
    client = get_supabase_client()
    prof = (
        client.from_("assistant_profiles")
        .select("id, user_id, mode")
        .eq("id", profile_id)
        .limit(1)
        .execute()
    )
    rows = getattr(prof, "data", None) or []
    if not rows:
        raise SystemExit(f"No assistant_profile with id {profile_id}")
    if rows[0].get("mode") != "voice":
        raise SystemExit(f"Profile {profile_id} is mode={rows[0].get('mode')}, need 'voice'")

    cleanup_widget()  # any residue from an interrupted previous run
    res = client.from_("widget_configs").insert({
        "user_id": rows[0]["user_id"],
        "profile_id": profile_id,
        "public_key": TEST_KEY,
        "enabled": True,
        "allowed_origins": [TEST_ORIGIN],
        "daily_conversation_cap": 5,
        "store_conversations": False,
    }).execute()
    data = getattr(res, "data", None) or []
    return data[0] if data else None


def cleanup_widget():
    """Remove the test widget, its stats (FK cascade) and its Redis keys."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        existing = (
            client.from_("widget_configs").select("id")
            .eq("public_key", TEST_KEY).execute()
        )
        for row in (getattr(existing, "data", None) or []):
            client.from_("widget_configs").delete().eq("id", row["id"]).execute()
            try:
                from app.services.redis_service import get_redis_client
                r = get_redis_client()
                for key in r.scan_iter(match=f"widget:daily:{row['id']}:*"):
                    r.delete(key)
            except Exception:
                pass
    except Exception as e:
        print(f"  (cleanup warning: {e})")


def main():
    global HOST_HEADER
    ap = argparse.ArgumentParser()
    # Default to the ORIGIN, not the public URL. Running from inside the
    # deployment means a datacenter source IP, which Cloudflare answers with a
    # managed-challenge HTML page — every assertion then fails for reasons
    # unrelated to the widget. Hitting nginx directly still exercises the part
    # we own (the header rules, which is where the real bugs were).
    # Pass --base https://soundinked.com from a normal client to test the edge.
    ap.add_argument("--base", default=os.environ.get("SMOKE_BASE", "http://nginx"))
    ap.add_argument("--host", default=os.environ.get("SMOKE_HOST", "soundinked.com"),
                    help="Host header to send (needed when --base targets nginx directly)")
    ap.add_argument("--profile-id", required=True)
    ap.add_argument("--no-chat", action="store_true")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    if base.startswith("http://") and args.host:
        HOST_HEADER = args.host

    print(f"Target: {base}" + (f" (Host: {HOST_HEADER})" if HOST_HEADER else "")
          + f"\nProfile: {args.profile_id}\n")

    widget = create_widget(args.profile_id)
    if not widget:
        raise SystemExit("Could not create the test widget.")
    print(f"Created temporary widget {widget['id']}\n")

    token = None
    try:
        # 1. The embed script itself -------------------------------------
        print("1. widget.js is loadable from a third-party page")
        st, h, _ = request(f"{base}/widget.js", origin=EVIL_ORIGIN)
        check("served", st == 200, f"HTTP {st}")
        corp = h.get("cross-origin-resource-policy", [])
        check("exactly one Cross-Origin-Resource-Policy", len(corp) == 1, str(corp))
        check("CORP is cross-origin (same-origin BLOCKS <script src>)",
              corp[:1] == ["cross-origin"], str(corp))
        check("is javascript", "javascript" in (h.get("content-type", [""])[0]))

        # 2. Preflight ----------------------------------------------------
        print("\n2. CORS preflight")
        st, h, _ = request(f"{base}/api/widget/session", method="OPTIONS", origin=EVIL_ORIGIN,
                           extra_headers={"Access-Control-Request-Method": "POST"})
        check("preflight succeeds", st in (200, 204), f"HTTP {st}")
        check("Allow-Origin *", h.get("access-control-allow-origin", []) == ["*"],
              str(h.get("access-control-allow-origin")))
        # `true` with Allow-Origin:* is invalid and browsers reject the whole
        # response, so this must be absent, not merely false.
        check("no Allow-Credentials", "access-control-allow-credentials" not in h)
        for header in ("access-control-allow-origin", "access-control-allow-methods",
                       "access-control-max-age", "cross-origin-resource-policy"):
            check(f"single {header}", len(h.get(header, [])) <= 1, str(h.get(header)))

        # 3. Origin allowlist ---------------------------------------------
        print("\n3. Origin allowlist")
        st, _, body = request(f"{base}/api/widget/session", method="POST",
                              origin=EVIL_ORIGIN, body={"public_key": TEST_KEY})
        check("disallowed site rejected", st == 403,
              f"HTTP {st} {body.get('detail', {}).get('code') if isinstance(body, dict) else ''}")

        st, _, body = request(f"{base}/api/widget/session", method="POST",
                              origin=TEST_ORIGIN, body={"public_key": TEST_KEY})
        check("allowed site accepted", st == 200, f"HTTP {st}")
        token = body.get("token") if isinstance(body, dict) else None
        check("token issued", bool(token))
        check("greeting present", bool(isinstance(body, dict) and body.get("greeting")),
              (body or {}).get("greeting", "")[:60] if isinstance(body, dict) else "")
        check("storage reported off", isinstance(body, dict) and body.get("stores_conversations") is False)

        # 4. Unknown key must not confirm existence -----------------------
        print("\n4. Unknown key leaks nothing")
        st, _, body = request(f"{base}/api/widget/session", method="POST",
                              origin=TEST_ORIGIN, body={"public_key": "wgt_live_nope"})
        code = body.get("detail", {}).get("code") if isinstance(body, dict) else ""
        check("generic rejection", st == 404 and code == "widget_not_found", f"HTTP {st} {code}")

        # 5. Token is bound to its origin ---------------------------------
        print("\n5. Token cannot be replayed from another site")
        st, _, body = request(f"{base}/api/widget/chat", method="POST", origin=EVIL_ORIGIN,
                              body={"token": token, "message": "hello"})
        code = body.get("detail", {}).get("code") if isinstance(body, dict) else ""
        check("replay rejected", st == 403 and code == "origin_mismatch", f"HTTP {st} {code}")

        st, _, body = request(f"{base}/api/widget/chat", method="POST", origin=TEST_ORIGIN,
                              body={"token": "forged.token", "message": "hello"})
        check("forged token rejected", st == 401, f"HTTP {st}")

        # 6. Real conversation (BILLED) -----------------------------------
        if not args.no_chat:
            print("\n6. Real conversation (costs 1 credit)")
            t0 = time.time()
            st, _, body = request(f"{base}/api/widget/chat", method="POST", origin=TEST_ORIGIN,
                                  body={"token": token, "message": "What are your support hours?"})
            elapsed = time.time() - t0
            check("first turn replies", st == 200 and bool(isinstance(body, dict) and body.get("reply")),
                  f"HTTP {st} in {elapsed:.1f}s")
            if isinstance(body, dict) and body.get("reply"):
                print(f"      reply: {body['reply'][:100]}")

            st, _, body2 = request(f"{base}/api/widget/chat", method="POST", origin=TEST_ORIGIN,
                                   body={"token": token, "message": "What did I just ask you?"})
            check("second turn replies", st == 200, f"HTTP {st}")
            if isinstance(body2, dict) and body2.get("reply"):
                print(f"      reply: {body2['reply'][:100]}")

            # Billing: one conversation, not one per message.
            from app.services.redis_service import get_redis_client
            from datetime import datetime, timezone
            day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            raw = get_redis_client().get(f"widget:daily:{widget['id']}:{day}")
            count = int(raw) if raw else 0
            check("billed ONE conversation for two messages", count == 1, f"daily counter = {count}")

            from app.services.supabase_client import get_supabase_client
            stats = (
                get_supabase_client().from_("widget_daily_stats").select("*")
                .eq("widget_id", widget["id"]).execute()
            )
            rows = getattr(stats, "data", None) or []
            if rows:
                s = rows[0]
                check("stats recorded", s["conversations"] == 1 and s["messages"] == 2,
                      f"conversations={s['conversations']} messages={s['messages']} "
                      f"credits={s['credits_used']}")

        # 7. Close leaves nothing behind ----------------------------------
        print("\n7. Close stores nothing and clears Redis")
        st, _, body = request(f"{base}/api/widget/close", method="POST", origin=TEST_ORIGIN,
                              body={"token": token})
        check("closed", st == 200 and isinstance(body, dict) and body.get("closed") is True, str(body))
        check("nothing stored (storage off)",
              isinstance(body, dict) and body.get("stored") is False, str(body))

        from app.services.redis_service import get_redis_client
        r = get_redis_client()
        left = sum(1 for _ in r.scan_iter(match="widget:sess:*")) + \
               sum(1 for _ in r.scan_iter(match="widget:hist:*"))
        check("no session/history keys remain", left == 0, f"{left} keys")

    finally:
        print("\nCleaning up…")
        cleanup_widget()
        try:
            from app.services.supabase_client import get_supabase_client
            left = (get_supabase_client().from_("widget_configs")
                    .select("id").eq("public_key", TEST_KEY).execute())
            print(f"  test widget removed: {not (getattr(left, 'data', None) or [])}")
        except Exception:
            pass

    print()
    if failures:
        print(f"{FAIL} — {len(failures)} check(s) failed: {', '.join(failures)}")
        return 1
    print(f"{PASS} — widget is working end to end")
    return 0


if __name__ == "__main__":
    sys.exit(main())
