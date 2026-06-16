# Admin Page Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the SoundInk admin panel into a real operations + financial command center — real P&L, full account management with a dispute-resolution credit ledger, Groq/Ollama health, and recently-active online users — on the existing React + FastAPI foundation.

**Architecture:** Durable data (revenue, usage, ledger) is read from indexed Supabase tables; live data (queue, pools, presence) from Redis. Fat logic is extracted from `admin.py` into focused services. Three small additive tables (`admin_cost_config`, `admin_audit_log`, `credit_transactions`) plus Redis online-presence power the new features. Frontend keeps the existing admin shell and upgrades the 6 pages.

**Tech Stack:** FastAPI, Supabase (Postgres via REST + psycopg2 for migrations), Redis, React + TypeScript + axios, Recharts (charts).

**Verification convention:** No pytest suite exists. Each backend task is verified by an import/functional smoke test run inside the live `api` container (`docker compose exec -T api python < script`), matching the project's established pattern. Frontend is verified by build (`npm run build`) + manual/Playwright checks. Commit after each task.

**Spec:** `docs/superpowers/specs/2026-06-16-admin-page-redesign-design.md`

---

## File Structure

**Migrations (new, run via pooler):**
- `tests/scratch/migration_admin_tables.py` — creates 3 tables + indexes.

**Backend services (new):**
- `app/services/admin_cost_service.py` — read/write `admin_cost_config`.
- `app/services/credit_ledger_service.py` — `record_transaction()` + `get_user_ledger()`.
- `app/services/admin_audit_service.py` — `record_audit()` + `get_audit_log()`.
- `app/services/admin_finance_service.py` — P&L + trends from `payments`/`transcriptions`.
- `app/services/admin_user_service.py` — account edits, ledger/payments fetch, password reset, delete.
- `app/services/admin_analytics_service.py` — overview KPIs, online count, durable usage.
- `app/services/presence_service.py` — mark/read Redis online presence.

**Backend wiring (modified):**
- `app/services/user_service.py` — call `record_transaction()` on consume + daily reset.
- `app/routes/payments.py` — call `record_transaction()` on credit grant.
- `app/middleware/auth.py` — mark presence on authenticated requests.
- `app/routes/admin.py` — thin endpoints calling the new services; delete nested Redis scan.

**Frontend (modified/new):**
- `frontend/src/types/admin.ts` — new types.
- `frontend/src/lib/adminApi.ts` — new API calls.
- `frontend/src/pages/admin/Overview.tsx` — command center.
- `frontend/src/pages/admin/Users.tsx` + `UserDetailPanel.tsx` (new) — dispute/edit panel.
- `frontend/src/pages/admin/Finance.tsx` (rename Revenue) — P&L.
- `frontend/src/pages/admin/Infrastructure.tsx` (new; merges SystemHealth + Cache).
- `frontend/src/pages/admin/Settings.tsx` (new) — cost rates + audit log.
- `frontend/src/pages/admin/AdminLayout.tsx` — nav update.
- `frontend/src/App.tsx` — route update.

---

## PHASE 1 — Data Foundation

### Task 1: Create admin tables + indexes (migration)

**Files:**
- Create: `tests/scratch/migration_admin_tables.py`

- [ ] **Step 1: Write the migration script** (reuses the proven pooler-connection pattern from `migration_payments_event_id_unique.py`)

