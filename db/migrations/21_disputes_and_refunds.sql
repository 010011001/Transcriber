-- 21_disputes_and_refunds.sql
-- Capture Dodo dispute + refund webhooks so the admin can track/investigate
-- chargebacks in-app (previously these events were dropped on the floor).
--
-- Both tables are service-role only (backend filters by user_id in Python and
-- bypasses RLS). RLS is enabled with NO policies so the public PostgREST Data
-- API denies all access. user_id is denormalized-friendly (no FK) so a webhook
-- can ALWAYS record the row even if the payment/user can't be resolved.

create table if not exists public.disputes (
    id            uuid primary key default gen_random_uuid(),
    dispute_id    text not null unique,          -- Dodo dispute id
    payment_id    text,                          -- Dodo payment id the dispute is on
    user_id       text,                          -- resolved from the disputed payment (may be null)
    user_email    text,                          -- denormalized for the list + survives deletion
    amount        numeric(12,2),
    currency      text,
    reason        text,
    stage         text,                          -- Dodo dispute_stage (pre_dispute / dispute / ...)
    status        text not null,                 -- opened|challenged|won|lost|accepted|cancelled|expired
    opened_at     timestamptz,
    resolved_at   timestamptz,                   -- set when status becomes terminal
    raw           jsonb,
    created_at    timestamptz not null default now(),
    updated_at    timestamptz not null default now()
);
create index if not exists idx_disputes_status  on public.disputes (status);
create index if not exists idx_disputes_user     on public.disputes (user_id);
create index if not exists idx_disputes_created  on public.disputes (created_at desc);

create table if not exists public.refunds (
    id            uuid primary key default gen_random_uuid(),
    refund_id     text not null unique,          -- Dodo refund id
    payment_id    text,
    user_id       text,
    user_email    text,
    amount        numeric(12,2),
    currency      text,
    reason        text,
    status        text not null,                 -- succeeded|failed
    raw           jsonb,
    created_at    timestamptz not null default now()
);
create index if not exists idx_refunds_user     on public.refunds (user_id);
create index if not exists idx_refunds_created  on public.refunds (created_at desc);

alter table public.disputes enable row level security;
alter table public.refunds  enable row level security;
