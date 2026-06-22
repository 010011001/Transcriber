-- Migration: add_session_consent_logs
-- Records each time a user acknowledges the recording consent notice
-- before starting a live transcription session.
-- Retained for compliance purposes.
--
-- Run this migration in the Supabase SQL editor manually — this is not auto-applied.

CREATE TABLE IF NOT EXISTS public.session_consent_logs (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    acknowledged_at TIMESTAMPTZ NOT NULL,
    mode TEXT CHECK (mode IN ('interview', 'sales', 'off')),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- RLS
ALTER TABLE public.session_consent_logs ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Users can insert own consent logs"
    ON public.session_consent_logs FOR INSERT
    WITH CHECK (auth.uid() = user_id);

CREATE POLICY "Users can view own consent logs"
    ON public.session_consent_logs FOR SELECT
    USING (auth.uid() = user_id);

-- Index for user lookups
CREATE INDEX IF NOT EXISTS idx_consent_logs_user_id
    ON public.session_consent_logs(user_id);

-- Grants (scoped — no grants to anon; backend uses service_role which bypasses RLS)
GRANT ALL ON TABLE public.session_consent_logs TO postgres;
GRANT SELECT, INSERT ON TABLE public.session_consent_logs TO authenticated;
GRANT ALL ON TABLE public.session_consent_logs TO service_role;
