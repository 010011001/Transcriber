-- Migration 32: keep `service` on a held booking.
--
-- Found by an outage drill against production, not by the unit tests — they
-- mocked the queue, so nothing ever replayed a stored row through the real
-- booking path.
--
-- A held booking is delivered by replaying it through book_appointment, which
-- applies the OWNER'S requirements. This owner requires "what the appointment
-- is for", and `service` was being folded into the notes column when held, so
-- the replay arrived without it and was refused:
--
--     NEED MORE DETAIL — ask the person for what the appointment is for
--
-- The caller had been told their slot was reserved. It would have retried ten
-- times and then paged a human, for a field we had all along.
--
-- Anything the owner can REQUIRE has to survive the queue as its own field.
--
-- Idempotent: safe to re-run.

ALTER TABLE public.pending_bookings
    ADD COLUMN IF NOT EXISTS service text;
