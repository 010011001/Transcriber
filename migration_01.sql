-- 1. Create Enum Data Types
CREATE TYPE transcription_status AS ENUM ('pending', 'processing', 'completed', 'failed');

-- We cannot easily cast an open text column to Enum safely without handling invalid values. 
-- We'll assume existing invalid statuses default to 'completed', and then alter.
UPDATE public.transcriptions 
SET status = 'completed' 
WHERE status NOT IN ('pending', 'processing', 'completed', 'failed');

ALTER TABLE public.transcriptions 
  ALTER COLUMN status TYPE transcription_status 
  USING status::transcription_status;

-- 2. Implement Full-Text Search
-- Add search_vector column
ALTER TABLE public.transcriptions ADD COLUMN search_vector tsvector;

-- Create GIN index for ultra-fast full-text search
CREATE INDEX transcriptions_search_idx ON public.transcriptions USING GIN (search_vector);

-- Update existing rows
UPDATE public.transcriptions SET search_vector = to_tsvector('english', coalesce(title, '') || ' ' || coalesce(transcript, ''));

-- Create trigger to automatically maintain search vector on insert/update
CREATE OR REPLACE FUNCTION transcriptions_search_vector_update() RETURNS trigger AS $$
BEGIN
  NEW.search_vector := to_tsvector('english', coalesce(NEW.title, '') || ' ' || coalesce(NEW.transcript, ''));
  RETURN NEW;
END
$$ LANGUAGE plpgsql;

CREATE TRIGGER tsvector_update_trigger
  BEFORE INSERT OR UPDATE ON public.transcriptions
  FOR EACH ROW EXECUTE FUNCTION transcriptions_search_vector_update();

-- 3. Inject JSONB Metadata Columns
ALTER TABLE public.transcriptions ADD COLUMN metadata JSONB DEFAULT '{}'::jsonb;
ALTER TABLE public.generated_outputs ADD COLUMN metadata JSONB DEFAULT '{}'::jsonb;

-- 4. Upgrade Profiles for UI Parity
ALTER TABLE public.profiles ADD COLUMN phone VARCHAR(20);
ALTER TABLE public.profiles ADD COLUMN subscription_tier VARCHAR(50) DEFAULT 'free';
ALTER TABLE public.profiles ADD COLUMN audio_seconds_used INT DEFAULT 0;
ALTER TABLE public.profiles ADD COLUMN ai_actions_used INT DEFAULT 0;
ALTER TABLE public.profiles ADD COLUMN billing_cycle_reset TIMESTAMP WITH TIME ZONE DEFAULT (now() + interval '1 month');
