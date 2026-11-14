import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AudioLines, Mic, Square, Loader2, Lock, Volume2, Globe, ChevronRight } from 'lucide-react';
import { planGate } from '../lib/plans';
import { useAuth } from '../contexts/AuthContext';
import { assistantApi } from '../lib/assistant';
import { useVoiceAgent } from '../hooks/useVoiceAgent';
import { Hint } from '../components';
import ChatLane from '../components/ChatLane';
import type { Profile } from '../types/assistant';

export default function VoiceAgent() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const { status, turns, partial, error, agentSpeaking, start, stop } = useVoiceAgent();

  // Voice/Chat AI Assistant is Pro-only — gate on the voice_agent policy (Pro + trial), which
  // is what the /ws/voice-agent backend enforces (Service.VOICE_AGENT). Do NOT
  // use live_coach here: that policy is ALL paid tiers (starter/creator/pro), so
  // it let Starter/Creator through the UI only to hit a 4003 close on Start.
  const canAccess = user?.access_summary?.voice_agent ?? false;

  // The page is called Voice/Chat AI; until now it only did voice.
  const [lane, setLane] = useState<'voice' | 'chat'>('voice');
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [selectedProfileId, setSelectedProfileId] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    assistantApi.listProfiles()
      .then((all) => {
        const voiceProfiles = all.filter((p) => p.mode === 'voice');
        setProfiles(voiceProfiles);
        const active = voiceProfiles.find((p) => p.is_active) || voiceProfiles[0];
        if (active) setSelectedProfileId(active.id);
      })
      .catch(() => setProfiles([]));
  }, []);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [turns, partial]);

  const active = status === 'active' || status === 'connecting';

  // Message names the plan they need RELATIVE to the one they hold: a Creator
  // subscriber sees "Pro plan required", not a generic "paid plan required".
  const gate = planGate('voice_agent', user?.subscription_tier);

  if (!canAccess) {
    return (
      <div className="max-w-2xl mx-auto p-6">
        <div className="bg-surface-container rounded-xl p-8 border border-outline/10 text-center space-y-4">
          <div className="w-12 h-12 rounded-xl bg-primary/10 flex items-center justify-center mx-auto">
            <Lock size={22} className="text-primary" />
          </div>
          <span className="inline-block text-[11px] font-bold uppercase tracking-wide text-primary bg-primary/10 rounded-full px-3 py-1">
            {gate.badge}
          </span>
          <h1 className="text-[20px] font-bold text-on-surface">{gate.sentence}</h1>
          <p className="text-[14px] text-on-surface-variant">
            Speak with an AI shaped by your Voice profile — and publish it to your website as a chat assistant for your visitors.
          </p>
          <div className="flex items-center justify-center gap-4">
            <button
              onClick={() => navigate('/pricing')}
              className="px-5 py-2.5 rounded-full bg-primary text-on-primary font-semibold text-[14px] hover:bg-primary/90 transition-colors"
            >
              {gate.cta}
            </button>
            <button
              onClick={() => navigate('/help#plans')}
              className="text-[13px] font-semibold text-on-surface-variant hover:text-primary transition-colors"
            >
              Learn more
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-2xl mx-auto p-4 md:p-6 flex flex-col h-full">
      <header className="flex items-center gap-3 mb-4">
        <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center">
          <AudioLines size={20} className="text-primary" />
        </div>
        <div className="flex-1">
          <h1 className="text-[20px] font-bold text-on-surface">Voice/Chat AI</h1>
          <p className="text-[13px] text-on-surface-variant">
            Speak with it here, or publish it to your website as a chat assistant.
          </p>
        </div>
        {agentSpeaking && (
          <span className="flex items-center gap-1.5 text-[12px] text-primary font-semibold">
            <Volume2 size={14} className="animate-pulse" /> Speaking
          </span>
        )}
      </header>

      <button
        type="button"
        disabled={active}
        onClick={() => navigate(`/assistant?mode=voice${selectedProfileId ? `&profile=${selectedProfileId}` : ''}`)}
        className="mb-4 px-4 py-3 text-left text-[13px] font-semibold text-primary bg-primary/10 border border-primary/20 rounded-xl hover:bg-primary/20 disabled:opacity-50"
      >
        Upload CV &amp; add projects
        <span className="block mt-1 text-[11px] font-normal text-on-surface-variant">
          Manage the reference knowledge used by this voice and chat assistant.
        </span>
      </button>

      {/* Lane tabs. Switching is blocked mid-voice-session: leaving one open
          would keep billing and hold an AssemblyAI slot nobody is using. */}
      <div className="flex gap-1 p-1 mb-4 bg-surface-container rounded-xl w-full">
        {([
          { id: 'voice', label: 'Voice' },
          { id: 'chat', label: 'Chat' },
        ] as const).map((t) => (
          <button
            key={t.id}
            onClick={() => { if (!active) setLane(t.id); }}
            disabled={active && lane !== t.id}
            className={`flex-1 px-4 py-2 rounded-lg text-[13px] font-semibold transition-colors ${
              lane === t.id
                ? 'bg-surface text-on-surface shadow-sm'
                : 'text-on-surface-variant hover:text-on-surface disabled:opacity-40'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {lane === 'chat' ? (
        <ChatLane profileId={selectedProfileId} />
      ) : (
      <>
      <Hint
        id="voice_ai"
        autoDismiss={turns.some((t) => t.role !== 'user')}
        className="mb-4"
      >
        Voice/Chat AI is a back-and-forth conversation. Press Start and speak naturally — the assistant replies with voice and text. It's your turn again when it finishes speaking.
      </Hint>

      {/* Profile selector (only when idle) */}
      {!active && (
        <div className="mb-4">
          <label className="block text-[11px] text-on-surface-variant mb-1">Voice profile</label>
          <div className="flex gap-2">
            <select
              value={selectedProfileId || ''}
              onChange={(e) => setSelectedProfileId(e.target.value || null)}
              className="flex-1 px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
            >
              <option value="">No profile (generic assistant)</option>
              {profiles.map((p) => (
                <option key={p.id} value={p.id}>{p.name}{p.is_active ? ' ★' : ''}</option>
              ))}
            </select>
            <button
              onClick={() => navigate('/assistant?mode=voice')}
              className="px-3 py-2 text-[12px] font-semibold bg-primary/10 text-primary hover:bg-primary/20 border border-primary/20 rounded-md shrink-0"
            >
              + New
            </button>
          </div>
        </div>
      )}

      {/* Publish signpost. People come HERE to publish their Voice/Chat AI Assistant — it is
          the page named after the thing — so the path to the widget has to be
          visible from here even though the widget itself lives on Integration. */}
      {!active && (
        <button
          type="button"
          onClick={() => navigate('/developer')}
          className="mb-4 w-full p-3 rounded-xl bg-primary/5 border border-primary/20 hover:bg-primary/10 transition-colors text-left flex items-center gap-3"
        >
          <Globe size={16} className="text-primary shrink-0" />
          <div className="flex-1">
            <p className="text-[12px] font-semibold text-on-surface">
              Put this assistant on your website
            </p>
            <p className="text-[11px] text-on-surface-variant">
              Your visitors chat with it by text — set it up under Integration.
            </p>
          </div>
          <ChevronRight size={15} className="text-on-surface-variant shrink-0" />
        </button>
      )}

      {/* Conversation */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto space-y-3 mb-4 min-h-[200px]">
        {turns.length === 0 && !partial ? (
          <div className="flex items-center justify-center h-full">
            <p className="text-[13px] text-on-surface-variant text-center">
              {active ? 'Listening… start speaking.' : 'Press Start to begin the conversation.'}
            </p>
          </div>
        ) : (
          <>
            {turns.map((t) => (
              <div key={t.id} className={`flex ${t.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                <div className={`max-w-[80%] px-3 py-2 rounded-2xl text-[14px] leading-relaxed ${
                  t.role === 'user'
                    ? 'bg-primary text-on-primary rounded-br-sm'
                    : 'bg-surface-container text-on-surface rounded-bl-sm border border-outline/10'
                }`}>
                  {t.text}
                </div>
              </div>
            ))}
            {partial && (
              <div className="flex justify-end">
                <div className="max-w-[80%] px-3 py-2 rounded-2xl text-[14px] bg-primary/40 text-on-primary rounded-br-sm italic">
                  {partial}
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {error && (
        <p className="text-[12px] text-red-500 mb-2 text-center">{error}</p>
      )}

      {/* Control */}
      <div className="flex justify-center pb-4">
        {status === 'connecting' ? (
          <button disabled className="w-20 h-20 rounded-full bg-surface-container-highest text-on-surface-variant flex items-center justify-center">
            <Loader2 size={26} className="animate-spin" />
          </button>
        ) : active ? (
          <button
            onClick={stop}
            className="w-20 h-20 rounded-full bg-red-500 text-white flex flex-col items-center justify-center gap-1 shadow-lg hover:bg-red-600 transition-all"
          >
            <Square size={24} />
            <span className="text-[10px] font-semibold">End</span>
          </button>
        ) : (
          <button
            onClick={() => start(selectedProfileId)}
            className="w-20 h-20 rounded-full bg-primary text-on-primary flex flex-col items-center justify-center gap-1 shadow-lg hover:bg-primary/90 transition-all hover:scale-105"
          >
            <Mic size={24} />
            <span className="text-[10px] font-semibold">Start</span>
          </button>
        )}
      </div>
      </>
      )}
    </div>
  );
}
