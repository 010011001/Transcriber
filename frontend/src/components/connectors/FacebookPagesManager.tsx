import { useEffect, useState } from 'react';
import { MessagesSquare, Trash2, Loader2, ChevronDown, ExternalLink, Copy, Check } from 'lucide-react';
import { SaaSCard } from '../index';
import { api } from '../../lib/api';
import { loadFacebookSdk, loginForPages } from '../../lib/facebookSdk';
import { useToast } from '../../contexts/ToastContext';

/** Connect a Facebook Page so the assistant answers its messages.
 *
 * WHY A PASTED TOKEN RATHER THAN A LOGIN BUTTON. A "Sign in with Facebook"
 * flow is the nicer experience and it is coming, but it cannot work until Meta
 * approves pages_messaging — weeks of waiting behind business verification.
 * A token field needs neither, so a Page can be connected today.
 *
 * This is also exactly what the Cal.com connector does, and for the same
 * stated reason its hand-typed field never goes away: the only route to setup
 * must not sit behind someone else's approval queue.
 *
 * The guide is inline and collapsed. Getting a Page token means five steps in
 * a developer console most business owners have never opened, and sending them
 * elsewhere to discover that is where they give up.
 */

type Page = {
  id: string;
  page_id: string;
  page_name: string;
  enabled: boolean;
  connected_at: string;
  last_message_at: string | null;
  last_error: string | null;
  store_conversations: boolean;
};

const STEPS: { title: string; body: React.ReactNode }[] = [
  {
    title: 'Create an app on Meta for Developers',
    body: (
      <>
        Go to{' '}
        <a href="https://developers.facebook.com/apps" target="_blank" rel="noreferrer"
           className="text-primary hover:underline">developers.facebook.com/apps</a>{' '}
        → <strong>Create App</strong> → choose <strong>Other</strong>, then{' '}
        <strong>Business</strong>. Registering is free and takes a minute.
      </>
    ),
  },
  {
    title: 'Add the Messenger product',
    body: <>In your new app: <strong>Add Product</strong> → <strong>Messenger</strong> → Set up.</>,
  },
  {
    title: 'Generate a Page access token',
    body: (
      <>
        Messenger → Settings → <strong>Access Tokens</strong> →{' '}
        <strong>Add or Remove Pages</strong>, pick your Page, then{' '}
        <strong>Generate Token</strong> and copy the whole thing. You need to be
        an <strong>admin</strong> of that Page.
      </>
    ),
  },
  {
    title: 'Paste it below',
    body: (
      <>
        We check it with Facebook and subscribe your Page automatically. There is
        no Page ID to hunt for — the token already says which Page it belongs to.
      </>
    ),
  },
  {
    title: 'Message your Page to test it',
    body: (
      <>
        While your app is in <strong>Development</strong> mode only people with a
        role on it can reach the bot. Add yourself under{' '}
        <strong>App Roles → Testers</strong> and message the Page from that account.
      </>
    ),
  },
];

