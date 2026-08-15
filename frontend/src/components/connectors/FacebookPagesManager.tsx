import { useEffect, useState } from 'react';
import { MessagesSquare, Trash2, Loader2, ChevronDown, ExternalLink, Copy, Check, AlertCircle } from 'lucide-react';
import { SaaSCard } from '../index';
import { api } from '../../lib/api';
import { useToast } from '../../contexts/ToastContext';

/** Connect a Facebook Page so the assistant answers its messages.
 *
 * EVERY CUSTOMER BRINGS THEIR OWN FACEBOOK APP. Meta only gates messaging
 * Pages you do NOT own, so an owner who creates their own app and points it at
 * their own Page needs no App Review, no business verification and no waiting.
 * That was a deliberate product decision over pursuing platform approval.
 *
 * There is deliberately no "Sign in with Facebook" button. It would only work
 * for people holding a role on OUR app, so a customer clicking it would get a
 * permissions error with nothing explaining why — worse than not offering it.
 *
 * The setup is four ordered steps and the ORDER MATTERS: the webhook URL does
 * not exist until the app details are saved, so anyone who wanders off to
 * Facebook first has to come back. The UI numbers them for that reason.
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
    title: 'Create a free Facebook app',
    body: (
      <>
        <a href="https://developers.facebook.com/apps" target="_blank" rel="noreferrer"
           className="text-primary hover:underline">developers.facebook.com/apps</a>{' '}
        → <strong>Create App</strong> → pick <strong>Other</strong>, then{' '}
        <strong>Business</strong>. It's free and there's no approval to wait for —
        because you own both the app and the Page, Facebook doesn't need to review
        anything.
      </>
    ),
  },
  {
    title: 'Add Messenger to it',
    body: <>In the app: <strong>Add Product</strong> → <strong>Messenger</strong> → Set up.</>,
  },
  {
    title: 'Copy your App ID and Secret into Step 1 above',
    body: (
      <>
        Both are under <strong>App Settings → Basic</strong> (click <em>Show</em> for the
        secret). Save, and your webhook URL and Verify Token both appear below — we
        issue the token, so there is nothing for you to invent.
      </>
    ),
  },
  {
    title: 'Paste that webhook URL back into Facebook',
    body: (
      <>
        Messenger → Settings → <strong>Webhooks</strong> → Add Callback URL. Copy both
        the URL and the Verify Token from step 2 — they must match exactly. Then{' '}
        <strong>Add Subscriptions</strong> and tick <strong>messages</strong> and{' '}
        <strong>messaging_postbacks</strong> — nothing else.
        <br /><br />
        When you generate the Page token, also tick{' '}
        <strong>pages_read_engagement</strong>. Without it Facebook won't tell us your
        Page's name, and the card below — and every saved transcript — shows the Page
        number instead. Add it later and the name fills itself in.
      </>
    ),
  },
  {
    title: 'Generate a Page access token',
    body: (
      <>
        Still in Messenger → Settings → <strong>Access Tokens</strong> →{' '}
        <strong>Add or Remove Pages</strong>, pick your Page, then{' '}
        <strong>Generate Token</strong>. Copy the whole thing into Step 3 above. You must
        be an <strong>admin</strong> of that Page.
      </>
    ),
  },
  {
    title: 'Message your own Page to test',
    body: (
      <>
        Your app starts in <strong>Development</strong> mode, so only people with a role
        on it can reach the bot. Message from the account that created the app, or add
        someone under <strong>App Roles → Testers</strong> first. Switch the app to{' '}
        <strong>Live</strong> when you want real customers to get replies.
      </>
    ),
  },
];

/** One visual frame for all three steps.
 *
 * The first draft used a <details> for step 1 and a bare <label> for step 3,
 * so they read as unrelated widgets — and step 2 lived INSIDE step 1, which is
 * why the card jumped from "Step 1" straight to "STEP 3" and looked broken.
 * Same shell, same casing, done state visible at a glance.
 */
function Step({ n, title, done, children }: {
  n: number; title: string; done?: boolean; children: React.ReactNode;
}) {
  return (
    <div className="rounded-lg border border-outline/25 overflow-hidden">
      <div className="flex items-center gap-2.5 px-3.5 py-2.5 bg-surface-container/40">
        <span className={`shrink-0 w-5 h-5 rounded-full text-[11px] font-bold
                          flex items-center justify-center
                          ${done ? 'bg-green/15 text-green'
                                 : 'bg-surface-container-high text-on-surface-variant'}`}>
          {done ? '✓' : n}
        </span>
        <span className="text-[13px] font-semibold text-on-surface">{title}</span>
      </div>
      <div className="px-3.5 py-3 space-y-3">{children}</div>
    </div>
  );
}

