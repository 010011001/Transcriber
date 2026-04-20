#!/usr/bin/env python3
"""Soundink Unified Stress Test Runner — orchestrates backend, frontend, and docker monitoring."""
import asyncio
import getpass
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

# ═══════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════
BASE_URL = "http://localhost:8002"
TESTS_DIR = Path(__file__).parent
VENV_PYTHON = TESTS_DIR / "venv" / "bin" / "python3"
ENV_PATH = "/mnt/external/Projects/Transcriber/.env"
DOCKER_STATS_FILE = TESTS_DIR / "docker_stats.jsonl"
STRESS_RESULTS = TESTS_DIR / "stress_results.json"
FRONTEND_RESULTS = TESTS_DIR / "frontend_results.json"
REPORT_FILE = TESTS_DIR / "stress_report.txt"


def ts():
    return datetime.now().strftime("%H:%M:%S")


# ═══════════════════════════════════════════════
# PRE-FLIGHT CHECKS
# ═══════════════════════════════════════════════

async def preflight_checks():
    """Run pre-flight checks and return True if all pass."""
    checks = []

    # 1. API health
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{BASE_URL}/health", timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    checks.append(("API health", True, "healthy"))
                else:
                    checks.append(("API health", False, f"HTTP {resp.status}"))
    except Exception as e:
        checks.append(("API health", False, str(e)))

    # 2. Frontend reachable
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(BASE_URL, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    checks.append(("Frontend reachable", True, "OK"))
                else:
                    checks.append(("Frontend reachable", False, f"HTTP {resp.status}"))
    except Exception as e:
        checks.append(("Frontend reachable", False, str(e)))

    # 3. Supabase env vars
    load_dotenv(ENV_PATH)
    supabase_url = os.getenv("SUPABASE_URL", "")
    supabase_key = os.getenv("SUPABASE_ANON_KEY", "")
    if supabase_url and supabase_key:
        checks.append(("Supabase env vars", True, "loaded"))
    else:
        missing = []
        if not supabase_url:
            missing.append("SUPABASE_URL")
        if not supabase_key:
            missing.append("SUPABASE_ANON_KEY")
        checks.append(("Supabase env vars", False, f"Missing: {', '.join(missing)}"))

    # 4. Audio files downloadable (HEAD request)
    audio_urls = [
        "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3",
    ]
    try:
        async with aiohttp.ClientSession() as session:
            async with session.head(audio_urls[0], timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status in (200, 301, 302):
                    checks.append(("Audio files reachable", True, "OK"))
                else:
                    checks.append(("Audio files reachable", False, f"HTTP {resp.status}"))
    except Exception as e:
        checks.append(("Audio files reachable", False, str(e)))

    # Print results
    all_passed = True
    for name, passed, detail in checks:
        icon = "✅" if passed else "❌"
        print(f"  {icon} {name}: {detail}")
        if not passed:
            all_passed = False

    if all_passed:
        print("\n✅ All pre-flight checks passed")
    else:
        print("\n❌ Some pre-flight checks failed")

    return all_passed


# ═══════════════════════════════════════════════
# DOCKER MONITOR
# ═══════════════════════════════════════════════

async def docker_monitor(stop_event):
    """Capture docker stats every 15s until stop_event is set."""
    with open(DOCKER_STATS_FILE, "w") as f:
        while not stop_event.is_set():
            try:
                result = subprocess.run(
                    ["docker", "stats", "--no-stream", "--format",
                     '{"name":"{{.Name}}","cpu":"{{.CPUPerc}}","mem":"{{.MemUsage}}","mem_pct":"{{.MemPerc}}"}'],
                    capture_output=True, text=True, timeout=15,
                )
                if result.returncode == 0:
                    snapshot = {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "containers": [],
                    }
                    for line in result.stdout.strip().split("\n"):
                        if line.strip():
                            try:
                                snapshot["containers"].append(json.loads(line))
                            except json.JSONDecodeError:
                                pass
                    f.write(json.dumps(snapshot) + "\n")
                    f.flush()

                    # Print summary
                    api_mem = "?"
                    worker_mems = []
                    redis_mem = "?"
                    for c in snapshot["containers"]:
                        name = c.get("name", "")
                        mem = c.get("mem", "")
                        if "api" in name:
                            api_mem = mem.split("/")[0].strip() if "/" in mem else mem
                        elif "worker" in name:
                            worker_mems.append(mem.split("/")[0].strip() if "/" in mem else mem)
                        elif "redis" in name:
                            redis_mem = mem.split("/")[0].strip() if "/" in mem else mem

                    print(f"[{ts()}] [MONITOR] API: {api_mem} | Workers avg: {', '.join(worker_mems[:3])}... | Redis: {redis_mem}")
            except Exception as e:
                print(f"[{ts()}] [MONITOR] Error: {e}")

            # Wait 15s but check stop_event every second
            for _ in range(15):
                if stop_event.is_set():
                    break
                await asyncio.sleep(1)


# ═══════════════════════════════════════════════
# SUBPROCESS LAUNCHER
# ═══════════════════════════════════════════════

async def run_subprocess(script_name, prefix, env_vars=None):
    """Run a Python script as async subprocess with prefixed output."""
    script_path = TESTS_DIR / script_name
    env = os.environ.copy()
    if env_vars:
        env.update(env_vars)

    proc = await asyncio.create_subprocess_exec(
        str(VENV_PYTHON), "-u", str(script_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env=env,
        cwd=str(TESTS_DIR),
    )

    while True:
        line = await proc.stdout.readline()
        if not line:
            break
        text = line.decode("utf-8", errors="replace").rstrip()
        print(f"[{prefix}] {text}")

    await proc.wait()
    return proc.returncode


# ═══════════════════════════════════════════════
# REPORT GENERATOR
# ═══════════════════════════════════════════════

def generate_report(total_duration):
    """Generate the unified stress test report."""
    lines = []
    lines.append("━" * 50)
    lines.append("        SOUNDINK STRESS TEST REPORT")
    lines.append("━" * 50)
    lines.append("")
    lines.append(f"TEST DURATION: {total_duration:.0f}s total")
    lines.append("")

    # ── Backend Results ──
    backend = {}
    if STRESS_RESULTS.exists():
        try:
            backend = json.loads(STRESS_RESULTS.read_text())
        except Exception:
            pass

    lines.append("BACKEND RESULTS")
    lines.append("───────────────")

    # Account creation
    creation = backend.get("phases", {}).get("account_creation", [])
    created = sum(1 for r in creation if r.get("status") == "success")
    failed_c = sum(1 for r in creation if r.get("status") != "success")
    avg_ms = 0
    times = [r["elapsed_ms"] for r in creation if r.get("elapsed_ms")]
    if times:
        avg_ms = sum(times) / len(times)
    lines.append(f"Account Creation:")
    lines.append(f"  ✅ Created: {created}/20 | ❌ Failed: {failed_c}")
    lines.append(f"  Avg creation time: {avg_ms:.0f}ms")
    lines.append("")

    # Transcription
    transcription = backend.get("phases", {}).get("transcription", [])
    url_jobs = [r for r in transcription if r.get("job_type") == "url"]
    file_jobs = [r for r in transcription if r.get("job_type") == "file"]

    for label, jobs in [("Transcription — URL Based", url_jobs), ("Transcription — File Upload", file_jobs)]:
        completed = [r for r in jobs if r.get("status") == "completed"]
        failed = [r for r in jobs if r.get("status") == "failed"]
        timeout = [r for r in jobs if r.get("status") == "timeout"]
        durations = [r["duration_seconds"] for r in completed if r.get("duration_seconds")]

        lines.append(f"{label} ({len(jobs)} jobs):")
        lines.append(f"  ✅ Completed: {len(completed)} | ❌ Failed: {len(failed)} | ⏱ Timed out: {len(timeout)}")
        if durations:
            lines.append(f"  Avg: {sum(durations)/len(durations):.0f}s | Min: {min(durations):.0f}s | Max: {max(durations):.0f}s")

        # Error breakdown
        err_types = {}
        for r in failed + timeout:
            err = r.get("error", "unknown")[:80]
            err_types[err] = err_types.get(err, 0) + 1
        if err_types:
            lines.append(f"  Errors: {json.dumps(err_types)}")
        lines.append("")

    # Summarization
    summarization = backend.get("phases", {}).get("summarization", [])
    s_success = [r for r in summarization if r.get("status") == "success"]
    s_failed = [r for r in summarization if r.get("status") != "success"]
    s_times = [r["duration_ms"] for r in s_success if r.get("duration_ms")]

    lines.append(f"Summarization ({len(summarization)} jobs — completed transcriptions only):")
    lines.append(f"  ✅ Successful: {len(s_success)} | ❌ Failed: {len(s_failed)}")
    if s_times:
        lines.append(f"  Avg: {sum(s_times)/len(s_times):.0f}ms | Min: {min(s_times):.0f}ms | Max: {max(s_times):.0f}ms")
    lines.append("")

    # ── Frontend Results ──
    lines.append("FRONTEND RESULTS")
    lines.append("────────────────")

    frontend = {}
    if FRONTEND_RESULTS.exists():
        try:
            frontend = json.loads(FRONTEND_RESULTS.read_text())
        except Exception:
            pass

    ctx_labels = {
        "user_flow": "Context 1 — User Flow",
        "file_upload": "Context 2 — File Upload",
        "admin_dashboard": "Context 3 — Admin Dashboard",
    }
    for key, label in ctx_labels.items():
        ctx = frontend.get("contexts", {}).get(key, {})
        steps = ctx.get("steps", [])
        passed = ctx.get("assertions_passed", 0)
        failed = ctx.get("assertions_failed", 0)
        shots = len(ctx.get("screenshots", []))
        errors = ctx.get("errors", [])

        status = "✅" if failed == 0 and not errors else "❌"
        lines.append(f"{status} {label}:")
        lines.append(f"  Steps completed: {len(steps)}")
        lines.append(f"  Assertions passed: {passed} | Failed: {failed}")
        lines.append(f"  Screenshots saved: {shots}")
        if errors:
            for e in errors[:3]:
                lines.append(f"  ⚠️  {e[:100]}")
        lines.append("")

    # ── Resource Usage ──
    lines.append("RESOURCE USAGE (peak during test)")
    lines.append("──────────────────────────────────")
    if DOCKER_STATS_FILE.exists():
        try:
            snapshots = [json.loads(l) for l in DOCKER_STATS_FILE.read_text().strip().split("\n") if l.strip()]
            api_peak = "N/A"
            worker_peak = "N/A"
            redis_peak = "N/A"
            for snap in snapshots:
                for c in snap.get("containers", []):
                    name = c.get("name", "")
                    mem = c.get("mem", "")
                    cpu = c.get("cpu", "")
                    if "api" in name:
                        api_peak = f"RAM {mem.split('/')[0].strip()} | CPU {cpu}" if "/" in mem else mem
                    elif "worker" in name:
                        worker_peak = f"RAM {mem.split('/')[0].strip()} | CPU {cpu}" if "/" in mem else mem
                    elif "redis" in name:
                        redis_peak = f"RAM {mem.split('/')[0].strip()} | CPU {cpu}" if "/" in mem else mem
            lines.append(f"  API container:     {api_peak}")
            lines.append(f"  Workers (last):    {worker_peak}")
            lines.append(f"  Redis:             {redis_peak}")
        except Exception as e:
            lines.append(f"  Error reading docker stats: {e}")
    else:
        lines.append("  No docker stats captured")
    lines.append("")

    # ── Failed Operations ──
    errors = backend.get("errors", [])
    if errors:
        lines.append("FAILED OPERATIONS DETAIL")
        lines.append("─────────────────────────")
        for err in errors[:20]:
            lines.append(f"  [{err.get('phase', '?')}] Account {err.get('index', err.get('account_index', '?'))}: {err.get('error', 'unknown')[:120]}")
        lines.append("")

    # ── Recommendations ──
    lines.append("RECOMMENDATIONS")
    lines.append("───────────────")
    recs = []
    if file_jobs:
        file_completed = [r for r in file_jobs if r.get("status") == "completed"]
        url_completed = [r for r in url_jobs if r.get("status") == "completed"]
        if file_completed and url_completed:
            file_avg = sum(r["duration_seconds"] for r in file_completed) / len(file_completed)
            url_avg = sum(r["duration_seconds"] for r in url_completed) / len(url_completed)
            if file_avg > url_avg * 2:
                recs.append("File uploads are 2x+ slower than URL transcriptions — consider chunking optimization")
    if sum(1 for r in transcription if r.get("status") == "timeout") > 2:
        recs.append("Multiple timeouts detected — consider adding more Celery workers")
    if sum(1 for r in transcription if r.get("status") == "failed") > 5:
        recs.append("High failure rate — check worker logs and Groq API key quotas")
    if not recs:
        recs.append("No critical bottlenecks detected")
    for r in recs:
        lines.append(f"  • {r}")

    lines.append("")
    lines.append("━" * 50)

    report = "\n".join(lines)
    REPORT_FILE.write_text(report)
    return report


# ═══════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════

async def main():
    # Parse args
    preflight_only = "--preflight-only" in sys.argv

    print("═" * 50)
    print("  SOUNDINK UNIFIED STRESS TEST")
    print("  Backend: 20 accounts | 8 concurrent workers")
    print("  Frontend: 3 browser contexts | Chromium")
    print("═" * 50)
    print()

    # Ask for admin panel password
    if not preflight_only:
        admin_password = os.environ.get("ADMIN_PANEL_PASSWORD") or getpass.getpass("Enter admin panel password (ADMIN_PASSWORD from .env): ")
    else:
        admin_password = ""

    # Pre-flight checks
    print("── Pre-flight Checks ──")
    passed = await preflight_checks()
    print()

    if preflight_only:
        print("Pre-flight only mode — exiting")
        return

    if not passed:
        confirm = input("Pre-flight checks had failures. Continue anyway? (yes/no): ")
        if confirm.lower() != "yes":
            print("Aborted.")
            return

    # Start test
    start_time = time.monotonic()
    stop_event = asyncio.Event()

    # Launch all three processes
    monitor_task = asyncio.create_task(docker_monitor(stop_event))

    backend_task = asyncio.create_task(
        run_subprocess("backend_stress.py", "BACKEND")
    )
    frontend_task = asyncio.create_task(
        run_subprocess("frontend_stress.py", "FRONTEND", {"ADMIN_PANEL_PASSWORD": admin_password})
    )

    # Wait for both to finish
    backend_rc, frontend_rc = await asyncio.gather(backend_task, frontend_task)

    # Stop monitor
    stop_event.set()
    await monitor_task

    total_duration = time.monotonic() - start_time

    print(f"\n[{ts()}] Both tests completed in {total_duration:.0f}s")
    print(f"  Backend exit code: {backend_rc}")
    print(f"  Frontend exit code: {frontend_rc}")

    # Generate report
    print(f"\n[{ts()}] Generating unified report...")
    report = generate_report(total_duration)
    print()
    print(report)

    # Cleanup prompt
    print()
    auto_cleanup = os.environ.get("AUTO_CLEANUP", "")
    if auto_cleanup:
        cleanup = auto_cleanup
    else:
        try:
            cleanup = input("Run cleanup now? (yes/no): ")
        except EOFError:
            cleanup = "no"
    if cleanup.lower() == "yes":
        subprocess.run([str(VENV_PYTHON), str(TESTS_DIR / "cleanup.py")], cwd=str(TESTS_DIR))
    else:
        print(f"Run cleanup manually: {VENV_PYTHON} {TESTS_DIR / 'cleanup.py'}")


if __name__ == "__main__":
    asyncio.run(main())
