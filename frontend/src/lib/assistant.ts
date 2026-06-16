import { api } from './api';
import type {
  Profile,
  Knowledge,
  KnowledgeSection,
  ProfileListResponse,
  KnowledgeListResponse,
  ActiveProfileResponse,
} from '../types/assistant';

// ── Profile endpoints ────────────────────────────────────────────

export async function listProfiles(): Promise<Profile[]> {
  const { data } = await api.get<ProfileListResponse>('/api/assistant/profiles');
  return data.profiles || [];
}

export async function createProfile(body: {
  mode: 'interview' | 'sales' | 'discovery';
  name: string;
  is_active?: boolean;
}): Promise<Profile> {
  const { data } = await api.post<Profile>('/api/assistant/profiles', body);
  return data;
}

export async function updateProfile(
  id: string,
  body: { name?: string; is_active?: boolean }
): Promise<Profile> {
  const { data } = await api.put<Profile>(`/api/assistant/profiles/${id}`, body);
  return data;
}

export async function deleteProfile(id: string): Promise<void> {
  await api.delete(`/api/assistant/profiles/${id}`);
}

// ── Knowledge endpoints ──────────────────────────────────────────

export async function listKnowledge(profileId: string): Promise<Knowledge[]> {
  const { data } = await api.get<KnowledgeListResponse>(
    `/api/assistant/profiles/${profileId}/knowledge`
  );
  return data.knowledge || [];
}

export async function createKnowledge(
  profileId: string,
  body: { section: KnowledgeSection; content: string; sort_order?: number }
): Promise<Knowledge> {
  const { data } = await api.post<Knowledge>(
    `/api/assistant/profiles/${profileId}/knowledge`,
    body
  );
  return data;
}

export async function updateKnowledge(
  id: string,
  body: { content: string; sort_order?: number }
): Promise<Knowledge> {
  const { data } = await api.put<Knowledge>(`/api/assistant/knowledge/${id}`, body);
  return data;
}

export async function deleteKnowledge(id: string): Promise<void> {
  await api.delete(`/api/assistant/knowledge/${id}`);
}

// ── Active profile (used at session start) ───────────────────────

export async function getActiveProfile(
  mode: 'interview' | 'sales' | 'discovery'
): Promise<ActiveProfileResponse> {
  const { data } = await api.get<ActiveProfileResponse>(
    `/api/assistant/profiles/active?mode=${mode}`
  );
  return data;
}

// ── CV parse endpoint ────────────────────────────────────────────

export type CvSections = {
  experience: string;
  skills: string;
  about_me: string;
  achievements: string;
  free_text: string;
};

export async function parseCV(
  profileId: string,
  file: File
): Promise<CvSections> {
  const formData = new FormData();
  formData.append('file', file);
  const { data } = await api.post<{ sections: CvSections }>(
    `/api/assistant/profiles/${profileId}/parse-cv`,
    formData,
    { headers: { 'Content-Type': 'multipart/form-data' } }
  );
  return data.sections;
}

// ── Namespace export ─────────────────────────────────────────────

export const assistantApi = {
  listProfiles,
  createProfile,
  updateProfile,
  deleteProfile,
  listKnowledge,
  createKnowledge,
  updateKnowledge,
  deleteKnowledge,
  getActiveProfile,
  parseCV,
};
