-- ─────────────────────────────────────────────────────────────────────────────
-- 29. Name the constraint the reconciliation heartbeat depends on (2026-08-02)
--
-- NO behavioural change. This is a rename plus a comment, and it exists because
-- the guarantee it documents is load-bearing and was almost invisible.
--
-- THE GUARANTEE. payments.provider_session_id holds Dodo's payment_id — the
-- same value in the webhook payload, in payments.list() and in
-- payments.retrieve() (verified against the SDK models 2026-08-02). A UNIQUE
-- constraint on it means one payment can only ever produce one row, so
-- whichever channel inserts first grants the credits and the loser gets a
-- unique violation, which _insert_payment_record turns into False and its
-- caller skips crediting. That is what makes it safe for the hourly reconciler
-- and a late webhook to race over the same payment:
--
--     heartbeat -> row(session=pay_123, event=NULL)     credits granted
--     webhook   -> row(session=pay_123, event=msg_abc)  UNIQUE VIOLATION -> no credit
--
-- and identically in the other order. The DATABASE is the referee; an
-- application-level "does a row exist?" check cannot be, because two processes
-- can both read 'no' and both insert.
--
-- WHY RENAME. That constraint was called payments_stripe_session_id_key — a
-- name inherited from the Stripe era, on a column that was later renamed to
-- provider_session_id, in a system that now only talks to Dodo. It reads like
-- dead vendor cruft. The realistic accident is a future cleanup dropping it as
-- "leftover Stripe", which would silently re-open double-crediting. Naming it
-- for what it protects, and commenting it, is the cheap prevention.
--
-- Explicitly NOT adding a second unique index on the same column: it would
-- duplicate index maintenance on every insert and buy nothing.
--
-- Idempotent: the rename is guarded, the DROP INDEX is IF EXISTS.
-- ─────────────────────────────────────────────────────────────────────────────

-- An earlier revision of this migration added a redundant partial index before
-- the pre-existing constraint was spotted. Remove it if present.
DROP INDEX IF EXISTS public.payments_provider_session_id_uniq;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint
                WHERE conname = 'payments_stripe_session_id_key'
                  AND conrelid = 'public.payments'::regclass) THEN
        ALTER TABLE public.payments
            RENAME CONSTRAINT payments_stripe_session_id_key
                           TO payments_provider_session_id_key;
        RAISE NOTICE 'renamed payments_stripe_session_id_key -> payments_provider_session_id_key';
    ELSE
        RAISE NOTICE 'constraint already renamed (or absent) — nothing to do';
    END IF;
END $$;

COMMENT ON CONSTRAINT payments_provider_session_id_key ON public.payments IS
    'Dodo payment_id. UNIQUE is the idempotency guarantee shared by the webhook '
    'handler and the hourly reconciliation heartbeat: one payment -> one row -> '
    'one credit grant, whichever channel sees it first. DO NOT DROP — removing '
    'this re-opens double-crediting. See app/services/payment_reconciliation_service.py';
