// AI Assistant (coach) types.
// Mirrors the Pydantic models in app/routes/assistant.py.

// 'translator' is a live-page mode (Feature 1), not a saved profile mode —
// it needs no profile/knowledge, only a source+target language pair.
export type AssistantMode = 'off' | 'interview' | 'sales' | 'discovery' | 'translator';

export type ProfileMode = 'interview' | 'sales' | 'discovery' | 'voice';

export type KnowledgeSection =
  | 'experience'
  | 'skills'
  | 'about_me'
  | 'achievements'
  | 'product'
  | 'pricing'
  | 'objections'
  | 'case_studies'
  | 'projects'
  | 'free_text'
  // Voice/Chat AI Assistant persona sections (Feature 3)
  | 'voice_role'
  | 'voice_instructions'
  | 'voice_knowledge'
  | 'voice_greeting'
  | 'voice_guardrails';

export interface Profile {
  id: string;
  user_id?: string;
  mode: ProfileMode;
  name: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface Knowledge {
  id: string;
  profile_id: string;
  section: KnowledgeSection;
  content: string;
  sort_order: number;
  created_at: string;
  updated_at: string;
}

// Response shapes for list endpoints.
export interface ProfileListResponse {
  profiles: Profile[];
}
export interface KnowledgeListResponse {
  knowledge: Knowledge[];
}

// Response shape for the active-profile lookup used at session start.
export interface ActiveProfileResponse {
  profile: Profile | null;
  knowledge: Knowledge[];
}

// Human-friendly label for each section in the UI.
export const SECTION_LABELS: Record<KnowledgeSection, string> = {
  about_me: 'About Me',
  experience: 'Experience',
  skills: 'Skills',
  achievements: 'Achievements',
  product: 'Product Description',
  pricing: 'Pricing',
  objections: 'Common Objections',
  case_studies: 'Case Studies',
  projects: 'Projects',
  free_text: 'Additional Context',
  // Voice/Chat AI Assistant persona sections
  voice_role: 'Role / Persona',
  voice_instructions: 'Instructions',
  voice_knowledge: 'Knowledge & Context',
  voice_greeting: 'Greeting',
  voice_guardrails: 'Guardrails',
};

// Sections that are valid for each mode. Used to filter the
// "Add Section" dropdown in the UI.
export const SECTIONS_BY_MODE: Record<ProfileMode, KnowledgeSection[]> = {
  interview: ['about_me', 'experience', 'skills', 'achievements', 'free_text'],
  sales: ['product', 'pricing', 'objections', 'case_studies', 'free_text'],
  discovery: ['experience', 'projects', 'achievements', 'case_studies', 'free_text'],
  // 'voice' (Voice/Chat AI Assistant persona) — purpose-built agent-persona sections.
  voice: ['voice_role', 'voice_instructions', 'voice_knowledge', 'voice_greeting', 'voice_guardrails'],
};

// Human-friendly label for each profile mode.
export const MODE_LABELS: Record<ProfileMode, string> = {
  interview: 'Interview',
  sales: 'Sales',
  discovery: 'Discovery',
  voice: 'Voice/Chat AI Assistant',
};
