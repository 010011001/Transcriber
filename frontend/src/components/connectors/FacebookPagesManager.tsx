import { useEffect, useState } from 'react';
import { MessagesSquare, Trash2, AlertCircle, Loader2 } from 'lucide-react';
import { SaaSCard } from '../index';
import { api } from '../../lib/api';
import { useToast } from '../../contexts/ToastContext';

/** Connect a Facebook Page so the assistant answers its messages.
 *
 * Three states, and the first one matters most. Facebook Login cannot even be
 * offered until the server has an App ID, so rather than render a button that
 * fails on click, the card says plainly that it is not set up yet. `configured`
 * comes from the API for exactly this — the browser has no way to know.
 */

type Page = {
  id: string;
  page_id: string;
  page_name: string;
  enabled: boolean;
  connected_at: string;
  last_message_at: string | null;
  last_error: string | null;
};

export default function FacebookPagesManager() {
  const { showError, showSuccess } = useToast();
  const [pages, setPages] = useState<Page[]>([]);
  const [configured, setConfigured] = useState(true);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');

  const load = async () => {
    try {
      const res = await api.get('/api/messenger/pages');
      setPages(res.data?.pages || []);
      setConfigured(res.data?.configured !== false);
    } catch {
      setPages([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const toggle = async (page: Page) => {
    setBusy(page.page_id);
    try {
      await api.put(`/api/messenger/pages/${page.page_id}`, { enabled: !page.enabled });
      await load();
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not update that Page.');
    } finally {
      setBusy('');
    }
  };

  const disconnect = async (page: Page) => {
    if (!window.confirm(`Disconnect ${page.page_name}? Messages to this Page will `
      + `stop being answered.`)) return;
    setBusy(page.page_id);
    try {
      await api.delete(`/api/messenger/pages/${page.page_id}`);
      showSuccess(`${page.page_name} disconnected.`);
      await load();
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not disconnect that Page.');
    } finally {
      setBusy('');
    }
  };

  return (
    <SaaSCard className="p-5">
      <div className="flex items-center gap-2 mb-1">
        <MessagesSquare size={16} className="text-on-surface-variant" />
        <h3 className="text-[14px] font-semibold text-on-surface">Facebook Page</h3>
      </div>
      <p className="text-[12.5px] text-on-surface-variant mb-4">
        Your assistant replies to people who message your Page — same knowledge,
        same rules as your website assistant.
      </p>

      {loading ? (
        <div className="flex items-center gap-2 text-[13px] text-on-surface-variant">
          <Loader2 size={14} className="animate-spin" /> Checking…
        </div>
      ) : !configured ? (
        /* Honest about WHY, so it does not read as a broken button. */
        <div className="flex items-start gap-2.5 p-3 rounded-lg bg-surface-container">
          <AlertCircle size={14} className="text-on-surface-variant mt-0.5 shrink-0" />
          <div className="text-[12.5px] text-on-surface-variant">
            <span className="font-medium text-on-surface">Not available yet.</span>{' '}
            Facebook connections aren't switched on for this server. Everything else
            here works normally — this one is waiting on setup at our end.
          </div>
        </div>
      ) : pages.length === 0 ? (
        <div className="space-y-3">
          <p className="text-[12.5px] text-on-surface-variant">
            You'll be asked to sign in to Facebook and choose which Page to connect.
            You need to be an <strong>admin</strong> of that Page.
          </p>
          <button
            type="button"
            onClick={() => showError('Facebook login is being set up — check back shortly.')}
            className="px-4 py-2 rounded-lg bg-primary text-on-primary text-[13px] font-semibold
                       hover:opacity-90 transition-opacity"
          >
            Connect a Page
          </button>
        </div>
      ) : (
        <div className="space-y-2.5">
          {pages.map((page) => (
            <div
              key={page.page_id}
              className="flex items-center justify-between gap-3 px-3.5 py-3 rounded-lg
                         bg-surface-container"
            >
              <div className="min-w-0">
                <div className="text-[13px] font-medium text-on-surface truncate">
                  {page.page_name}
                </div>
                <div className="text-[11.5px] text-on-surface-variant mt-0.5">
                  {page.last_error
                    ? <span className="text-red-500">{page.last_error}</span>
                    : page.last_message_at
                      ? `Last message ${new Date(page.last_message_at).toLocaleDateString()}`
                      : 'No messages yet'}
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => toggle(page)}
                  disabled={busy === page.page_id}
                  className={`px-2.5 py-1 rounded-md text-[11px] font-semibold transition-colors
                    ${page.enabled
                      ? 'bg-green/10 text-green'
                      : 'bg-surface-container-high text-on-surface-variant'}`}
                >
                  {page.enabled ? 'Answering' : 'Paused'}
                </button>
                <button
                  type="button"
                  onClick={() => disconnect(page)}
                  disabled={busy === page.page_id}
                  className="text-on-surface-variant hover:text-red-500 transition-colors p-1"
                  title="Disconnect"
                >
                  <Trash2 size={13} />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </SaaSCard>
  );
}
