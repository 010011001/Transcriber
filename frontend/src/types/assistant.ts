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

/** One line of guidance per section, shown above the editor.
 *
 * Guardrails earns the longest note for a specific reason. Truthfulness is
 * enforced by the platform — the assistant already refuses to claim services,
 * prices or phone numbers it was not given, measured at 0% invention — so a
 * customer who spends this field on "don't make things up" has protected
 * themselves against nothing and skipped the rules only they know. Saying so
 * plainly is what stops that. */
export const SECTION_HINTS: Partial<Record<KnowledgeSection, string>> = {
  voice_role:
    'Who the assistant is and how it should come across. e.g. "You are Robin, the front-desk assistant for Bright Smile Dental. Warm and brief, never clinical." Replies are always written in English, so a persona set in another country keeps its character without switching language.',
  voice_instructions:
    'How it should handle a conversation — what to collect, when to hand off. e.g. "Take the caller\u2019s name and number before booking. Offer the free consultation to anyone unsure." Times like "tomorrow at 2pm" are read in your timezone, taken from your Cal.com availability schedule when one is connected.',
  voice_knowledge:
    'The facts it can rely on: hours, prices, services, location, who does what. It can also refer to your saved CV sections and Projects. Add the facts you want it to share with people who use this assistant.',
  projects:
    'Add projects as chat reference: project name, your role, what you built, technologies, results, and links. Paste the relevant details here; links alone are not fetched. These facts are available to people who use this assistant.',
  voice_greeting:
    'The first line of a conversation, used once at the start and never repeated. A greeting in your own language is fine; the conversation itself continues in English. e.g. "Hi, Bright Smile Dental \u2014 how can I help?"',
  voice_guardrails:
    'Things this assistant must never do, specific to your business. e.g. "Never quote a price for surgery \u2014 always ask them to speak to a vet." You don\u2019t need to tell it to be honest: it already refuses to invent services, prices or phone numbers it hasn\u2019t been given.',
};

// Sections that are valid for each mode. Used to filter the
// "Add Section" dropdown in the UI.
export const SECTIONS_BY_MODE: Record<ProfileMode, KnowledgeSection[]> = {
  interview: ['about_me', 'experience', 'skills', 'achievements', 'free_text'],
  sales: ['product', 'pricing', 'objections', 'case_studies', 'free_text'],
  discovery: ['experience', 'projects', 'achievements', 'case_studies', 'free_text'],
  // 'voice' (Voice/Chat AI Assistant persona) — purpose-built agent-persona sections.
  voice: ['voice_role', 'voice_instructions', 'voice_knowledge', 'voice_greeting', 'voice_guardrails',
    'about_me', 'experience', 'skills', 'achievements', 'projects', 'free_text'],
};

// Human-friendly label for each profile mode.
export const MODE_LABELS: Record<ProfileMode, string> = {
  interview: 'Interview',
  sales: 'Sales',
  discovery: 'Discovery',
  voice: 'Voice/Chat AI Assistant',
};
