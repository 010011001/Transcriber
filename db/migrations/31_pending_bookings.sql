-- Migration 31: bookings taken while the calendar provider was unreachable.
--
-- Cal.com goes slow or down, and until now the conversation simply ended:
-- "I couldn't check the schedule". The caller walks. This holds the booking
-- until the provider comes back, then makes it for real.
--
-- WHY POSTGRES AND NOT REDIS. Redis here is AOF-persistent, so durability is
-- not the argument. The argument is the UNIQUE constraint below. The whole
-- point of this queue is that a slot held here counts as TAKEN, and two
-- callers asking for the same time while Cal.com is down must not both be
-- accepted. A read-then-write check in application code is a race; a unique
-- index is not. The second insert simply fails and that caller is told the
-- slot has gone — which is the truth.
--
-- It is also business data the owner may have to act on. If a booking cannot
-- be delivered after repeated attempts, someone has to phone that person, and
-- "go and read a Redis key" is not a thing to ask of them.
--
-- start_at is stored in UTC. The slot identity is (event_type_id, start_at):
-- an event type belongs to exactly one Cal.com account, so this cannot collide
-- across customers.
--
-- Idempotent: safe to re-run.

CREATE TABLE IF NOT EXISTS public.pending_bookings (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL,
    event_type_id   bigint NOT NULL,
    start_at        timestamptz NOT NULL,
    duration_min    integer,
    -- Everything needed to make the booking later, and to reach the person if
    -- it can never be made.
    attendee_name   text NOT NULL,
    attendee_email  text,
    attendee_phone  text,
    notes           text,
    timezone        text NOT NULL DEFAULT 'UTC',
    -- pending -> booked (then deleted) | failed (needs a human)
    status          text NOT NULL DEFAULT 'pending',
    attempts        integer NOT NULL DEFAULT 0,
    last_error      text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    last_attempt_at timestamptz
);

-- The double-booking guard, enforced by the database rather than by a check
-- that two requests can both pass. Only ACTIVE rows occupy a slot: a failed
-- one has been handed to a human and must not block the slot forever.
CREATE UNIQUE INDEX IF NOT EXISTS pending_bookings_slot_unique
    ON public.pending_bookings (event_type_id, start_at)
    WHERE status = 'pending';

-- The flush task's query: oldest pending first.
CREATE INDEX IF NOT EXISTS pending_bookings_pending_idx
    ON public.pending_bookings (status, created_at);

-- Availability subtracts pending slots for one event type in a window.
CREATE INDEX IF NOT EXISTS pending_bookings_window_idx
    ON public.pending_bookings (event_type_id, start_at)
    WHERE status = 'pending';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.pending_bookings'::regclass
          AND conname = 'pending_bookings_status_valid'
    ) THEN
        ALTER TABLE public.pending_bookings
            ADD CONSTRAINT pending_bookings_status_valid
            CHECK (status IN ('pending', 'failed'));
    END IF;
END $$;

-- The backend is service-role and bypasses RLS, but the table is enabled with
-- no policies so nothing reachable from a browser key can read a customer's
-- contact details.
ALTER TABLE public.pending_bookings ENABLE ROW LEVEL SECURITY;
