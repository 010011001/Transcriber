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

export interface PreviewTurn { role: 'user' | 'assistant'; text: string }

/** Try the assistant from inside the dashboard, before it goes on a real site.
 *  Owner-authenticated and free — charging someone to check their own
 *  configuration would discourage the iteration that makes it good. */
export async function previewTurn(
  id: string,
  message: string,
  history: PreviewTurn[]
): Promise<{ reply: string; greeting: string }> {
  const { data } = await api.post(`/api/widgets/${id}/preview`, { message, history });
  return data;
}

/**
 * Cache-buster for the embed script. Customers paste a fixed URL they cannot
 * version themselves, so without this a bad widget.js sits in Cloudflare's
 * cache until it expires — which is exactly what happened on 2026-07-26, when
 * a stale copy carrying Cross-Origin-Resource-Policy: same-origin blocked the
 * embed everywhere for hours after the origin was already fixed.
 *
 * Bump this on any breaking change to widget.js. A new query string is a new
 * cache key, so the fix reaches customers immediately instead of waiting for a
 * TTL or a manual purge.
 */
const WIDGET_VERSION = '7';

/** The snippet the owner pastes into their site. Built from the CURRENT origin
 *  so a staging deploy hands out a staging URL rather than a broken prod one. */
export function buildSnippet(publicKey: string): string {
  const origin = window.location.origin;
  return `<script src="${origin}/widget.js?v=${WIDGET_VERSION}" data-key="${publicKey}" async></script>`;
}

export const widgetApi = {
  listWidgets,
  previewTurn,
  createWidget,
  updateWidget,
  rotateKey,
  deleteWidget,
  getStats,
  buildSnippet,
};