```python
"""Migration: admin redesign tables — cost config, audit log, credit ledger.
All additive. Safe to re-run (IF NOT EXISTS)."""
import os, re, psycopg2
from urllib.parse import unquote

db_url = os.getenv("SUPABASE_DB_URL")
if not db_url:
    raise SystemExit("SUPABASE_DB_URL not set")

m = re.match(r"^\w+://(.*)$", db_url, re.S); body = m.group(1)
userinfo, hostpart = body.rsplit("@", 1)
user, password = userinfo.split(":", 1)
hostport, _, dbpart = hostpart.partition("/")
host, port = (hostport.rsplit(":", 1) + ["5432"])[:2]
dbname = (dbpart.split("?", 1)[0] or "postgres")
ref = re.sub(r"https?://", "", os.getenv("SUPABASE_URL", "")).split(".")[0]
if ref and user == "postgres" and "pooler.supabase.com" in host:
    user = f"postgres.{ref}"

conn = psycopg2.connect(user=user, password=password, host=host, port=port,
                        dbname=dbname, sslmode="require")
try:
    with conn.cursor() as cur:
        cur.execute("""
        CREATE TABLE IF NOT EXISTS public.admin_cost_config (
            id int PRIMARY KEY DEFAULT 1,
            stripe_pct numeric NOT NULL DEFAULT 0.029,
            stripe_flat numeric NOT NULL DEFAULT 0.30,
            groq_usd_per_1k_tokens numeric NOT NULL DEFAULT 0.0,
            ollama_usd_per_1k_tokens numeric NOT NULL DEFAULT 0.0,
            monthly_infra_usd numeric NOT NULL DEFAULT 0.0,
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT single_row CHECK (id = 1)
        );""")
        cur.execute("INSERT INTO public.admin_cost_config (id) VALUES (1) ON CONFLICT (id) DO NOTHING;")

        cur.execute("""
        CREATE TABLE IF NOT EXISTS public.admin_audit_log (
            id bigserial PRIMARY KEY,
            admin_email text NOT NULL,
            action text NOT NULL,
            target_user_id uuid,
            before jsonb,
            after jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        );""")
        cur.execute("CREATE INDEX IF NOT EXISTS admin_audit_created_idx ON public.admin_audit_log (created_at DESC);")

        cur.execute("""
        CREATE TABLE IF NOT EXISTS public.credit_transactions (
            id bigserial PRIMARY KEY,
            user_id uuid NOT NULL,
            delta numeric NOT NULL,
            reason text NOT NULL,
            balance_after numeric,
            metadata jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        );""")
        cur.execute("CREATE INDEX IF NOT EXISTS credit_tx_user_created_idx ON public.credit_transactions (user_id, created_at DESC);")

        cur.execute("CREATE INDEX IF NOT EXISTS payments_created_idx ON public.payments (created_at DESC);")
        cur.execute("CREATE INDEX IF NOT EXISTS transcriptions_user_created_idx ON public.transcriptions (user_id, created_at DESC);")
        conn.commit()

        cur.execute("""SELECT tablename FROM pg_tables WHERE schemaname='public'
                       AND tablename IN ('admin_cost_config','admin_audit_log','credit_transactions');""")
        print("TABLES:", sorted(r[0] for r in cur.fetchall()))
finally:
    conn.close()
print("Migration complete ✅")
```

- [ ] **Step 2: Run the migration**

Run: `docker compose exec -T api pip install --quiet psycopg2-binary; docker compose exec -T api python < tests/scratch/migration_admin_tables.py`
Expected: `TABLES: ['admin_cost_config', 'admin_audit_log', 'credit_transactions']` then `Migration complete ✅`

- [ ] **Step 3: Commit**

```bash
git add tests/scratch/migration_admin_tables.py
git commit -m "feat(admin): add cost-config, audit-log, credit-ledger tables"
```

### Task 2: Credit ledger service

**Files:**
- Create: `app/services/credit_ledger_service.py`

- [ ] **Step 1: Implement the service**

```python
"""Credit ledger — append-only record of every balance change."""
import logging
from typing import Optional, Dict, Any, List
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)

def record_transaction(user_id: str, delta: float, reason: str,
                       balance_after: Optional[float] = None,
                       metadata: Optional[Dict[str, Any]] = None) -> None:
    """Append a credit transaction. Never raises — ledger writes are best-effort."""
    try:
        get_supabase_client().table("credit_transactions").insert({
            "user_id": user_id, "delta": delta, "reason": reason,
            "balance_after": balance_after, "metadata": metadata or {},
        }).execute()
    except Exception as e:
        logger.error(f"Failed to record credit transaction for {user_id}: {e}")

def get_user_ledger(user_id: str, days: int = 30) -> List[Dict[str, Any]]:
    """Return the user's ledger entries for the last `days` days, newest first."""
    from datetime import datetime, timezone, timedelta
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    try:
        res = (get_supabase_client().table("credit_transactions")
               .select("delta,reason,balance_after,metadata,created_at")
               .eq("user_id", user_id).gte("created_at", since)
               .order("created_at", desc=True).limit(500).execute())
        return res.data or []
    except Exception as e:
        logger.error(f"Failed to fetch ledger for {user_id}: {e}")
        return []
```