export default function FacebookPagesManager() {
  const { showError, showSuccess } = useToast();
  const [pages, setPages] = useState<Page[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [token, setToken] = useState('');
  const [saving, setSaving] = useState(false);
  const [guideOpen, setGuideOpen] = useState(false);
  const [appId, setAppId] = useState('');
  const [choices, setChoices] = useState<{ id: string; name: string }[] | null>(null);
  const [userToken, setUserToken] = useState('');
  const [app, setApp] = useState<any>({});
  const [ownAppId, setOwnAppId] = useState('');
  const [appSecret, setAppSecret] = useState('');
  const [verifyToken, setVerifyToken] = useState('');
  const [copied, setCopied] = useState(false);

  const load = async () => {
    try {
      const res = await api.get('/api/messenger/pages');
      setPages(res.data?.pages || []);
      setAppId(res.data?.app_id || '');
      try {
        const a = await api.get('/api/messenger/app');
        setApp(a.data || {});
        setOwnAppId(a.data?.app_id || '');
      } catch { setApp({}); }
    } catch {
      setPages([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const connect = async () => {
    if (!token.trim()) { showError('Paste your Page access token first.'); return; }
    setSaving(true);
    try {
      const res = await api.post('/api/messenger/connect-token',
                                 { page_access_token: token.trim() });
      showSuccess(`${res.data?.page_name || 'Page'} connected.`);
      setToken('');
      await load();
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message
        || 'Could not connect that Page. Check the token and try again.');
    } finally {
      setSaving(false);
    }
  };

  /** The three-click path: log in, pick a Page, done. Works today for anyone
   *  with a role on the Facebook app; works for everyone once App Review
   *  approves pages_messaging. */
  const connectWithFacebook = async () => {
    setSaving(true);
    try {
      await loadFacebookSdk(appId);
      const result = await loginForPages();
      if ('error' in result) {
        if (result.error !== 'cancelled') showError(result.error);
        return;
      }
      const res = await api.post('/api/messenger/available',
                                 { user_access_token: result.token });
      const available = res.data?.pages || [];
      if (!available.length) {
        showError("You don't seem to admin any Facebook Pages.");
        return;
      }
      setUserToken(result.token);
      // One Page is the common case — skip a picker with a single option.
      if (available.length === 1) {
        await pickPage(available[0].id, result.token);
      } else {
        setChoices(available);
      }
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message
        || 'Could not reach Facebook. Please try again.');
    } finally {
      setSaving(false);
    }
  };

  const pickPage = async (pageId: string, tok?: string) => {
    setSaving(true);
    try {
      const res = await api.post('/api/messenger/connect', {
        user_access_token: tok || userToken,
        page_id: pageId,
      });
      showSuccess(`${res.data?.page_name || 'Page'} connected.`);
      setChoices(null);
      setUserToken('');
      await load();
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not connect that Page.');
    } finally {
      setSaving(false);
    }
  };

  const saveApp = async () => {
    if (!ownAppId.trim() || !appSecret.trim() || !verifyToken.trim()) {
      showError('App ID, App Secret and Verify Token are all needed.');
      return;
    }
    setSaving(true);
    try {
      await api.post('/api/messenger/app', {
        app_id: ownAppId.trim(), app_secret: appSecret.trim(),
        verify_token: verifyToken.trim(),
      });
      showSuccess('Saved. Now paste the webhook URL below into your Facebook app.');
      setAppSecret(''); setVerifyToken('');
      await load();
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not save those details.');
    } finally {
      setSaving(false);
    }
  };

  const copyWebhook = async () => {
    try {
      await navigator.clipboard.writeText(app.webhook_url);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch { showError('Could not copy — select and copy it manually.'); }
  };

  const setStorage = async (page: Page) => {
    setBusy(page.page_id);
    try {
      await api.put(`/api/messenger/pages/${page.page_id}`,
                    { store_conversations: !page.store_conversations });
      await load();
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not update that Page.');
    } finally {
      setBusy('');
    }
  };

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
    if (!window.confirm(
      `Disconnect ${page.page_name}? Messages to this Page will stop being answered.`
    )) return;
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
        Your assistant replies to people who message your Page — the same knowledge
        and the same rules as your website assistant.
      </p>

      {loading ? (
        <div className="flex items-center gap-2 text-[13px] text-on-surface-variant">
          <Loader2 size={14} className="animate-spin" /> Checking…
        </div>
      ) : (
        <div className="space-y-4">
          {pages.length > 0 && (
            <div className="space-y-2.5">
              {pages.map((page) => (
                <div key={page.page_id}
                     className="flex items-center justify-between gap-3 px-3.5 py-3
                                rounded-lg bg-surface-container">
                  <div className="min-w-0">
                    <div className="text-[13px] font-medium text-on-surface truncate">
                      {page.page_name}
                    </div>
                    <div className="text-[11.5px] text-on-surface-variant mt-0.5">
                      {page.last_error
                        ? <span className="text-red-500">{page.last_error}</span>
                        : page.last_message_at
                          ? `Last message ${new Date(page.last_message_at).toLocaleDateString()}`
                          : 'Connected — no messages yet'}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button type="button" onClick={() => toggle(page)}
                            disabled={busy === page.page_id}
                            className={`px-2.5 py-1 rounded-md text-[11px] font-semibold
                              transition-colors ${page.enabled
                                ? 'bg-green/10 text-green'
                                : 'bg-surface-container-high text-on-surface-variant'}`}>
                      {page.enabled ? 'Answering' : 'Paused'}
                    </button>
                    <button type="button" onClick={() => disconnect(page)}
                            disabled={busy === page.page_id}
                            className="text-on-surface-variant hover:text-red-500
                                       transition-colors p-1" title="Disconnect">
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
              ))}

              {/* Off by default. These are the owner's VISITORS' messages, so
                  keeping them is their call to make and their duty to
                  disclose — the same stance the website widget takes. */}
              {pages.map((page) => (
                <label key={`store-${page.page_id}`}
                       className="flex items-start gap-2.5 px-3.5 py-2.5 rounded-lg
                                  bg-surface-container/50 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={page.store_conversations}
                    disabled={busy === page.page_id}
                    onChange={() => setStorage(page)}
                    className="mt-0.5 accent-primary"
                  />
                  <span className="text-[12px] text-on-surface-variant">
                    <span className="font-medium text-on-surface">
                      Save these conversations to Transcripts
                    </span>
                    <br />
                    Off by default. These are your customers' messages — turning
                    this on means you're keeping them, so tell people if your
                    privacy policy requires it. Without it, conversations are
                    forgotten after 24 hours.
                  </span>
                </label>
              ))}
            </div>
          )}

          {appId && !choices && (
            <div className="space-y-2">
              <button
                type="button"
                onClick={connectWithFacebook}
                disabled={saving}
                className="w-full px-4 py-2.5 rounded-lg bg-[#1877F2] text-white text-[13px]
                           font-semibold hover:opacity-90 transition-opacity
                           disabled:opacity-50 flex items-center justify-center gap-2"
              >
                {saving ? 'Connecting…' : 'Connect with Facebook'}
              </button>
              <p className="text-[11.5px] text-on-surface-variant text-center">
                You'll pick which Page from a list. Nothing is posted on your behalf.
              </p>
            </div>
          )}

          {choices && (
            <div className="space-y-2">
              <div className="text-[11px] font-semibold uppercase tracking-wider
                              text-on-surface-variant">Choose a Page</div>
              {choices.map((c) => (
                <button key={c.id} type="button" onClick={() => pickPage(c.id)}
                        disabled={saving}
                        className="w-full text-left px-3.5 py-2.5 rounded-lg
                                   bg-surface-container hover:bg-surface-container-high
                                   text-[13px] text-on-surface transition-colors
                                   disabled:opacity-50">
                  {c.name}
                </button>
              ))}
              <button type="button" onClick={() => { setChoices(null); setUserToken(''); }}
                      className="text-[12px] text-on-surface-variant hover:underline">
                Cancel
              </button>
            </div>
          )}

          {/* Bring your own Facebook app. Needs no App Review, because the
              customer owns both the app and the Page — Meta only gates
              messaging Pages you do NOT own. */}
          <details className="border border-outline/25 rounded-lg" open={!app.app_id}>
            <summary className="cursor-pointer px-3.5 py-2.5 text-[12.5px] font-medium
                                text-on-surface">
              {app.app_id ? `Your Facebook app (${app.app_id})` : 'Step 1 — Your Facebook app'}
            </summary>
            <div className="px-3.5 pb-3.5 space-y-3">
              <p className="text-[12px] text-on-surface-variant">
                Create a free app at{' '}
                <a href="https://developers.facebook.com/apps" target="_blank" rel="noreferrer"
                   className="text-primary hover:underline">developers.facebook.com</a>, add
                the Messenger product, then copy its details here. You own the app, so
                Facebook needs no review.
              </p>

              <div className="grid gap-2">
                <input value={ownAppId} onChange={(e) => setOwnAppId(e.target.value)}
                       placeholder="App ID (all digits)" autoComplete="off"
                       className="w-full px-3 py-2 bg-background border border-outline/50
                                  rounded-lg text-[13px] text-on-surface
                                  placeholder:text-on-surface-variant/60
                                  focus:outline-none focus:border-primary" />
                <input value={appSecret} onChange={(e) => setAppSecret(e.target.value)}
                       type="password"
                       placeholder={app.has_secret ? 'App Secret (saved — retype to change)' : 'App Secret'}
                       autoComplete="off"
                       className="w-full px-3 py-2 bg-background border border-outline/50
                                  rounded-lg text-[13px] text-on-surface
                                  placeholder:text-on-surface-variant/60
                                  focus:outline-none focus:border-primary" />
                <input value={verifyToken} onChange={(e) => setVerifyToken(e.target.value)}
                       type="password"
                       placeholder={app.has_verify_token
                         ? 'Verify Token (saved — retype to change)'
                         : 'Verify Token — invent any long random string'}
                       autoComplete="off"
                       className="w-full px-3 py-2 bg-background border border-outline/50
                                  rounded-lg text-[13px] text-on-surface
                                  placeholder:text-on-surface-variant/60
                                  focus:outline-none focus:border-primary" />
              </div>

              <button type="button" onClick={saveApp} disabled={saving}
                      className="px-4 py-2 rounded-lg bg-surface-container-high
                                 text-on-surface text-[13px] font-semibold
                                 hover:opacity-90 disabled:opacity-50">
                {saving ? 'Saving…' : 'Save app details'}
              </button>

              {app.webhook_url && (
                <div className="pt-2 border-t border-outline/20 space-y-1.5">
                  <div className="text-[11px] font-semibold uppercase tracking-wider
                                  text-on-surface-variant">
                    Step 2 — paste this into your app's Messenger → Webhooks
                  </div>
                  <div className="flex items-center gap-2">
                    <code className="flex-1 text-[11.5px] text-on-surface break-all
                                     bg-surface-container px-2.5 py-2 rounded-md">
                      {app.webhook_url}
                    </code>
                    <button type="button" onClick={copyWebhook}
                            className="shrink-0 p-2 rounded-md bg-surface-container
                                       hover:bg-surface-container-high" title="Copy">
                      {copied ? <Check size={13} className="text-green" />
                              : <Copy size={13} className="text-on-surface-variant" />}
                    </button>
                  </div>
                  <p className="text-[11.5px] text-on-surface-variant">
                    Use your Verify Token there, and subscribe to{' '}
                    <strong>messages</strong> and <strong>messaging_postbacks</strong>.
                    This URL is yours alone — don't share it.
                  </p>
                </div>
              )}
            </div>
          </details>

          <div className="space-y-2">
            <label htmlFor="fb-page-token"
                   className="block text-[11px] font-semibold uppercase tracking-wider
                              text-on-surface-variant">
              Step 3 — Page access token
            </label>
            <input
              id="fb-page-token"
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="EAAG… paste your Page access token"
              autoComplete="off"
              className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg
                         text-[13px] text-on-surface placeholder:text-on-surface-variant/60
                         focus:outline-none focus:border-primary transition-colors"
            />
            <div className="flex items-center gap-2 flex-wrap">
              <button type="button" onClick={connect} disabled={saving || !token.trim()}
                      className="px-4 py-2 rounded-lg bg-primary text-on-primary text-[13px]
                                 font-semibold hover:opacity-90 transition-opacity
                                 disabled:opacity-50">
                {saving ? 'Connecting…' : 'Connect Page'}
              </button>
              <span className="text-[11.5px] text-on-surface-variant">
                We check it with Facebook before saving.
              </span>
            </div>
          </div>

          {/* Collapsed by default: five steps in a console most owners have never
              opened is intimidating sitting above the field, and useless below it
              if they cannot find it. */}
          <div className="border-t border-outline/20 pt-3">
            <button type="button" onClick={() => setGuideOpen((v) => !v)}
                    className="flex items-center gap-1.5 text-[12.5px] font-medium
                               text-primary hover:underline">
              <ChevronDown size={14}
                           className={`transition-transform ${guideOpen ? '' : '-rotate-90'}`} />
              How do I get a Page access token?
            </button>

            {guideOpen && (
              <ol className="mt-3 space-y-3">
                {STEPS.map((step, i) => (
                  <li key={step.title} className="flex gap-2.5">
                    <span className="shrink-0 w-5 h-5 rounded-full bg-surface-container
                                     text-[11px] font-semibold text-on-surface-variant
                                     flex items-center justify-center mt-0.5">
                      {i + 1}
                    </span>
                    <div>
                      <div className="text-[12.5px] font-medium text-on-surface">
                        {step.title}
                      </div>
                      <div className="text-[12px] text-on-surface-variant mt-0.5 leading-relaxed">
                        {step.body}
                      </div>
                    </div>
                  </li>
                ))}
                <li className="text-[11.5px] text-on-surface-variant/80 pt-1">
                  Tokens can expire. If your Page stops answering, generate a new one
                  and paste it here again.{' '}
                  <a href="/help#connectors"
                     className="text-primary hover:underline inline-flex items-center gap-1">
                    Full guide <ExternalLink size={10} />
                  </a>
                </li>
              </ol>
            )}
          </div>
        </div>
      )}
    </SaaSCard>
  );
}
