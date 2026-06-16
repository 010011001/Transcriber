-- Migration 04: persist live interview Q&A pairs.
--
-- The real-time interview assistant generates a suggested answer for each
-- detected question and pushes it over the WebSocket. Previously those were
-- live-only and lost when the session ended. This column stores them so the
-- saved transcript can show a pre-populated "Interview Q&A" card.
--
-- Shape: [{ "question": "...", "answer": "...", "timestamp": 123.4 }, ...]
-- Only populated for live sessions with coach_mode = 'interview'.

ALTER TABLE public.transcriptions
    ADD COLUMN IF NOT EXISTS coach_qa jsonb DEFAULT '[]'::jsonb;
