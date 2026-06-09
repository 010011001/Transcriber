// AI Assistant (coach) types.
// Mirrors the Pydantic models in app/routes/assistant.py.

export type AssistantMode = 'off' | 'interview' | 'sales';

export type KnowledgeSection =
  | 'experience'
  | 'skills'
  | 'about_me'
  | 'achievements'
  | 'product'
  | 'pricing'
  | 'objections'
  | 'case_studies'
  | 'free_text';

export interface Profile {
  id: string;
  user_id?: string;
  mode: 'interview' | 'sales';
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
  free_text: 'Additional Context',
};

// Sections that are valid for each mode. Used to filter the
// "Add Section" dropdown in the UI.
export const SECTIONS_BY_MODE: Record<'interview' | 'sales', KnowledgeSection[]> = {
  interview: ['about_me', 'experience', 'skills', 'achievements', 'free_text'],
  sales: ['product', 'pricing', 'objections', 'case_studies', 'free_text'],
};
