ALTER TABLE public.transcriptions
ADD COLUMN IF NOT EXISTS coach_mode text DEFAULT 'off';
