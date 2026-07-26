import { api } from './api';
import type { WidgetConfig, WidgetDailyStat, WidgetUpdate } from '../types/widget';

// Owner-facing widget management. The anonymous visitor endpoints
// (/api/widget/*) are called by the embed script, never from the SPA.

export async function listWidgets(): Promise<WidgetConfig[]> {
  const { data } = await api.get<{ widgets: WidgetConfig[] }>('/api/widgets');
  return data.widgets || [];
}

export async function createWidget(profileId: string): Promise<WidgetConfig> {
  const { data } = await api.post<WidgetConfig>('/api/widgets', { profile_id: profileId });
  return data;
}

export async function updateWidget(id: string, body: WidgetUpdate): Promise<WidgetConfig> {
  const { data } = await api.patch<WidgetConfig>(`/api/widgets/${id}`, body);
  return data;
}

/** Issue a new public key. The old snippet stops working immediately — the
 *  remedy when a key is being abused on a site you don't control. */
export async function rotateKey(id: string): Promise<WidgetConfig> {
  const { data } = await api.post<WidgetConfig>(`/api/widgets/${id}/rotate-key`);
  return data;
}

export async function deleteWidget(id: string): Promise<void> {
  await api.delete(`/api/widgets/${id}`);
}

export async function getStats(id: string, days = 30): Promise<WidgetDailyStat[]> {
  const { data } = await api.get<{ stats: WidgetDailyStat[] }>(
    `/api/widgets/${id}/stats`,
    { params: { days } }
  );
  return data.stats || [];
}

/** The snippet the owner pastes into their site. Built from the CURRENT origin
 *  so a staging deploy hands out a staging URL rather than a broken prod one. */
export function buildSnippet(publicKey: string): string {
  const origin = window.location.origin;
  return `<script src="${origin}/widget.js" data-key="${publicKey}" async></script>`;
}

export const widgetApi = {
  listWidgets,
  createWidget,
  updateWidget,
  rotateKey,
  deleteWidget,
  getStats,
  buildSnippet,
};
