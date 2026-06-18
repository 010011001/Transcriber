-- Hermes sentry incidents (his health-monitoring memory)
CREATE TABLE hermes_incidents (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  check_key TEXT NOT NULL,
  category TEXT NOT NULL,
  severity TEXT NOT NULL CHECK (severity IN ('low','medium','high','critical')),
  title TEXT NOT NULL,
  detail TEXT,
  metric JSONB DEFAULT '{}'::jsonb,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved')),
  llm_explanation TEXT,
  recall JSONB DEFAULT '[]'::jsonb,
  digested BOOLEAN DEFAULT FALSE,
  fired_at TIMESTAMPTZ DEFAULT now(),
  resolved_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX idx_hermes_incidents_check_key ON hermes_incidents(check_key, created_at DESC);
CREATE INDEX idx_hermes_incidents_status ON hermes_incidents(status);
ALTER TABLE hermes_incidents ENABLE ROW LEVEL SECURITY;
-- service_role only (no policies) — internal ops data.