export default function FacebookPagesManager() {
  const { showError, showSuccess } = useToast();
  const [pages, setPages] = useState<Page[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [token, setToken] = useState('');
  const [saving, setSaving] = useState(false);
  const [guideOpen, setGuideOpen] = useState(false);
  const [app, setApp] = useState<any>({});
  const [ownAppId, setOwnAppId] = useState('');
  const [appSecret, setAppSecret] = useState('');
  const [copied, setCopied] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<any>(null);
  const [tokenCopied, setTokenCopied] = useState(false);
  const [regenerating, setRegenerating] = useState(false);

  const load = async () => {
    try {
      const res = await api.get('/api/messenger/pages');
      setPages(res.data?.pages || []);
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

  const saveApp = async () => {
    if (!ownAppId.trim()) { showError('App ID is needed.'); return; }
    if (!app.has_secret && !appSecret.trim()) {
      showError('App Secret is needed — find it under App Settings → Basic.');
      return;
    }
    setSaving(true);
    try {
      // A blank App Secret means "keep the saved one", so correcting an App ID
      // no longer means fetching the Secret out of Facebook again.
      await api.post('/api/messenger/app', {
        app_id: ownAppId.trim(),
        ...(appSecret.trim() ? { app_secret: appSecret.trim() } : {}),
      });
      showSuccess('Saved. Your webhook URL and Verify Token are below.');
      setAppSecret('');
      await load();
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not save those details.');
    } finally {
      setSaving(false);
    }
  };

  const copyToken = async () => {
    try {
      await navigator.clipboard.writeText(app.verify_token || '');
      setTokenCopied(true);
      setTimeout(() => setTokenCopied(false), 1800);
    } catch {
      showError('Could not copy — select and copy it manually.');
    }
  };

  // Rotating breaks the Facebook side until the new value is pasted over
  // there, so it asks first rather than being a one-click trap.
  const regenerateToken = async () => {
    if (!window.confirm(
      'Issue a new Verify Token?\n\nYour Facebook webhook will stop working '
      + 'until you paste the new one into Facebook and press Verify and save.')) return;
    setRegenerating(true);
    try {
      await api.post('/api/messenger/app/verify-token', {});
      showSuccess('New Verify Token issued. Paste it into Facebook now.');
      setTestResult(null);
      await load();
    } catch (e: any) {
      showError(e?.response?.data?.detail?.message || 'Could not issue a new token.');
    } finally {
      setRegenerating(false);
    }
  };

  // Meta answers every failure with the same sentence, so the only way to know
  // which one you have hit is to perform its handshake ourselves and report the
  // real cause. Deliberately re-runs against the live URL rather than trusting
  // what is on screen.
  const testWebhook = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const res = await api.post('/api/messenger/app/test', {});
      setTestResult(res.data);
    } catch (e: any) {
      setTestResult({ ok: false,
        problem: e?.response?.data?.detail?.message || 'Could not run the test.' });
    } finally {
      setTesting(false);
    }
  };

  const copyWebhook = async () => {
    try {
      await navigator.clipboard.writeText(app.webhook_url);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      showError('Could not copy — select and copy it manually.');
    }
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

          {/* Bring your own Facebook app. Needs no App Review, because the
              customer owns both the app and the Page — Meta only gates
              messaging Pages you do NOT own. */}
          <Step n={1} title="Your Facebook app" done={!!app.app_id}>
            <p className="text-[12px] text-on-surface-variant">
              Create a free app at{' '}
              <a href="https://developers.facebook.com/apps" target="_blank" rel="noreferrer"
                 className="text-primary hover:underline">developers.facebook.com</a>, add the
              Messenger product, then copy its details here. You own the app, so Facebook
              needs no review.
            </p>
            <div className="grid gap-2">
              <input value={ownAppId} onChange={(e) => setOwnAppId(e.target.value)}
                     placeholder="App ID (all digits)" autoComplete="off"
                     className="w-full px-3 py-2 bg-background border border-outline/50
                                rounded-lg text-[13px] text-on-surface
                                placeholder:text-on-surface-variant/60
                                focus:outline-none focus:border-primary" />
              <input value={appSecret} onChange={(e) => setAppSecret(e.target.value)}
                     type="password" autoComplete="off"
                     placeholder={app.has_secret ? 'App Secret — saved, retype to change' : 'App Secret'}
                     className="w-full px-3 py-2 bg-background border border-outline/50
                                rounded-lg text-[13px] text-on-surface
                                placeholder:text-on-surface-variant/60
                                focus:outline-none focus:border-primary" />
            </div>
            {appSecret && (
              <p className="flex items-center gap-1.5 text-[11.5px] text-amber">
                <AlertCircle size={12} className="shrink-0" />
                Not saved yet — press the button below.
              </p>
            )}
            <button type="button" onClick={saveApp} disabled={saving}
                    className="px-4 py-2 rounded-lg bg-surface-container-high text-on-surface
                               text-[13px] font-semibold hover:opacity-90 disabled:opacity-50">
              {saving ? 'Saving…' : app.app_id ? 'Update app details' : 'Save app details'}
            </button>
          </Step>

          {/* Always shown, even before it exists — a step that appears out of
              nowhere is why the card looked like it skipped from 1 to 3. */}
          <Step n={2} title="Tell Facebook where to send messages" done={!!app.webhook_url}>
            {app.webhook_url ? (
              <>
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
                <p className="text-[12px] text-on-surface-variant">
                  In your app: Messenger → Settings → <strong>Webhooks</strong> → Add Callback
                  URL. Paste this, use the same Verify Token, and subscribe to{' '}
                  <strong>messages</strong> and <strong>messaging_postbacks</strong>. This URL
                  is yours alone.
                </p>

                <div className="grid gap-1.5">
                  <label className="text-[12px] font-medium text-on-surface">
                    Verify Token
                  </label>
                  <p className="text-[11.5px] text-on-surface-variant">
                    We issue this for you — Facebook doesn't. Copy it across exactly
                    as shown; both sides have to hold the identical value.
                  </p>
                  <div className="flex items-center gap-2">
                    <code className="flex-1 text-[11.5px] text-on-surface break-all
                                     bg-surface-container px-2.5 py-2 rounded-md">
                      {app.verify_token || '—'}
                    </code>
                    <button type="button" onClick={copyToken}
                            className="shrink-0 p-2 rounded-md bg-surface-container
                                       hover:bg-surface-container-high" title="Copy">
                      {tokenCopied ? <Check size={13} className="text-green" />
                                   : <Copy size={13} className="text-on-surface-variant" />}
                    </button>
                  </div>
                  <button type="button" onClick={regenerateToken} disabled={regenerating}
                          className="justify-self-start text-[11.5px] text-on-surface-variant
                                     underline hover:text-on-surface disabled:opacity-50">
                    {regenerating ? 'Issuing…' : 'Generate a new one'}
                  </button>
                </div>

                <div className="flex items-center gap-2 flex-wrap">
                  <button type="button" onClick={testWebhook} disabled={testing}
                          className="px-3 py-1.5 rounded-lg bg-surface-container-high
                                     text-on-surface text-[12px] font-semibold
                                     hover:opacity-90 disabled:opacity-50">
                    {testing ? 'Testing…' : 'Test this webhook'}
                  </button>
                  <span className="text-[11.5px] text-on-surface-variant">
                    Checks it the way Facebook will, before you paste it over there.
                  </span>
                </div>

                {testResult && (
                  <div className={`flex gap-2 px-3 py-2.5 rounded-lg text-[12px] leading-relaxed
                                   ${testResult.ok
                                     ? 'bg-green/10 text-green'
                                     : 'bg-error/10 text-error'}`}>
                    {testResult.ok ? <Check size={14} className="shrink-0 mt-0.5" />
                                   : <AlertCircle size={14} className="shrink-0 mt-0.5" />}
                    <span>{testResult.ok ? testResult.message : testResult.problem}</span>
                  </div>
                )}
              </>
            ) : (
              <p className="text-[12px] text-on-surface-variant">
                Your personal webhook URL appears here once you've saved step 1.
              </p>
            )}
          </Step>

          <Step n={3} title="Connect your Page" done={pages.length > 0}>
            <p className="text-[12px] text-on-surface-variant">
              In Messenger → Settings → <strong>Access Tokens</strong>, add your Page,
              then <strong>Generate Token</strong> and paste it here.
            </p>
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
          </Step>

          {/* Collapsed by default: five steps in a console most owners have never
              opened is intimidating sitting above the field, and useless below it
              if they cannot find it. */}
          <div className="border-t border-outline/20 pt-3">
            <button type="button" onClick={() => setGuideOpen((v) => !v)}
                    className="flex items-center gap-1.5 text-[12.5px] font-medium
                               text-primary hover:underline">
              <ChevronDown size={14}
                           className={`transition-transform ${guideOpen ? '' : '-rotate-90'}`} />
Full setup guide — six steps, about 15 minutes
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
                  <strong>Order matters:</strong> the webhook URL doesn't exist until you
                  save Step 1, so do these in sequence. If your Page stops answering
                  later, the usual cause is an expired token — generate a new one and
                  paste it in again.{' '}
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
