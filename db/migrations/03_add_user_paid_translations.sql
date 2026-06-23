-- Migration: Track per-user translation payments
-- Run this in your Supabase SQL editor

CREATE TABLE IF NOT EXISTS user_paid_translations (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  transcription_id UUID NOT NULL REFERENCES transcriptions(id) ON DELETE CASCADE,
  credits_charged NUMERIC(4,2) NOT NULL DEFAULT 0.5,
  created_at TIMESTAMPTZ DEFAULT NOW(),
  UNIQUE(user_id, transcription_id)
);

-- Indexes
CREATE INDEX idx_upt_user_transcription ON user_paid_translations(user_id, transcription_id);

-- RLS
ALTER TABLE user_paid_translations ENABLE ROW LEVEL SECURITY;

-- Only service_role can insert (backend creates records after payment)
-- Authenticated users can read their own records
CREATE POLICY "Users can view own paid translations"
  ON user_paid_translations FOR SELECT
  TO authenticated
  USING (auth.uid() = user_id);

-- Grants
GRANT ALL ON TABLE public.user_paid_translations TO postgres;
GRANT SELECT ON TABLE public.user_paid_translations TO authenticated;
GRANT ALL ON TABLE public.user_paid_translations TO service_role;
