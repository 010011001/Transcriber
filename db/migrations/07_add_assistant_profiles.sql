-- Migration: add_assistant_profiles
-- Stores AI coach knowledge base profiles and their content sections.
-- Each user can have multiple profiles, one per mode (interview/sales).
-- Run this migration in the Supabase SQL editor manually.
--
-- Idempotent: safe to re-run. CREATE TABLE and CREATE INDEX use
-- IF NOT EXISTS. RLS enables are also safe. CREATE POLICY is wrapped in
-- DROP POLICY IF EXISTS so a re-run replaces the policy rather than
-- failing. Grants are repeated on re-run (Postgres treats this as
-- setting the same permissions, no error).

CREATE TABLE IF NOT EXISTS public.assistant_profiles (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK (mode IN ('interview', 'sales')),
    name TEXT NOT NULL,
    is_active BOOLEAN DEFAULT false,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.assistant_knowledge (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    profile_id UUID NOT NULL REFERENCES public.assistant_profiles(id) ON DELETE CASCADE,
    section TEXT NOT NULL CHECK (section IN (
        'experience', 'skills', 'about_me', 'achievements',
        'product', 'pricing', 'objections', 'case_studies', 'free_text'
    )),
    content TEXT NOT NULL,
    sort_order INT DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- RLS for assistant_profiles
ALTER TABLE public.assistant_profiles ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can manage own profiles" ON public.assistant_profiles;
CREATE POLICY "Users can manage own profiles"
    ON public.assistant_profiles FOR ALL
    USING (auth.uid() = user_id)
    WITH CHECK (auth.uid() = user_id);

-- RLS for assistant_knowledge
ALTER TABLE public.assistant_knowledge ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can manage own knowledge" ON public.assistant_knowledge;
CREATE POLICY "Users can manage own knowledge"
    ON public.assistant_knowledge FOR ALL
    USING (
        profile_id IN (
            SELECT id FROM public.assistant_profiles
            WHERE user_id = auth.uid()
        )
    )
    WITH CHECK (
        profile_id IN (
            SELECT id FROM public.assistant_profiles
            WHERE user_id = auth.uid()
        )
    );

-- Indexes
CREATE INDEX IF NOT EXISTS idx_assistant_profiles_user_id
    ON public.assistant_profiles(user_id);
CREATE INDEX IF NOT EXISTS idx_assistant_knowledge_profile_id
    ON public.assistant_knowledge(profile_id);

-- Grants
GRANT ALL ON TABLE public.assistant_profiles TO postgres;
GRANT ALL ON TABLE public.assistant_knowledge TO postgres;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.assistant_profiles TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.assistant_knowledge TO authenticated;
GRANT ALL ON TABLE public.assistant_profiles TO service_role;
GRANT ALL ON TABLE public.assistant_knowledge TO service_role;
