import { useState, useEffect } from 'react';
import { Code2, Copy, Check, RefreshCw, Webhook, ChevronDown, ChevronUp, Lock } from 'lucide-react';
import { SaaSCard } from '../components';
import WidgetManager from '../components/WidgetManager';
import { useAuth } from '../contexts/AuthContext';
import { api } from '../lib/api';
import { useToast } from '../contexts/ToastContext';
import { planGate } from '../lib/plans';
import { UPLOAD } from '../lib/plans';

export default function Developer() {
  const { user, loading } = useAuth();
  const { showToast, showSuccess } = useToast();

  // 2026-07-16 tiers: API access is Creator/Pro (or active trial). Prefer the
  // backend's access_summary when present so the gate can't drift.
  const isApiLocked = user?.access_summary?.api_access !== undefined
    ? !user.access_summary.api_access
    : (!['creator', 'pro'].includes(user?.subscription_tier || '') &&
       !(user?.subscription_tier === 'free' && user?.trial_ends_at &&
         new Date(user.trial_ends_at) > new Date()));

  // Names the plan they need relative to the one they hold — a Starter
  // subscriber sees "Creator plan required", not "paid plan required".
  const apiGate = planGate('api_access', user?.subscription_tier);

  // API Key state
  const [apiKeyInfo, setApiKeyInfo] = useState<{ has_key: boolean; key_prefix?: string; created_at?: string; last_used_at?: string } | null>(null);
  const [generatedKey, setGeneratedKey] = useState('');
  const [keyLoading, setKeyLoading] = useState(false);
  const [copied, setCopied] = useState(false);

  // Webhook state
  const [webhookConfig, setWebhookConfig] = useState({
    webhook_url: '',
    webhook_transcript_enabled: false,
    webhook_live_enabled: false,
    webhook_voice_chat_enabled: false,
  });
  const [webhookSaving, setWebhookSaving] = useState(false);

  // Docs expand state
  const [expandTranscript, setExpandTranscript] = useState(false);
  const [expandLive, setExpandLive] = useState(false);
  const [expandUrl, setExpandUrl] = useState(false);
  const [expandFile, setExpandFile] = useState(false);
  const [expandHistory, setExpandHistory] = useState(false);
  const [expandStatus, setExpandStatus] = useState(false);
  const [expandFailedWebhook, setExpandFailedWebhook] = useState(false);
  const [expandVoiceChat, setExpandVoiceChat] = useState(false);

  useEffect(() => {
    if (loading) return;        // auth not resolved yet
    if (isApiLocked) return;    // free/trial — no API access
    const load = async () => {
      try {
        const key = await api.get('/auth/api-keys/info');
        setApiKeyInfo(key.data);
      } catch { /* no key yet */ }
      try {
        const wh = await api.get('/api/v1/settings/webhook');
        setWebhookConfig({
          webhook_url: wh.data.webhook_url || '',
          webhook_transcript_enabled: wh.data.webhook_transcript_enabled || false,
          webhook_live_enabled: wh.data.webhook_live_enabled || false,
          webhook_voice_chat_enabled: wh.data.webhook_voice_chat_enabled || false,
        });
      } catch { /* non-fatal */ }
    };
    load();
  }, [loading, isApiLocked]);

  const handleGenerateKey = async () => {
    setKeyLoading(true);
    try {
      const res = await api.post('/auth/api-keys/generate', {});
      setGeneratedKey(res.data.key);
      setApiKeyInfo({ has_key: true, key_prefix: res.data.prefix, created_at: new Date().toISOString() });
    } catch {
      showToast({ type: 'error', message: 'Failed to generate API key' });
    } finally {
      setKeyLoading(false);
    }
  };

  const handleCopy = (text: string) => {
    navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleSaveWebhook = async () => {
    if (webhookConfig.webhook_url && !webhookConfig.webhook_url.startsWith('https://')) {
      showToast({ type: 'error', message: 'Webhook URL must start with https://' });
      return;
    }
    setWebhookSaving(true);
    try {
      await api.post('/api/v1/settings/webhook', webhookConfig);
      showSuccess('Webhook settings saved');
    } catch {
      showToast({ type: 'error', message: 'Failed to save webhook settings' });
    } finally {
      setWebhookSaving(false);
    }
  };

  const transcriptPayload = `{
  "event": "transcription.completed",
  "timestamp": 1716000000,
  "task_id": "abc123",
  "source_name": "My Video",
  "source_url": "https://youtube.com/watch?v=...",
  "transcript": "Full transcript text here...",
  "duration_seconds": 120,
  "groq_tokens": 4800
}`;

  const livePayload = `{
  "event": "live.saved",
  "timestamp": 1716000000,
  "task_id": "xyz789",
  "transcript": "Full live transcript text here...",
  "duration_seconds": 95,
  "segment_count": 12
}`;

  const voiceChatPayload = `{
  "event": "voice_chat.saved",
  "timestamp": 1716000000,
  "transcript_id": "widget-2e47fc89976fa0db",
  "source_type": "widget_chat",        // or "voice_ai"
  "title": "Website chat — Jul 27, 2026",
  "duration_seconds": 84.2,
  "credits_used": 1.0,
  "turn_count": 3,
  "turns": [
    { "role": "assistant", "start": 0, "end": 0, "text": "Hi, you've reached Bright Smile Dental. How can I help?" },
    { "role": "user",      "start": 0, "end": 0, "text": "How much is a check-up?" },
    { "role": "assistant", "start": 0, "end": 0, "text": "A check-up is $60-$90..." }
  ]
}`;

  const verifySnippet = `import hmac, hashlib

def verify(secret, payload_bytes, signature_header):
    expected = "sha256=" + hmac.new(
        secret.encode(), payload_bytes, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)`;

  return (
    <div className="max-w-2xl mx-auto px-4 py-8 space-y-6">
      <div>
        <h1 className="text-[20px] font-semibold text-on-surface">Integration</h1>
        <p className="text-[13px] text-on-surface-variant mt-1">
          Put your assistant on your website, or call SoundInked from your own code
        </p>
      </div>

      {/* Website assistant first: it is the one thing here that needs no code,
          so it should not sit below an API-key card most people will skip. */}
      <WidgetManager />

      {/* Calendars and webhooks MOVED to /connectors. They were never developer
          work — connecting Cal.com is something a dentist does — and burying
          them under an API-key heading aimed them at the wrong audience. This
          page keeps only what genuinely belongs to a developer: the embed
          snippet and the API key. */}

      {/* API Access */}
      <SaaSCard className="p-5">
        <div className="flex items-center gap-2 mb-4">
          <Code2 size={16} className="text-on-surface-variant" />
          <h3 className="text-[14px] font-semibold text-on-surface">API Access</h3>
        </div>

        {isApiLocked ? (
          <div className="flex items-center gap-3 p-3 rounded-lg bg-surface-container">
            <Lock size={14} className="text-on-surface-variant shrink-0" />
            <p className="text-[13px] text-on-surface-variant">{apiGate.badge} — {apiGate.sentence} Chat Assistant API and website publishing require Pro; private dashboard chat starts on Starter.</p>
          </div>
        ) : (
          <div className="space-y-4">
            <p className="text-[13px] text-on-surface-variant">
              Use your API key to transcribe via HTTP requests. Keep it secret.
            </p>

            {generatedKey && (
              <div className="p-3 rounded-lg bg-yellow-500/10 border border-yellow-500/30">
                <p className="text-[11px] text-yellow-600 dark:text-yellow-400 mb-2 font-medium">
                  Copy this key now — it won't be shown again.
                </p>
                <div className="flex items-center gap-2">
                  <code className="flex-1 text-[12px] text-on-surface break-all">{generatedKey}</code>
                  <button onClick={() => handleCopy(generatedKey)} className="shrink-0 p-1.5 rounded-md bg-surface-container hover:bg-surface-container-high transition-colors">
                    {copied ? <Check size={13} className="text-green-500" /> : <Copy size={13} className="text-on-surface-variant" />}
                  </button>
                </div>
              </div>
            )}

            {apiKeyInfo?.has_key && !generatedKey && (
              <div className="p-3 rounded-lg bg-surface-container flex items-center justify-between">
                <div>
                  <p className="text-[13px] text-on-surface font-mono">{apiKeyInfo.key_prefix}••••••••••••••••</p>
                  <p className="text-[11px] text-on-surface-variant mt-0.5">
                    Created {apiKeyInfo.created_at ? new Date(apiKeyInfo.created_at).toLocaleDateString() : '—'}
                    {apiKeyInfo.last_used_at && ` · Last used ${new Date(apiKeyInfo.last_used_at).toLocaleDateString()}`}
                  </p>
                </div>
                <button onClick={() => handleCopy(apiKeyInfo.key_prefix + '...')} className="p-1.5 rounded-md hover:bg-surface-container-high transition-colors">
                  <Copy size={13} className="text-on-surface-variant" />
                </button>
              </div>
            )}

            {!apiKeyInfo?.has_key && !generatedKey && (
              <p className="text-[13px] text-on-surface-variant">No API key generated yet.</p>
            )}

            <button
              onClick={handleGenerateKey}
              disabled={keyLoading}
              className="flex items-center gap-2 text-[13px] px-4 py-2 rounded-lg bg-primary text-on-primary hover:bg-primary/90 transition-colors disabled:opacity-50"
            >
              <RefreshCw size={13} className={keyLoading ? 'animate-spin' : ''} />
              {apiKeyInfo?.has_key ? 'Regenerate key' : 'Generate key'}
            </button>

            {/* API Reference */}
            <div className="space-y-2 pt-2 border-t border-outline/20">
              <p className="text-[12px] font-medium text-on-surface-variant">API Reference</p>

              {/* Transcribe URL */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <button
                  onClick={() => setExpandUrl(p => !p)}
                  className="w-full flex items-center justify-between px-3 py-2 bg-surface-container hover:bg-surface-container-high transition-colors"
                >
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-semibold text-primary bg-primary/10 px-1.5 py-0.5 rounded">POST</span>
                    <span className="text-[12px] font-mono text-on-surface">/api/v1/transcribe/url</span>
                  </div>
                  {expandUrl ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {expandUrl && (
                  <div className="bg-surface p-3 space-y-2">
                    <p className="text-[11px] text-on-surface-variant">Transcribe any YouTube, podcast, or public video URL.</p>
                    <pre className="text-[11px] bg-surface-container rounded p-2 overflow-x-auto text-on-surface leading-relaxed">{`curl -X POST https://soundinked.com/api/v1/transcribe/url \\
  -H "X-API-Key: sk_live_YOUR_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"url": "https://youtube.com/watch?v=dQw4w9WgXcQ"}'`}</pre>
                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">Parameters</p>
                    <div className="rounded border border-outline/20 divide-y divide-outline/20">
                      <div className="flex gap-3 px-3 py-2">
                        <code className="text-[11px] text-primary w-16 shrink-0">url</code>
                        <span className="text-[11px] text-on-surface-variant">string · required · Public video or audio URL</span>
                      </div>
                      <div className="flex gap-3 px-3 py-2">
                        <code className="text-[11px] text-primary w-16 shrink-0">source_name</code>
                        <span className="text-[11px] text-on-surface-variant">string · optional · Custom label for this transcript</span>
                      </div>
                    </div>
                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">Response</p>
                    <pre className="text-[11px] bg-surface-container rounded p-2 overflow-x-auto text-on-surface leading-relaxed">{`{
    "status": "processing",
    "task_id": "abc123",
    "source_name": "My recording",
    "estimated_seconds": 45
}`}</pre>
                    <p className="text-[11px] text-on-surface-variant">Poll <code className="text-primary">GET /api/v1/status/{'{task_id}'}</code> until <code className="text-primary">status</code> is <code className="text-primary">completed</code> to get the transcript.</p>
                  </div>
                )}
              </div>

              {/* Transcribe File */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <button
                  onClick={() => setExpandFile(p => !p)}
                  className="w-full flex items-center justify-between px-3 py-2 bg-surface-container hover:bg-surface-container-high transition-colors"
                >
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-semibold text-primary bg-primary/10 px-1.5 py-0.5 rounded">POST</span>
                    <span className="text-[12px] font-mono text-on-surface">/api/v1/transcribe/file</span>
                  </div>
                  {expandFile ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {expandFile && (
                  <div className="bg-surface p-3 space-y-2">
                    <p className="text-[11px] text-on-surface-variant">Upload an audio or video file for transcription. Max {UPLOAD.label}.</p>
                    <pre className="text-[11px] bg-surface-container rounded p-2 overflow-x-auto text-on-surface leading-relaxed">{`curl -X POST https://soundinked.com/api/v1/transcribe/file \\
  -H "X-API-Key: sk_live_YOUR_KEY" \\
  -F "file=@/path/to/audio.mp3" \\
  -F "source_name=My Recording"`}</pre>
                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">Parameters</p>
                    <div className="rounded border border-outline/20 divide-y divide-outline/20">
                      <div className="flex gap-3 px-3 py-2">
                        <code className="text-[11px] text-primary w-16 shrink-0">file</code>
                        <span className="text-[11px] text-on-surface-variant">file · required · Audio or video file (mp3, mp4, wav, m4a, webm…)</span>
                      </div>
                      <div className="flex gap-3 px-3 py-2">
                        <code className="text-[11px] text-primary w-16 shrink-0">source_name</code>
                        <span className="text-[11px] text-on-surface-variant">string · optional · Custom label for this transcript</span>
                      </div>
                    </div>
                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">Response</p>
                    <pre className="text-[11px] bg-surface-container rounded p-2 overflow-x-auto text-on-surface leading-relaxed">{`{
    "status": "processing",
    "task_id": "abc125",
    "transcript": null,
    "estimated_seconds": 30
}`}</pre>
                  </div>
                )}
              </div>

              {/* Fetch History */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <button
                  onClick={() => setExpandHistory(p => !p)}
                  className="w-full flex items-center justify-between px-3 py-2 bg-surface-container hover:bg-surface-container-high transition-colors"
                >
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-semibold text-green-600 bg-green-500/10 px-1.5 py-0.5 rounded">GET</span>
                    <span className="text-[12px] font-mono text-on-surface">/api/v1/transcribe/history</span>
                  </div>
                  {expandHistory ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {expandHistory && (
                  <div className="bg-surface p-3 space-y-2">
                    <p className="text-[11px] text-on-surface-variant">List your transcript history. Append a task ID to fetch a single transcript.</p>
                    <pre className="text-[11px] bg-surface-container rounded p-2 overflow-x-auto text-on-surface leading-relaxed">{`# List all transcripts
curl https://soundinked.com/api/v1/transcribe/history \\
  -H "X-API-Key: sk_live_YOUR_KEY"

# Fetch a single transcript
curl https://soundinked.com/api/v1/transcribe/history/TASK_ID \\
  -H "X-API-Key: sk_live_YOUR_KEY"`}</pre>
                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">Response (single)</p>
                    <pre className="text-[11px] bg-surface-container rounded p-2 overflow-x-auto text-on-surface leading-relaxed">{`{
    "titles": [
        {
            "source_name": "My Video Title",
            "created_at": "2026-05-24T00:00:00.000Z"
        }
    ]
}`}</pre>
                  </div>
                )}
              </div>

              {/* Status endpoint */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <button
                  onClick={() => setExpandStatus(p => !p)}
                  className="w-full flex items-center justify-between px-3 py-2 bg-surface-container hover:bg-surface-container-high transition-colors"
                >
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-semibold text-green-600 bg-green-500/10 px-1.5 py-0.5 rounded">GET</span>
                    <span className="text-[12px] font-mono text-on-surface">/api/v1/status/{'{task_id}'}</span>
                  </div>
                  {expandStatus ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {expandStatus && (
                <div className="px-3 py-3 space-y-3">
                  <p className="text-[12px] text-on-surface-variant">Poll the status of a queued transcription.</p>
                  <div className="bg-surface-container rounded-lg p-3 font-mono text-[11px] text-on-surface whitespace-pre">
{`curl https://soundinked.com/api/v1/status/TASK_ID \\
  -H "X-API-Key: sk_live_YOUR_KEY"`}
                  </div>
                  <p className="text-[12px] text-on-surface-variant">Response</p>
                  <div className="bg-surface-container rounded-lg p-3 font-mono text-[11px] text-on-surface whitespace-pre">
{`// Processing:
{
  "task_id": "abc123",
  "status": "processing"
}

// Completed:
{
  "task_id": "abc123",
  "status": "completed",
  "transcript": "Full transcript text...",
  "source_name": "My Video",
  "duration_seconds": 120
}

// Failed:
{
  "task_id": "abc123",
  "status": "failed",
  "error": "Failed to download video"
}`}
                  </div>
                </div>
                )}
              </div>

              <div className="border border-outline/20 rounded-lg p-4 space-y-3">
                <h4 className="font-semibold">Chat Assistant API · Pro</h4>
                <p className="text-sm">Use your selected assistant, documents and connected actions from any text application. All requests use X-API-Key and JSON.</p>
                <pre className="text-xs whitespace-pre-wrap">{`POST /api/v1/chat/sessions
Content-Type: application/json
{ "profile_id": "YOUR_ASSISTANT_ID" }

POST /api/v1/chat/sessions/SESSION_ID/turn
{ "message": "What projects have you built?" }
// Returns reply, sources, credits_charged and ended.

POST /api/v1/chat/sessions/SESSION_ID/end`}</pre>
                <p className="text-sm">A conversation costs 1 credit, charged on the first successful reply. Opening an empty session is free. Ending saves its transcript; idle sessions are finalized automatically.</p>
                <p className="text-sm">For n8n or Make, keep the session_id per visitor, send the incoming message as JSON to /turn, and send the returned reply back to your chat channel. Start a new session after ended=true or a stale-session response.</p>
                <p className="text-xs">New voice sessions are retired. Existing /api/v1/voice-ai session turn/end URLs remain for settling earlier sessions. The voice_chat.saved webhook name remains supported for compatibility.</p>
              </div>
            </div>
          </div>
        )}
      </SaaSCard>

      {/* Webhooks */}
      <SaaSCard className="p-5">
        <div className="flex items-center gap-2 mb-4">
          <Webhook size={16} className="text-on-surface-variant" />
          <h3 className="text-[14px] font-semibold text-on-surface">Webhooks</h3>
        </div>

        {isApiLocked ? (
          <div className="flex items-center gap-3 p-3 rounded-lg bg-surface-container">
            <Lock size={14} className="text-on-surface-variant shrink-0" />
            <p className="text-[13px] text-on-surface-variant">Webhooks require a Creator or Pro plan.</p>
          </div>
        ) : (
          <div className="space-y-5">
            <p className="text-[13px] text-on-surface-variant">
              SoundInked will POST to your URL when events occur. All requests are signed with HMAC-SHA256.
            </p>

            <div>
              <label className="block text-[12px] text-on-surface-variant mb-1">Webhook URL</label>
              <input
                type="url"
                placeholder="https://your-app.com/webhook"
                value={webhookConfig.webhook_url}
                onChange={e => setWebhookConfig(prev => ({ ...prev, webhook_url: e.target.value }))}
                className="w-full text-[13px] bg-surface-container border border-outline/30 rounded-lg px-3 py-2 text-on-surface placeholder:text-on-surface-variant/50 focus:outline-none focus:border-primary/60"
              />
            </div>

            <div className="space-y-3">
              {/* Transcript toggle */}
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-[13px] text-on-surface">Transcripts</p>
                  <p className="text-[11px] text-on-surface-variant">Send completed transcripts</p>
                </div>
                <button
                  onClick={() => setWebhookConfig(prev => ({ ...prev, webhook_transcript_enabled: !prev.webhook_transcript_enabled }))}
                  className={`relative inline-flex items-center w-12 h-6 rounded-full transition-colors duration-200 focus:outline-none ${webhookConfig.webhook_transcript_enabled ? 'bg-primary' : 'bg-gray-300'}`}
                >
                  <span className={`inline-block w-5 h-5 bg-white rounded-full shadow-md transform transition-transform duration-200 ${webhookConfig.webhook_transcript_enabled ? 'translate-x-6' : 'translate-x-0.5'}`} />
                </button>
              </div>

              {/* Live toggle */}
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-[13px] text-on-surface">Live transcripts</p>
                  <p className="text-[11px] text-on-surface-variant">Send when live session stops</p>
                </div>
                <button
                  onClick={() => setWebhookConfig(prev => ({ ...prev, webhook_live_enabled: !prev.webhook_live_enabled }))}
                  className={`relative inline-flex items-center w-12 h-6 rounded-full transition-colors duration-200 focus:outline-none ${webhookConfig.webhook_live_enabled ? 'bg-primary' : 'bg-gray-300'}`}
                >
                  <span className={`inline-block w-5 h-5 bg-white rounded-full shadow-md transform transition-transform duration-200 ${webhookConfig.webhook_live_enabled ? 'translate-x-6' : 'translate-x-0.5'}`} />
                </button>
              </div>

              {/* Chat Assistant toggle. Its own switch rather than riding on the
                  transcript one: piping file transcriptions into a workflow must
                  not silently start delivering every website chat too. */}
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-[13px] text-on-surface">Chat Assistant conversations</p>
                  <p className="text-[11px] text-on-surface-variant">
                    Send when a voice session or website chat ends
                  </p>
                </div>
                <button
                  onClick={() => setWebhookConfig(prev => ({ ...prev, webhook_voice_chat_enabled: !prev.webhook_voice_chat_enabled }))}
                  className={`relative inline-flex items-center w-12 h-6 rounded-full transition-colors duration-200 focus:outline-none ${webhookConfig.webhook_voice_chat_enabled ? 'bg-primary' : 'bg-gray-300'}`}
                >
                  <span className={`inline-block w-5 h-5 bg-white rounded-full shadow-md transform transition-transform duration-200 ${webhookConfig.webhook_voice_chat_enabled ? 'translate-x-6' : 'translate-x-0.5'}`} />
                </button>
              </div>
            </div>

            <button
              onClick={handleSaveWebhook}
              disabled={webhookSaving}
              className="w-full text-[13px] py-2 rounded-lg bg-primary/10 text-primary hover:bg-primary/20 transition-colors disabled:opacity-50"
            >
              {webhookSaving ? 'Saving...' : 'Save webhook settings'}
            </button>

            {/* Payload docs */}
            <div className="space-y-2 pt-2 border-t border-outline/20">
              <p className="text-[12px] font-medium text-on-surface-variant">Payload reference</p>

              {/* transcription.completed */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <button
                  onClick={() => setExpandTranscript(p => !p)}
                  className="w-full flex items-center justify-between px-3 py-2 bg-surface-container hover:bg-surface-container-high transition-colors"
                >
                  <span className="text-[12px] font-mono text-on-surface">transcription.completed</span>
                  {expandTranscript ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {expandTranscript && (
                  <pre className="text-[11px] bg-surface p-3 overflow-x-auto text-on-surface leading-relaxed">{transcriptPayload}</pre>
                )}
              </div>

              {/* transcription.failed */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <button
                  onClick={() => setExpandFailedWebhook(p => !p)}
                  className="w-full flex items-center justify-between px-3 py-2 bg-surface-container hover:bg-surface-container-high transition-colors"
                >
                  <span className="text-[12px] font-mono text-on-surface">transcription.failed</span>
                  {expandFailedWebhook ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {expandFailedWebhook && (
                <div className="px-3 py-3">
                  <div className="bg-surface-container rounded-lg p-3 font-mono text-[11px] text-on-surface whitespace-pre">
{`{
  "event": "transcription.failed",
  "timestamp": 1716998400,
  "task_id": "abc123",
  "source_name": "My Video",
  "error": "Failed to download video",
  "error_type": "DownloaderError"
}`}
                  </div>
                </div>
                )}
              </div>

              {/* live.saved */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <button
                  onClick={() => setExpandLive(p => !p)}
                  className="w-full flex items-center justify-between px-3 py-2 bg-surface-container hover:bg-surface-container-high transition-colors"
                >
                  <span className="text-[12px] font-mono text-on-surface">live.saved</span>
                  {expandLive ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {expandLive && (
                  <pre className="text-[11px] bg-surface p-3 overflow-x-auto text-on-surface leading-relaxed">{livePayload}</pre>
                )}
              </div>

              {/* voice_chat.saved — one event for BOTH surfaces, with
                  source_type telling them apart, so a workflow can branch on it
                  without needing two webhook URLs. */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <button
                  onClick={() => setExpandVoiceChat(p => !p)}
                  className="w-full flex items-center justify-between px-3 py-2 bg-surface-container hover:bg-surface-container-high transition-colors"
                >
                  <span className="text-[12px] font-mono text-on-surface">voice_chat.saved</span>
                  {expandVoiceChat ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {expandVoiceChat && (
                  <div>
                    <p className="text-[11px] text-on-surface-variant px-3 pt-2">
                      Fires when a Chat Assistant conversation ends — your own typed
                      sessions and website chats. <code>source_type</code> is{' '}
                      <code>voice_ai</code> or <code>widget_chat</code>, so an n8n or Make
                      workflow can branch on it.
                    </p>
                    <pre className="text-[11px] bg-surface p-3 overflow-x-auto text-on-surface leading-relaxed">{voiceChatPayload}</pre>
                  </div>
                )}
              </div>

              {/* Signature verification */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <div className="px-3 py-2 bg-surface-container">
                  <span className="text-[12px] font-mono text-on-surface">Verify signature (Python)</span>
                </div>
                <pre className="text-[11px] bg-surface p-3 overflow-x-auto text-on-surface leading-relaxed">{verifySnippet}</pre>
              </div>
            </div>
          </div>
        )}
      </SaaSCard>
    </div>
  );
}
