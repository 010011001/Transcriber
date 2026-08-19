import { useState, useEffect } from 'react';
import { Code2, Copy, Check, RefreshCw, Webhook, ChevronDown, ChevronUp, Lock } from 'lucide-react';
import { SaaSCard } from '../components';
import WidgetManager from '../components/WidgetManager';
import { useAuth } from '../contexts/AuthContext';
import { api } from '../lib/api';
import { useToast } from '../contexts/ToastContext';
import { RATES, LIMITS, PLANS, planGate } from '../lib/plans';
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
  const [expandVoiceAi, setExpandVoiceAi] = useState(false);
  const [expandVoiceChat, setExpandVoiceChat] = useState(false);
  const [expandN8n, setExpandN8n] = useState(false);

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
            <p className="text-[13px] text-on-surface-variant">{apiGate.badge} — {apiGate.sentence} Voice/Chat AI is Pro only.</p>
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

              {/* Voice/Chat AI Assistant */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <button
                  onClick={() => setExpandVoiceAi(p => !p)}
                  className="w-full flex items-center justify-between px-3 py-2 bg-surface-container hover:bg-surface-container-high transition-colors"
                >
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-semibold text-primary bg-primary/10 px-1.5 py-0.5 rounded">POST</span>
                    <span className="text-[12px] font-mono text-on-surface">/api/v1/voice-ai/sessions…</span>
                    <span className="shrink-0 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider rounded bg-violet-100 text-violet-600">Voice/Chat AI · Pro</span>
                  </div>
                  {expandVoiceAi ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {expandVoiceAi && (
                  <div className="bg-surface p-3 space-y-2">
                    <p className="text-[11px] text-on-surface-variant">
                      Embed your account's configured Voice/Chat AI Assistant (your <span className="font-medium">voice</span> profile — same persona, knowledge, and guardrails as the in-app Voice/Chat AI Assistant) into your own product. A conversation is a session: start it, exchange turns, end it.
                    </p>
                    <div className="rounded border border-amber-300/50 bg-amber-500/10 px-3 py-2">
                      <p className="text-[11px] text-on-surface leading-relaxed">
                        <span className="font-semibold">What this is — and isn't.</span> This is a <span className="font-medium">turn-based request/response</span> API: you send one complete user utterance, and after a few seconds (speech-to-text → AI reply → voice synthesis) you get one complete reply back. It's built for embedded chat-style voice assistants. It is <span className="font-medium">not</span> real-time streaming — do not build live phone calls, meeting bots, or anything needing sub-second responses or mid-reply interruption on it.
                      </p>
                    </div>
                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">1 · Start a session</p>
                    <pre className="text-[11px] bg-surface-container rounded p-2 overflow-x-auto text-on-surface leading-relaxed">{`curl -X POST https://soundinked.com/api/v1/voice-ai/sessions \\
  -H "X-API-Key: sk_live_YOUR_KEY"

// → { "session_id": "…", "idle_timeout_seconds": 600,
//     "block_minutes": ${RATES.voiceBlockMinutes}, "credits_per_block": ${RATES.voiceCreditsPerBlock} }`}</pre>
                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">2 · Send turns (audio file or text)</p>
                    <pre className="text-[11px] bg-surface-container rounded p-2 overflow-x-auto text-on-surface leading-relaxed">{`curl -X POST https://soundinked.com/api/v1/voice-ai/sessions/SESSION_ID/turn \\
  -H "X-API-Key: sk_live_YOUR_KEY" \\
  -F "audio=@/path/to/utterance.wav"        # or: -F "text=What are your opening hours?"

// → { "user_text": "…", "reply_text": "…", "reply_audio_b64": "<base64 WAV>", "audio_format": "wav" }`}</pre>
                    <div className="rounded border border-outline/20 divide-y divide-outline/20">
                      <div className="flex gap-3 px-3 py-2">
                        <code className="text-[11px] text-primary w-24 shrink-0">audio</code>
                        <span className="text-[11px] text-on-surface-variant">file · one of audio/text · One complete user utterance (wav, mp3, m4a, webm…)</span>
                      </div>
                      <div className="flex gap-3 px-3 py-2">
                        <code className="text-[11px] text-primary w-24 shrink-0">text</code>
                        <span className="text-[11px] text-on-surface-variant">string · one of audio/text · Skip speech-to-text and send the utterance as text</span>
                      </div>
                      <div className="flex gap-3 px-3 py-2">
                        <code className="text-[11px] text-primary w-24 shrink-0">synthesize_audio</code>
                        <span className="text-[11px] text-on-surface-variant">bool · optional (default true) · Set false for a text-only reply (faster)</span>
                      </div>
                    </div>
                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">3 · End the session</p>
                    <pre className="text-[11px] bg-surface-container rounded p-2 overflow-x-auto text-on-surface leading-relaxed">{`curl -X POST https://soundinked.com/api/v1/voice-ai/sessions/SESSION_ID/end \\
  -H "X-API-Key: sk_live_YOUR_KEY"

// → { "duration_seconds": 312.4, "credits_used": 4, "turn_count": 5, "transcript_saved": true }
//    (312.4s = 5.2 min -> 2 started ${RATES.voiceBlockMinutes}-min blocks x ${RATES.voiceCreditsPerBlock} credits)`}</pre>
                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">Billing — how it actually works</p>
                    <ul className="text-[11px] text-on-surface-variant list-disc pl-4 space-y-1">
                      <li><span className="font-medium text-on-surface">Rate:</span> {RATES.voiceCreditsPerBlock} credits per <em>started</em> {RATES.voiceBlockMinutes}-minute block of elapsed session time (wall clock from start to end) — identical to the in-app Voice/Chat AI Assistant. Turns are not billed individually, so a session left open costs the same as one being used.</li>
                      <li><span className="font-medium text-on-surface">If your app crashes or you forget to call end:</span> a session with no activity for 10 minutes is ended automatically, billed up to your <em>last activity</em> (not the idle time), and its transcript saved — exactly as if you had called <code className="text-primary">/end</code> then.</li>
                      <li><span className="font-medium text-on-surface">Testing is free:</span> a session ended with zero user turns is discarded — no charge, no transcript.</li>
                      <li>Every real conversation appears on the account's Transcripts page under the <span className="font-medium">Voice/Chat AI Assistant</span> tab, same as browser sessions.</li>
                    </ul>
                    <p className="text-[11px] text-on-surface-variant">Requires a <span className="font-medium">Pro</span> plan (same gate as the in-app Voice/Chat AI Assistant) plus API access, and at least 1 credit to start a session.</p>
                  </div>
                )}
              </div>

              {/* Voice/Chat AI Assistant from n8n — a worked recipe for the most common ask:
                  bridging the session API to an external chat channel. */}
              <div className="rounded-lg border border-outline/20 overflow-hidden">
                <button
                  onClick={() => setExpandN8n(p => !p)}
                  className="w-full flex items-center justify-between px-3 py-2 bg-surface-container hover:bg-surface-container-high transition-colors"
                >
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-semibold text-on-surface-variant bg-surface-container-high px-1.5 py-0.5 rounded">RECIPE</span>
                    <span className="text-[12px] font-mono text-on-surface">Voice/Chat AI Assistant from n8n</span>
                  </div>
                  {expandN8n ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                </button>
                {expandN8n && (
                  <div className="bg-surface p-3 space-y-2">
                    <p className="text-[11px] text-on-surface-variant">
                      Connect the session API above to any chatbot that can send you a message and accept one back (Telegram, Slack, a website widget). n8n holds the session and does the format conversion.
                    </p>

                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">1 · Store the key as a credential</p>
                    <p className="text-[11px] text-on-surface-variant">
                      <span className="font-medium text-on-surface">Credentials → New → Header Auth.</span> Name <code className="text-primary">X-API-Key</code>, value your key. Every HTTP Request node below uses <span className="font-medium">Generic Credential Type → Header Auth</span>, so the key never sits in a node body.
                    </p>

                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">2 · Open a session, once per conversation</p>
                    <p className="text-[11px] text-on-surface-variant">
                      Sessions hold the conversation history, so reuse one per chat rather than one per message. Save <code className="text-primary">session_id</code> against the chat ID (workflow static data for a prototype, Redis or a table for production). Treat a stored ID older than <code className="text-primary">idle_timeout_seconds</code> as stale and open a new one.
                    </p>

                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">3 · Send the turn</p>
                    <pre className="text-[11px] bg-surface-container rounded p-2 overflow-x-auto text-on-surface leading-relaxed">{`HTTP Request · POST
https://soundinked.com/api/v1/voice-ai/sessions/{{ $json.session_id }}/turn

Body Content Type:  Form-Data (multipart)     <- not JSON
  text              = {{ $json.message }}      # or a File field named "audio"
  synthesize_audio  = true                     # false for text-only, much faster`}</pre>
                    <div className="rounded border border-amber-300/50 bg-amber-500/10 px-3 py-2">
                      <p className="text-[11px] text-on-surface leading-relaxed">
                        <span className="font-semibold">Raise this node's timeout to 60000 ms.</span> A turn runs speech-to-text → model → voice synthesis, so several seconds is normal and n8n's default will abort a perfectly healthy request.
                      </p>
                    </div>

                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">4 · Convert the reply and send it back</p>
                    <p className="text-[11px] text-on-surface-variant">
                      <code className="text-primary">reply_text</code> can go straight back. For voice, add <span className="font-medium text-on-surface">Convert to File → Base64 to File</span> with source property <code className="text-primary">reply_audio_b64</code>. Synthesis is best-effort, so handle <code className="text-primary">reply_audio_b64</code> being <code className="text-primary">null</code> by falling back to the text instead of failing the run.
                    </p>

                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">5 · Close the session</p>
                    <p className="text-[11px] text-on-surface-variant">
                      Billing and the saved transcript both happen at <code className="text-primary">/end</code>, so close on a "bye" intent, on widget close, or via a scheduled sweep — then clear the stored ID. Skipping it isn't a leak (the idle timeout closes and bills it for you), you just lose control of when.
                    </p>

                    <p className="text-[11px] font-medium text-on-surface-variant mt-1">Watch out for</p>
                    <ul className="text-[11px] text-on-surface-variant list-disc pl-4 space-y-1">
                      <li><span className="font-medium text-on-surface">Wall-clock billing.</span> A session left open across a slow chat costs the same as one in active use — close on idle rather than holding one open per user all day.</li>
                      <li><span className="font-medium text-on-surface">Rate limits.</span> {LIMITS.apiPerMinute.pro}/min and {LIMITS.apiPerDay.pro}/day on {PLANS.pro.name} cover every endpoint together, and each turn counts — a busy bot hits the daily ceiling before the credit ceiling.</li>
                      <li><span className="font-medium text-on-surface">403 on a Creator key.</span> API access is {PLANS.creator.name}+, but the Voice/Chat AI Assistant endpoints are {PLANS.pro.name} only.</li>
                      <li><span className="font-medium text-on-surface">404 mid-conversation.</span> Your stored session went stale or was already ended — open a new one.</li>
                    </ul>
                    <p className="text-[11px] text-on-surface-variant">
                      Note: there is no standalone text-to-speech endpoint — synthesis is only available inside a Voice/Chat AI Assistant turn. If you want an external bot to be the brain and SoundInked to be only the voice, that isn't supported yet.
                    </p>
                  </div>
                )}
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

              {/* Voice/Chat AI toggle. Its own switch rather than riding on the
                  transcript one: piping file transcriptions into a workflow must
                  not silently start delivering every website chat too. */}
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-[13px] text-on-surface">Voice/Chat AI conversations</p>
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
                      Fires when a Voice/Chat AI conversation ends — both your own spoken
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
