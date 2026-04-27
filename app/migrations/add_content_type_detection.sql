-- Migration: add_content_type_detection
-- content_type column already exists; adding confidence + index only.

ALTER TABLE public.transcriptions
  ADD COLUMN IF NOT EXISTS content_type text,
  ADD COLUMN IF NOT EXISTS content_type_confidence float DEFAULT 0.0;

CREATE INDEX IF NOT EXISTS idx_transcriptions_content_type
  ON public.transcriptions (content_type);