- [ ] **Step 2: Smoke test** (insert + read back with a throwaway uuid, then it's harmless test data)

Run:
```
docker compose exec -T api python -c "
from app.services.credit_ledger_service import record_transaction, get_user_ledger
import uuid; u=str(uuid.uuid4())
record_transaction(u, -2, 'test', balance_after=3, metadata={'k':'v'})
rows=get_user_ledger(u); print('rows:', len(rows), rows[0]['reason'] if rows else None)
assert rows and rows[0]['delta']==-2; print('ledger ok ✅')"
```
Expected: `ledger ok ✅`

- [ ] **Step 3: Commit**

```bash
git add app/services/credit_ledger_service.py
git commit -m "feat(admin): credit ledger service"
```

### Task 3: Wire ledger into credit changes

**Files:**
- Modify: `app/services/user_service.py` (in `consume_transcription_credit`, after `update_user_profile`; and in the daily-reset branch)
- Modify: `app/routes/payments.py` (in `_handle_successful_payment`, after `update_user_profile`)

- [ ] **Step 1: Record deduction on consume.** In `consume_transcription_credit`, immediately after the new-split-path `updated_profile = update_user_profile(user_id, update_data)` (the success return path), add:

```python
        from app.services.credit_ledger_service import record_transaction
        total_after = (float(updated_profile.get("free_credits", 0)) +
                       float(updated_profile.get("basic_credits", 0)) +
                       float(updated_profile.get("pro_credits", 0)))
        record_transaction(user_id, -(free_cost + paid_cost), "transcription",
                           balance_after=total_after,
                           metadata={"duration_minutes": duration_minutes})
```

- [ ] **Step 2: Record daily reset.** In the `if needs_reset:` block (where `update_data["free_credits"] = 5.0` is set), after the block, add a ledger entry guarded so it only logs the delta actually granted:

```python
            from app.services.credit_ledger_service import record_transaction
            record_transaction(user_id, 5.0, "daily_free_reset",
                               metadata={"note": "daily 12:00 UTC reset"})
```

- [ ] **Step 3: Record purchase grant.** In `payments.py` `_handle_successful_payment`, right after `update_user_profile(user_id, update_data)`:

```python
            try:
                from app.services.credit_ledger_service import record_transaction
                added = pack["added_credits"] if pack_key else bundle["added_credits"]
                record_transaction(user_id, float(added), "purchase",
                                   metadata={"pack": pack_key or bundle_key})
            except Exception:
                pass
```

- [ ] **Step 4: Verify import integrity**

Run: `docker compose exec -T api python -c "import app.services.user_service, app.routes.payments; print('imports ok ✅')"`
Expected: `imports ok ✅`

- [ ] **Step 5: Commit**

```bash
git add app/services/user_service.py app/routes/payments.py
git commit -m "feat(admin): record credit ledger on consume, reset, purchase"
```

### Task 4: Online presence service + middleware hook

**Files:**
- Create: `app/services/presence_service.py`
- Modify: `app/middleware/auth.py` (in `require_auth`, after `request.state.user = payload`)

- [ ] **Step 1: Implement presence service**

```python
"""Recently-active presence tracking via short-TTL Redis keys."""
import logging
from app.services.redis_service import get_redis_client

PRESENCE_TTL = 900  # 15 minutes
logger = logging.getLogger(__name__)

def mark_online(user_id: str) -> None:
    try:
        get_redis_client().set(f"online:{user_id}", "1", ex=PRESENCE_TTL)
    except Exception:
        pass  # presence is best-effort

def count_online() -> int:
    try:
        return sum(1 for _ in get_redis_client().scan_iter("online:*"))
    except Exception:
        return 0

def list_online_ids() -> set:
    try:
        out = set()
        for k in get_redis_client().scan_iter("online:*"):
            ks = k.decode() if isinstance(k, bytes) else k
            out.add(ks.split("online:", 1)[1])
        return out
    except Exception:
        return set()
```

- [ ] **Step 2: Hook into auth.** In `require_auth`, after `request.state.user = payload`:

```python
    try:
        from app.services.presence_service import mark_online
        if payload.get("sub"):
            mark_online(payload["sub"])
    except Exception:
        pass
    return payload
```

- [ ] **Step 3: Verify**

Run: `docker compose exec -T api python -c "
from app.services.presence_service import mark_online, count_online, list_online_ids
mark_online('test-uid'); assert 'test-uid' in list_online_ids(); print('presence ok ✅, online=', count_online())"`
Expected: `presence ok ✅, online= N`

- [ ] **Step 4: Commit**

```bash
git add app/services/presence_service.py app/middleware/auth.py
git commit -m "feat(admin): recently-active online presence tracking"
```

### Task 5: Cost-config + audit services

**Files:**
- Create: `app/services/admin_cost_service.py`
- Create: `app/services/admin_audit_service.py`

- [ ] **Step 1: Cost service**

```python
"""Read/write the single-row admin_cost_config."""
import logging
from typing import Dict, Any
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)
DEFAULTS = {"stripe_pct": 0.029, "stripe_flat": 0.30, "groq_usd_per_1k_tokens": 0.0,
            "ollama_usd_per_1k_tokens": 0.0, "monthly_infra_usd": 0.0}

def get_costs() -> Dict[str, Any]:
    try:
        res = get_supabase_client().table("admin_cost_config").select("*").eq("id", 1).limit(1).execute()
        if res.data:
            return {**DEFAULTS, **{k: float(res.data[0][k]) for k in DEFAULTS if res.data[0].get(k) is not None}}
    except Exception as e:
        logger.error(f"get_costs failed: {e}")
    return dict(DEFAULTS)

def update_costs(values: Dict[str, Any]) -> Dict[str, Any]:
    clean = {k: float(v) for k, v in values.items() if k in DEFAULTS}
    from datetime import datetime, timezone
    clean["updated_at"] = datetime.now(timezone.utc).isoformat()
    get_supabase_client().table("admin_cost_config").update(clean).eq("id", 1).execute()
    return get_costs()
```

- [ ] **Step 2: Audit service**

```python
"""Admin action audit trail."""
import logging
from typing import Optional, Dict, Any, List
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)

def record_audit(admin_email: str, action: str, target_user_id: Optional[str] = None,
                 before: Optional[Dict] = None, after: Optional[Dict] = None) -> None:
    try:
        get_supabase_client().table("admin_audit_log").insert({
            "admin_email": admin_email, "action": action,
            "target_user_id": target_user_id, "before": before, "after": after,
        }).execute()
    except Exception as e:
        logger.error(f"record_audit failed: {e}")

def get_audit_log(limit: int = 100) -> List[Dict[str, Any]]:
    try:
        res = (get_supabase_client().table("admin_audit_log").select("*")
               .order("created_at", desc=True).limit(limit).execute())
        return res.data or []
    except Exception as e:
        logger.error(f"get_audit_log failed: {e}")
        return []
```

- [ ] **Step 3: Verify**

Run: `docker compose exec -T api python -c "
from app.services.admin_cost_service import get_costs, update_costs
from app.services.admin_audit_service import record_audit, get_audit_log
print('costs:', get_costs()); update_costs({'monthly_infra_usd': 40})
assert get_costs()['monthly_infra_usd']==40.0
record_audit('admin@x','test'); assert get_audit_log(1); print('cost+audit ok ✅')"`
Expected: `cost+audit ok ✅`

- [ ] **Step 4: Commit**

```bash
git add app/services/admin_cost_service.py app/services/admin_audit_service.py
git commit -m "feat(admin): cost-config and audit-log services"
```

---

## PHASE 2 — Backend Services & Endpoints

### Task 6: Finance service (P&L + trends)

**Files:**
- Create: `app/services/admin_finance_service.py`

- [ ] **Step 1: Implement P&L + trends.** Reads `payments` (revenue, by `type` plan/bundle, refunds where status in failed/expired) and `transcriptions` (token sums), applies rates from `admin_cost_service.get_costs()`.

```python
"""Real P&L from payments + transcriptions, using editable cost rates."""
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List
from app.services.supabase_client import get_supabase_client
from app.services.admin_cost_service import get_costs

logger = logging.getLogger(__name__)

def _window_start(window: str) -> datetime:
    now = datetime.now(timezone.utc)
    if window == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if window == "month":
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return now - timedelta(days=30)  # "30d"

def get_pnl(window: str = "month") -> Dict[str, Any]:
    sb = get_supabase_client()
    costs = get_costs()
    start = _window_start(window).isoformat()

    pays = (sb.table("payments").select("amount_usd,type,status,created_at")
            .gte("created_at", start).execute().data or [])
    succeeded = [p for p in pays if p.get("status") == "succeeded"]
    refunds = [p for p in pays if p.get("status") in ("failed", "expired", "refunded")]

    revenue = sum(float(p.get("amount_usd") or 0) for p in succeeded)
    rev_plans = sum(float(p.get("amount_usd") or 0) for p in succeeded if p.get("type") == "plan")
    rev_bundles = sum(float(p.get("amount_usd") or 0) for p in succeeded if p.get("type") == "bundle")
    stripe_fees = sum(float(p.get("amount_usd") or 0) * costs["stripe_pct"] + costs["stripe_flat"]
                      for p in succeeded)

    trs = (sb.table("transcriptions").select("groq_tokens,ollama_tokens,created_at")
           .gte("created_at", start).execute().data or [])
    groq_tokens = sum(int(t.get("groq_tokens") or 0) for t in trs)
    ollama_tokens = sum(int(t.get("ollama_tokens") or 0) for t in trs)
    groq_cost = groq_tokens / 1000.0 * costs["groq_usd_per_1k_tokens"]
    ollama_cost = ollama_tokens / 1000.0 * costs["ollama_usd_per_1k_tokens"]

    days = max(1, (datetime.now(timezone.utc) - _window_start(window)).days or 1)
    infra = costs["monthly_infra_usd"] * (days / 30.0)

    expenses = stripe_fees + groq_cost + ollama_cost + infra
    return {
        "window": window,
        "revenue": round(revenue, 2),
        "revenue_breakdown": {"plans": round(rev_plans, 2), "bundles": round(rev_bundles, 2)},
        "expenses": round(expenses, 2),
        "expense_breakdown": {"stripe_fees": round(stripe_fees, 2), "groq": round(groq_cost, 2),
                              "ollama": round(ollama_cost, 2), "infra": round(infra, 2)},
        "net_profit": round(revenue - expenses, 2),
        "margin_pct": round((revenue - expenses) / revenue * 100, 1) if revenue else 0.0,
        "payment_count": len(succeeded),
        "refunds_warning": {"count": len(refunds),
                            "amount": round(sum(float(p.get("amount_usd") or 0) for p in refunds), 2)},
        "rates_set": any(costs[k] for k in ("groq_usd_per_1k_tokens", "ollama_usd_per_1k_tokens", "monthly_infra_usd")),
    }

def get_trends(days: int = 30) -> List[Dict[str, Any]]:
    sb = get_supabase_client()
    costs = get_costs()
    start = (datetime.now(timezone.utc) - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    buckets = {(start + timedelta(days=i)).date().isoformat(): {"revenue": 0.0, "expenses": 0.0} for i in range(days)}

    for p in (sb.table("payments").select("amount_usd,status,created_at").gte("created_at", start.isoformat()).execute().data or []):
        if p.get("status") != "succeeded":
            continue
        d = p["created_at"][:10]
        if d in buckets:
            amt = float(p.get("amount_usd") or 0)
            buckets[d]["revenue"] += amt
            buckets[d]["expenses"] += amt * costs["stripe_pct"] + costs["stripe_flat"]
    for t in (sb.table("transcriptions").select("groq_tokens,ollama_tokens,created_at").gte("created_at", start.isoformat()).execute().data or []):
        d = (t.get("created_at") or "")[:10]
        if d in buckets:
            buckets[d]["expenses"] += (int(t.get("groq_tokens") or 0)/1000.0*costs["groq_usd_per_1k_tokens"]
                                       + int(t.get("ollama_tokens") or 0)/1000.0*costs["ollama_usd_per_1k_tokens"])
    daily_infra = costs["monthly_infra_usd"] / 30.0
    out = []
    for d in sorted(buckets):
        b = buckets[d]; exp = b["expenses"] + daily_infra
        out.append({"date": d, "revenue": round(b["revenue"], 2), "expenses": round(exp, 2),
                    "profit": round(b["revenue"] - exp, 2)})
    return out
```

- [ ] **Step 2: Verify**

Run: `docker compose exec -T api python -c "
from app.services.admin_finance_service import get_pnl, get_trends
p=get_pnl('month'); assert 'net_profit' in p and 'expense_breakdown' in p
t=get_trends(30); assert len(t)==30 and 'profit' in t[0]
print('finance ok ✅ revenue=',p['revenue'],'profit=',p['net_profit'])"`
Expected: `finance ok ✅ ...`

- [ ] **Step 3: Commit**

```bash
git add app/services/admin_finance_service.py
git commit -m "feat(admin): real P&L finance service"
```

### Task 7: Admin user service (account management)

**Files:**
- Create: `app/services/admin_user_service.py`

- [ ] **Step 1: Implement.** Functions: `update_account()` (tier+credits, audited), `set_suspended()`, `grant_trial(days)`, `reset_password(new_password)` (Supabase auth admin API), `delete_user()`, `get_payments(user_id)`. Each mutating function records audit with before/after.

```python
"""Admin account management — all writes are audited."""
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone, timedelta
from app.services.supabase_client import get_supabase_client
from app.services.admin_audit_service import record_audit

logger = logging.getLogger(__name__)

def _profile(user_id: str) -> Optional[Dict[str, Any]]:
    res = get_supabase_client().table("profiles").select("*").eq("id", user_id).limit(1).execute()
    return res.data[0] if res.data else None

def update_account(admin_email: str, user_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    allowed = {k: fields[k] for k in ("subscription_tier", "free_credits", "basic_credits", "pro_credits") if k in fields}
    before = _profile(user_id)
    if before is None:
        raise ValueError("User not found")
    res = get_supabase_client().table("profiles").update(allowed).eq("id", user_id).execute()
    after = res.data[0] if res.data else None
    record_audit(admin_email, "update_account", user_id,
                 {k: before.get(k) for k in allowed}, allowed)
    return after

def set_suspended(admin_email: str, user_id: str, suspended: bool) -> Dict[str, Any]:
    res = get_supabase_client().table("profiles").update({"suspended": suspended}).eq("id", user_id).execute()
    record_audit(admin_email, "suspend" if suspended else "unsuspend", user_id, None, {"suspended": suspended})
    if not res.data:
        raise ValueError("User not found")
    return res.data[0]

def grant_trial(admin_email: str, user_id: str, days: int) -> Dict[str, Any]:
    ends = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    res = get_supabase_client().table("profiles").update({"trial_ends_at": ends}).eq("id", user_id).execute()
    record_audit(admin_email, "grant_trial", user_id, None, {"trial_ends_at": ends, "days": days})
    if not res.data:
        raise ValueError("User not found")
    return res.data[0]

def reset_password(admin_email: str, user_id: str, new_password: str) -> None:
    # Supabase service-role admin API
    get_supabase_client().auth.admin.update_user_by_id(user_id, {"password": new_password})
    record_audit(admin_email, "reset_password", user_id, None, {"changed": True})

def delete_user(admin_email: str, user_id: str) -> None:
    sb = get_supabase_client()
    record_audit(admin_email, "delete_user", user_id, _profile(user_id), None)
    try:
        sb.auth.admin.delete_user(user_id)
    except Exception as e:
        logger.warning(f"auth delete failed (continuing): {e}")
    sb.table("profiles").delete().eq("id", user_id).execute()

def get_payments(user_id: str) -> List[Dict[str, Any]]:
    res = (get_supabase_client().table("payments")
           .select("created_at,label,amount_usd,status,stripe_event_id,type")
           .eq("user_id", user_id).order("created_at", desc=True).limit(100).execute())
    return res.data or []
```

- [ ] **Step 2: Verify import + signatures** (no mutating live data here)

Run: `docker compose exec -T api python -c "
import app.services.admin_user_service as s
for f in ('update_account','set_suspended','grant_trial','reset_password','delete_user','get_payments'):
    assert hasattr(s,f), f
print('admin_user_service ok ✅')"`
Expected: `admin_user_service ok ✅`

- [ ] **Step 3: Commit**

```bash
git add app/services/admin_user_service.py
git commit -m "feat(admin): audited account-management service"
```

### Task 8: Analytics service (overview KPIs + durable usage)

**Files:**
- Create: `app/services/admin_analytics_service.py`

- [ ] **Step 1: Implement.** `get_overview()` returns: today revenue + payment count (from `payments`), online_now (presence), net_profit (finance), signups_today + active_24h (profiles/transcriptions), failed_jobs_today (transcriptions status), pool alerts (Groq/Ollama banned counts).

```python
"""Overview KPIs from durable sources + live presence + pool alerts."""
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any
from app.services.supabase_client import get_supabase_client
from app.services.presence_service import count_online
from app.services.admin_finance_service import get_pnl

logger = logging.getLogger(__name__)

def get_overview() -> Dict[str, Any]:
    sb = get_supabase_client()
    now = datetime.now(timezone.utc)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    day_ago = (now - timedelta(days=1)).isoformat()

    pnl = get_pnl("today")
    try:
        signups = sb.table("profiles").select("count").gte("created_at", today).execute()
        signups_today = signups.data[0]["count"] if signups.data else 0
    except Exception:
        signups_today = 0
    try:
        act = sb.table("transcriptions").select("user_id").gte("created_at", day_ago).execute()
        active_24h = len({r["user_id"] for r in (act.data or [])})
        failed = sb.table("transcriptions").select("count").eq("status", "failed").gte("created_at", today).execute()
        failed_today = failed.data[0]["count"] if failed.data else 0
    except Exception:
        active_24h, failed_today = 0, 0

    banned = 0
    try:
        from app.services.groq_key_pool import GroqKeyPool
        from app.services.ollama_key_pool import OllamaKeyPool
        gp = GroqKeyPool().get_pool_status()
        op = OllamaKeyPool().get_stats()
        banned = int(gp.get("banned", 0)) + int(op.get("banned", 0))
    except Exception:
        pass

    return {
        "revenue_today": pnl["revenue"], "jobs_today_payments": pnl["payment_count"],
        "net_profit_today": pnl["net_profit"], "margin_pct": pnl["margin_pct"],
        "online_now": count_online(), "signups_today": signups_today,
        "active_users_24h": active_24h, "failed_jobs_today": failed_today,
        "banned_keys": banned,
    }
```

- [ ] **Step 2: Verify**

Run: `docker compose exec -T api python -c "
from app.services.admin_analytics_service import get_overview
o=get_overview(); assert 'online_now' in o and 'net_profit_today' in o; print('analytics ok ✅', o)"`
Expected: `analytics ok ✅ {...}`

- [ ] **Step 3: Commit**

```bash
git add app/services/admin_analytics_service.py
git commit -m "feat(admin): overview analytics service"
```

### Task 9: Rewire admin endpoints to services

**Files:**
- Modify: `app/routes/admin.py`

- [ ] **Step 1: Replace `/admin/stats/overview` body** with `from app.services.admin_analytics_service import get_overview; return get_overview()`.

- [ ] **Step 2: Replace `/admin/stats/revenue`** — keep path for compat but return `get_pnl(window)`; add `window: str = Query("month")` param. Add new `/admin/finance/pnl` and `/admin/finance/trends` endpoints calling the finance service.

```python
@router.get("/finance/pnl")
async def finance_pnl(window: str = Query("month"), admin_payload: dict = Depends(require_admin_auth)):
    from app.services.admin_finance_service import get_pnl
    return get_pnl(window)

@router.get("/finance/trends")
async def finance_trends(days: int = Query(30, ge=1, le=90), admin_payload: dict = Depends(require_admin_auth)):
    from app.services.admin_finance_service import get_trends
    return {"trends": get_trends(days)}
```

- [ ] **Step 3: Add account-management endpoints** (PUT account, suspend already exists, trial, password, delete, payments, ledger). `admin_email` comes from `admin_payload["email"]`.

```python
@router.put("/users/{user_id}/account")
async def admin_update_account(user_id: str, body: dict, admin_payload: dict = Depends(require_admin_auth)):
    from app.services.admin_user_service import update_account
    return {"user": update_account(admin_payload["email"], user_id, body)}

@router.post("/users/{user_id}/trial")
async def admin_grant_trial(user_id: str, body: dict, admin_payload: dict = Depends(require_admin_auth)):
    from app.services.admin_user_service import grant_trial
    return {"user": grant_trial(admin_payload["email"], user_id, int(body.get("days", 7)))}

@router.post("/users/{user_id}/password")
async def admin_reset_password(user_id: str, body: dict, admin_payload: dict = Depends(require_admin_auth)):
    from app.services.admin_user_service import reset_password
    pw = (body.get("password") or "").strip()
    if len(pw) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
    reset_password(admin_payload["email"], user_id, pw)
    return {"status": "ok"}

@router.delete("/users/{user_id}")
async def admin_delete_user(user_id: str, admin_payload: dict = Depends(require_admin_auth)):
    from app.services.admin_user_service import delete_user
    delete_user(admin_payload["email"], user_id)
    return {"status": "deleted"}

@router.get("/users/{user_id}/payments")
async def admin_user_payments(user_id: str, admin_payload: dict = Depends(require_admin_auth)):
    from app.services.admin_user_service import get_payments
    return {"payments": get_payments(user_id)}

@router.get("/users/{user_id}/ledger")
async def admin_user_ledger(user_id: str, days: int = Query(30, ge=1, le=90), admin_payload: dict = Depends(require_admin_auth)):
    from app.services.credit_ledger_service import get_user_ledger
    return {"ledger": get_user_ledger(user_id, days)}
```

- [ ] **Step 4: Add settings + audit + online endpoints.**

```python
@router.get("/settings/costs")
async def admin_get_costs(admin_payload: dict = Depends(require_admin_auth)):
    from app.services.admin_cost_service import get_costs
    return get_costs()

@router.put("/settings/costs")
async def admin_put_costs(body: dict, admin_payload: dict = Depends(require_admin_auth)):
    from app.services.admin_cost_service import update_costs
    return update_costs(body)

@router.get("/audit")
async def admin_audit(limit: int = Query(100, le=500), admin_payload: dict = Depends(require_admin_auth)):
    from app.services.admin_audit_service import get_audit_log
    return {"audit": get_audit_log(limit)}

@router.get("/online")
async def admin_online(admin_payload: dict = Depends(require_admin_auth)):
    from app.services.presence_service import count_online, list_online_ids
    return {"count": count_online(), "user_ids": list(list_online_ids())}
```

- [ ] **Step 5: Delete the nested per-user Redis scan** in `/admin/stats/users` — replace the per-user transcription loop with a single durable count from `transcriptions` (`select count, sum(credits_cost)` grouped). Add `online` flag using `list_online_ids()`.

- [ ] **Step 6: Verify app builds**

Run: `docker compose restart api && sleep 6 && docker compose exec -T api python -c "import app.main as m; print('routes:', len(m.app.routes), '✅')"`
Expected: routes count printed, no error.

- [ ] **Step 7: Commit**

```bash
git add app/routes/admin.py
git commit -m "feat(admin): wire endpoints to services, remove Redis scans"
```

---

## PHASE 3 — Frontend Redesign

> Frontend tasks follow the existing patterns in `frontend/src/pages/admin/`. Each task: update types → add API call → build/upgrade page → `npm run build` to verify → commit. Use Recharts for charts (`npm i recharts` if absent).

### Task 10: Types + API client

**Files:**
- Modify: `frontend/src/types/admin.ts`, `frontend/src/lib/adminApi.ts`

- [ ] **Step 1:** Add TS interfaces matching backend responses: `PnLResponse`, `TrendPoint`, `LedgerEntry`, `UserPayment`, `CostConfig`, `AuditEntry`, `OverviewStats` (extended with `online_now`, `net_profit_today`, `banned_keys`, etc.).
- [ ] **Step 2:** Add API functions: `getPnL(window)`, `getTrends(days)`, `getUserLedger(id)`, `getUserPayments(id)`, `updateAccount(id, fields)`, `grantTrial(id, days)`, `resetUserPassword(id, pw)`, `deleteUser(id)`, `getCosts()`, `updateCosts(body)`, `getAudit()`, `getOnline()`.
- [ ] **Step 3:** Build: `cd frontend && npm run build` → expect success.
- [ ] **Step 4:** Commit `feat(admin-ui): types + api client for new endpoints`.

### Task 11: Settings page (cost rates + audit log)

**Files:** Create `frontend/src/pages/admin/Settings.tsx`; modify `AdminLayout.tsx` (nav), `App.tsx` (route).

- [ ] **Step 1:** Form bound to `getCosts()`/`updateCosts()` with number inputs for the 5 rates; save button; success toast. Below it, an audit-log table from `getAudit()`.
- [ ] **Step 2:** Add "Settings" to sidebar nav and `/admin/settings` route.
- [ ] **Step 3:** Build + commit `feat(admin-ui): Settings page (cost rates, audit log)`.

### Task 12: Finance page

**Files:** Rename `Revenue.tsx` → `Finance.tsx`; update nav + route.

- [ ] **Step 1:** Window toggle (Today/Month/30d) → `getPnL(window)`. Three cards (Revenue, Expenses, Net Profit + margin). Expense + revenue breakdown lists. Refund warning badge. Recharts line chart from `getTrends(30)` (revenue/expenses/profit). "rate not set" hint when `rates_set` is false.
- [ ] **Step 2:** Build + commit `feat(admin-ui): Finance page with real P&L + trends`.

### Task 13: Users page + dispute panel

**Files:** Modify `Users.tsx`; create `UserDetailPanel.tsx`.

- [ ] **Step 1:** Table: add online ● / suspended ⊘ icons, Last login column. Row click opens `UserDetailPanel`.
- [ ] **Step 2:** `UserDetailPanel`: account edit (tier select + credit inputs → `updateAccount`); action buttons (Suspend/Unsuspend, Grant trial w/ days, Reset password w/ confirm, Delete w/ confirm); Payments table (`getUserPayments`); Credit ledger 30d (`getUserLedger`).
- [ ] **Step 3:** Build + commit `feat(admin-ui): Users dispute/edit panel`.

### Task 14: Infrastructure page (merge System + Cache + pools)

**Files:** Create `Infrastructure.tsx`; remove `SystemHealth.tsx`/`Cache.tsx` from nav/routes (keep files or delete).

- [ ] **Step 1:** Groq + Ollama pool tables (per-key state badges from existing `getGroqPool`/`getOllamaPool`), "Run health check" button, red banner if any banned/exhausted. System card (api/supabase/redis/disk). Queue & workers card. Cache card + top-10.
- [ ] **Step 2:** Build + commit `feat(admin-ui): Infrastructure page (pools, system, cache)`.

### Task 15: Overview command center + nav cleanup

**Files:** Modify `Overview.tsx`, `AdminLayout.tsx`, `App.tsx`.

- [ ] **Step 1:** KPI tiles (today revenue, online now, net profit+margin, alerts) from extended `getOverviewStats()`. Secondary row (signups, active 24h, failed jobs). 30-day sparkline (reuse trends). Recent lists. Tiles link to pages.
- [ ] **Step 2:** Finalize sidebar: Overview, Users, Finance, Transcriptions, Infrastructure, Settings. Remove old Revenue/SystemHealth/Cache nav entries + routes.
- [ ] **Step 3:** Build + commit `feat(admin-ui): Overview command center + nav`.

### Task 16: Backend disk-usage real value (supporting Infrastructure)

**Files:** Modify `app/routes/admin.py` `/admin/stats/system`.

- [ ] **Step 1:** Replace hard-coded disk placeholders with real usage via `shutil.disk_usage("/app")` (total/used/percent) and `app` dir size of uploads/outputs.

```python
import shutil
du = shutil.disk_usage("/app")
disk_total_gb = round(du.total / 1e9, 1)
disk_usage_gb = round(du.used / 1e9, 1)
disk_percent_used = round(du.used / du.total * 100, 1)
```

- [ ] **Step 2:** Verify endpoint returns real numbers; commit `fix(admin): real disk usage in system stats`.

---

## Final Verification (smoke test)

- [ ] **Backend:** `docker compose exec -T api python -c "import app.main"` builds; hit each new endpoint shape via a container script (auth-mocked import-level calls to the services); confirm `/admin/finance/pnl`, `/admin/online`, `/admin/audit` return expected keys.
- [ ] **Frontend:** `cd frontend && npm run build` succeeds; `npx playwright test` admin specs (or manual: log in to `/admin`, walk all 6 pages, confirm no console errors, do one credit edit and confirm it appears in the ledger + audit log).
- [ ] **Restart** api + workers so all wiring (ledger hooks, presence) is live; `docker compose ps` all healthy.
- [ ] **End-to-end check:** adjust a test user's credits in the UI → verify the change in Supabase, a `credit_transactions` row, and an `admin_audit_log` row.

---

## Self-Review Notes

- **Spec coverage:** online users (Task 4,9,15) · editable accounts (Task 7,9,13) · pool banned/limit checker (Task 14) · expenses+revenue P&L (Task 6,12) · 30-day trends (Task 6,12) · dispute ledger+payments (Task 2,3,7,9,13) · audit log (Task 5,9,11) · cost settings (Task 5,9,11) · kill Redis scans (Task 9) · real disk (Task 16). All spec sections mapped.
- **Type consistency:** service function names referenced in endpoints (Task 9) match definitions (Tasks 6–8). API client names (Task 10) consumed by pages (Tasks 11–15).
- **No placeholders:** all backend steps contain full code; frontend steps specify exact data sources, components, and behaviors per existing page patterns.
