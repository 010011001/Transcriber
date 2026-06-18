-- Hermes bug-report feature migration
-- Run this in the Supabase SQL editor.

CREATE TABLE bug_reports (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  user_email TEXT,
  category TEXT NOT NULL CHECK (category IN ('transcription','billing','live','ui','other')),
  what_doing TEXT NOT NULL,
  what_wrong TEXT NOT NULL,
  what_expected TEXT,
  page_url TEXT,
  user_agent TEXT,
  client_errors JSONB DEFAULT '[]'::jsonb,
  screenshot_path TEXT,            -- filename under hermes/screenshots/ (local disk, NOT R2)
  status TEXT NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued','analyzing','analyzed','resolved','failed')),
  severity TEXT CHECK (severity IN ('low','medium','high','critical')),
  hermes JSONB,
  hermes_episode_id UUID,
  telegram_message_id BIGINT,
  resolved_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX idx_bug_reports_user_id ON bug_reports(user_id);
CREATE INDEX idx_bug_reports_status ON bug_reports(status);

ALTER TABLE bug_reports ENABLE ROW LEVEL SECURITY;

-- Reporters may read only their own reports. All writes happen via the
-- service-role key (BYPASSRLS), mirroring the notifications table.
CREATE POLICY "Users can view own bug reports"
  ON bug_reports FOR SELECT
  TO authenticated
  USING (auth.uid() = user_id);

-- Hermes's case diary. Service-role only; no end-user access.
CREATE TABLE hermes_episodes (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  report_id UUID REFERENCES bug_reports(id) ON DELETE CASCADE,
  user_id UUID,
  input JSONB NOT NULL,             -- context handed to Hermes
  steps JSONB DEFAULT '[]'::jsonb,  -- tool calls / reasoning trace
  findings JSONB,                   -- the analysis Hermes produced
  outcome JSONB,                    -- feedback signals appended later (RL data)
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX idx_hermes_episodes_report_id ON hermes_episodes(report_id);

ALTER TABLE hermes_episodes ENABLE ROW LEVEL SECURITY;
-- No policies -> only service_role (BYPASSRLS) can touch it.
