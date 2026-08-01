import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Mic, Square, Volume2, Loader2, Languages, Lock } from 'lucide-react';
import { planGate } from '../lib/plans';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { canSpeak, languageByCode, ORPHEUS_VOICES, DEFAULT_ORPHEUS_VOICE } from '../lib/languages';
import LanguageSelect from '../components/common/LanguageSelect';
import { translateText, speak } from '../lib/ttsTranslator';
import { apiErrorMessage } from '../lib/api';
import { unlockAudio, playBlob, playUrlElement } from '../lib/audioUnlock';
import { useTtsLiveTranscribe } from '../hooks/useTtsLiveTranscribe';

// Flow: record (live transcript streams in) â†’ stop â†’ translate the final text
// (1 credit per successful capture) â†’ show source + translation â†’ optional
// Speak (English, included in the capture credit). Creator/Pro or trial only.
type Phase = 'idle' | 'recording' | 'processing' | 'done';

export default function TtsTranslator() {
  const { showError } = useToast();
  const { status: sttStatus, liveText, error: sttError, start: startStt, stop: stopStt } = useTtsLiveTranscribe();
  const { user } = useAuth();
  const navigate = useNavigate();
  // TTS Translator is Creator/Pro (or active trial) — mirror the backend
  // access_control Service.TTS_TRANSLATOR gate so Starter/free users get a
  // clear lock instead of tapping Record and hitting a WS close / 403.
  const canAccess = user?.access_summary?.tts_translator ?? false;
  // Names the plan they need relative to the one they hold — a Starter
  // subscriber sees "Creator plan required", not "paid plan required".
  const ttsGate = planGate('tts_translator', user?.subscription_tier);

  const [phase, setPhase] = useState<Phase>('idle');
  const [sourceLang, setSourceLang] = useState('es'); // what you'll speak
  const [targetLang, setTargetLang] = useState('en');  // what you want it in
  const [sourceText, setSourceText] = useState('');    // final transcript
  const [translatedText, setTranslatedText] = useState('');
  const [speaking, setSpeaking] = useState(false);
  // Voice choice persists client-side (matches the app's other UI prefs,
  // e.g. si_float_mode). No billing impact â€” all 6 voices cost the same.
  const [voice, setVoice] = useState<string>(() => {
    try {
      const saved = window.localStorage.getItem('si_tts_voice');
      if (saved && ORPHEUS_VOICES.some(v => v.id === saved)) return saved;
    } catch {}
    return DEFAULT_ORPHEUS_VOICE;
  });
  const changeVoice = (v: string) => {
    setVoice(v);
    try { window.localStorage.setItem('si_tts_voice', v); } catch {}
  };

  // Orpheus speaks English only â€” the voice button is enabled only when the
  // target language is English.
  const voiceAvailable = canSpeak(targetLang);

  // Surface any transcription error from the hook.
  useEffect(() => {
    if (sttError) showError(sttError);
  }, [sttError, showError]);

  const startRecording = async () => {
    setSourceText('');
    setTranslatedText('');
    setPhase('recording');
    // Stream live transcript via /ws/tts-translator (credit-gated; Whisper chunks).
    await startStt(sourceLang);
  };

  const stopRecording = async () => {
    setPhase('processing');
    const finalText = await stopStt();     // final live transcript
    const cleaned = (finalText || '').trim();
    setSourceText(cleaned);
    if (!cleaned) {
      showError('No speech was captured. Please try again.');
      setPhase('idle');
      return;
    }
    // Translate the final text â€” this completes the capture and bills 1 credit.
    try {
      const targetName = languageByCode(targetLang)?.name || targetLang;
      const sourceName = languageByCode(sourceLang)?.name || '';
      const translated = await translateText(cleaned, targetName, sourceName);
      setTranslatedText(translated);
      setPhase('done');
    } catch (err) {
      showError(apiErrorMessage(err, 'Failed to translate the transcript.'));
      // Still show the source text even if translation failed.
      setPhase('done');
    }
  };

  const handleSpeak = async () => {
    if (!translatedText) return;
    // Unlock the shared AudioContext synchronously on this tap (before the
    // awaited /speak fetch) so Web Audio playback is allowed on mobile.
    unlockAudio();
    setSpeaking(true);
    try {
      const blob = await speak(translatedText, voice);
      // PRIMARY: decode + play via Web Audio (reliable on Android Chrome + iOS;
      // MediaElement gave MediaError 4 on Android even for valid WAV).
      try {
        await playBlob(blob);
        setSpeaking(false);
      } catch (webAudioErr) {
        // FALLBACK: HTMLMediaElement from an object URL.
        const url = URL.createObjectURL(blob);
        try {
          await playUrlElement(url, {
            onended: () => setSpeaking(false),
            onerror: () => setSpeaking(false),
          });
        } finally {
          setTimeout(() => URL.revokeObjectURL(url), 30000);
        }
        // If both failed the element throws; surface the Web Audio reason (root cause).
        void webAudioErr;
      }
    } catch (err) {
      const detail = err instanceof Error ? err.message : String(err);
      showError(`Audio playback failed: ${detail}`);
      setSpeaking(false);
    }
  };

  if (!canAccess) {
    return (
      <div className="max-w-2xl mx-auto p-6">
        <div className="bg-surface-container rounded-xl p-8 border border-outline/10 text-center space-y-4">
          <div className="w-12 h-12 rounded-xl bg-primary/10 flex items-center justify-center mx-auto">
            <Lock size={22} className="text-primary" />
          </div>
          <span className="inline-block text-[11px] font-bold uppercase tracking-wide text-primary bg-primary/10 rounded-full px-3 py-1">
            {ttsGate.badge}
          </span>
          <h1 className="text-[20px] font-bold text-on-surface">{ttsGate.sentence}</h1>
          <p className="text-[14px] text-on-surface-variant">
            Speak in one language and hear it back translated aloud.
          </p>
          <div className="flex items-center justify-center gap-4">
            <button
              onClick={() => navigate('/pricing')}
              className="px-5 py-2.5 rounded-full bg-primary text-on-primary font-semibold text-[14px] hover:bg-primary/90 transition-colors"
            >
              {ttsGate.cta}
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
    <div className="max-w-2xl mx-auto p-4 md:p-6 space-y-6">
        <header className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-primary/10 flex items-center justify-center">
            <Languages size={20} className="text-primary" />
          </div>
          <div>
            <h1 className="text-[20px] font-bold text-on-surface">TTS Translator</h1>
            <p className="text-[13px] text-on-surface-variant">
              Speak and watch the text appear live, then translate & hear it aloud.
              Each capture uses 1 credit — voice playback included.
            </p>
          </div>
        </header>

        {/* Language selectors */}
        <div className="flex items-end gap-3 bg-surface-container rounded-xl p-4 border border-outline/10">
          <label className="flex-1">
            <span className="block text-[11px] text-on-surface-variant mb-1">I'll speak</span>
            <LanguageSelect
              value={sourceLang}
              onChange={setSourceLang}
              disabled={phase === 'recording' || phase === 'processing'}
            />
          </label>
          <span className="pb-2 text-on-surface-variant">â†’</span>
          <label className="flex-1">
            <span className="block text-[11px] text-on-surface-variant mb-1">Translate to</span>
            <LanguageSelect
              value={targetLang}
              onChange={setTargetLang}
              disabled={phase === 'recording' || phase === 'processing'}
            />
          </label>
        </div>

        {/* Voice picker â€” English target only (Orpheus is English-only) */}
        {voiceAvailable && (
          <div className="flex items-center gap-3 bg-surface-container rounded-xl px-4 py-3 border border-outline/10">
            <Volume2 size={16} className="text-primary shrink-0" />
            <label className="flex-1 flex items-center gap-3">
              <span className="text-[12px] text-on-surface-variant whitespace-nowrap">Speaking voice</span>
              <select
                value={voice}
                onChange={(e) => changeVoice(e.target.value)}
                disabled={speaking}
                className="flex-1 px-3 py-1.5 text-[13px] bg-surface-container-highest border border-outline/20 rounded-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
              >
                {ORPHEUS_VOICES.map((v) => (
                  <option key={v.id} value={v.id}>{v.label}</option>
                ))}
              </select>
            </label>
          </div>
        )}

        {/* Record control */}
        <div className="flex flex-col items-center gap-3 py-4">
          {phase === 'processing' ? (
            <div className="flex flex-col items-center gap-2 text-on-surface-variant">
              <Loader2 size={40} className="animate-spin text-primary" />
              <span className="text-[13px]">Translatingâ€¦</span>
            </div>
          ) : phase === 'recording' ? (
            <button
              onClick={stopRecording}
              disabled={sttStatus === 'connecting'}
              className="w-24 h-24 rounded-full bg-red-500 text-white flex flex-col items-center justify-center gap-1 shadow-lg hover:bg-red-600 transition-all animate-pulse disabled:opacity-60"
            >
              {sttStatus === 'connecting'
                ? <Loader2 size={28} className="animate-spin" />
                : <Square size={28} />}
              <span className="text-[11px] font-semibold">
                {sttStatus === 'connecting' ? 'Startingâ€¦' : 'Stop'}
              </span>
            </button>
          ) : (
            <button
              onClick={startRecording}
              className="w-24 h-24 rounded-full bg-primary text-on-primary flex flex-col items-center justify-center gap-1 shadow-lg hover:bg-primary/90 transition-all hover:scale-105"
            >
              <Mic size={28} />
              <span className="text-[11px] font-semibold">Record</span>
            </button>
          )}
        </div>

        {/* Live transcript â€” streams in while recording */}
        {phase === 'recording' && (
          <div className="bg-surface-container rounded-xl p-4 border border-outline/10 min-h-[80px]">
            <p className="text-[11px] font-semibold text-on-surface-variant uppercase tracking-wider mb-1 flex items-center gap-1.5">
              <span className="w-1.5 h-1.5 rounded-full bg-red-500 animate-pulse" />
              Listening ({languageByCode(sourceLang)?.name})
            </p>
            <p className="text-[15px] text-on-surface leading-relaxed">
              {liveText || <span className="text-on-surface-variant italic">Start speakingâ€¦</span>}
            </p>
          </div>
        )}

        {/* Result */}
        {phase === 'done' && (
          <div className="space-y-3">
            <div className="bg-surface-container rounded-xl p-4 border border-outline/10">
              <p className="text-[11px] font-semibold text-on-surface-variant uppercase tracking-wider mb-1">
                Heard ({languageByCode(sourceLang)?.name})
              </p>
              <p className="text-[14px] text-on-surface-variant italic leading-relaxed">{sourceText}</p>
            </div>
            {translatedText && (
              <div className="bg-primary/5 rounded-xl p-4 border border-primary/20">
                <div className="flex items-center justify-between mb-2">
                  <p className="text-[11px] font-semibold text-primary uppercase tracking-wider">
                    Translation ({languageByCode(targetLang)?.name})
                  </p>
                  <button
                    onClick={handleSpeak}
                    disabled={!voiceAvailable || speaking}
                    title={voiceAvailable
                      ? 'Hear this translation (included with your capture)'
                      : 'Voice is available for English translations only'}
                    className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[12px] font-semibold transition-colors ${
                      voiceAvailable
                        ? 'bg-primary text-on-primary hover:bg-primary/90'
                        : 'bg-surface-container-highest text-on-surface-variant/50 cursor-not-allowed'
                    }`}
                  >
                    {speaking ? <Loader2 size={14} className="animate-spin" /> : <Volume2 size={14} />}
                    {speaking ? 'Speakingâ€¦' : 'Speak'}
                  </button>
                </div>
                <p className="text-[15px] text-on-surface leading-relaxed font-medium">{translatedText}</p>
                {!voiceAvailable && (
                  <p className="text-[11px] text-on-surface-variant mt-2">
                    ðŸ”Š Voice output is English-only for now. Choose English as the target to enable it.
                  </p>
                )}
              </div>
            )}
          </div>
        )}
    </div>
  );
}
