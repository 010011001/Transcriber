import { useEffect, useRef, useState } from 'react';
import { Mic, Square, Volume2, Loader2, Languages } from 'lucide-react';
import { useToast } from '../contexts/ToastContext';
import { LANGUAGES, canSpeak, languageByCode } from '../lib/languages';
import { translateText, speak } from '../lib/ttsTranslator';
import { apiErrorMessage } from '../lib/api';
import { unlockAudio, playUrl } from '../lib/audioUnlock';
import { useTtsLiveTranscribe } from '../hooks/useTtsLiveTranscribe';

// Flow: record (live transcript streams in) → stop → translate the final text
// → show source + translation → optional Speak (English, billed).
type Phase = 'idle' | 'recording' | 'processing' | 'done';

export default function TtsTranslator() {
  const { showError } = useToast();
  const { status: sttStatus, liveText, error: sttError, start: startStt, stop: stopStt } = useTtsLiveTranscribe();

  const [phase, setPhase] = useState<Phase>('idle');
  const [sourceLang, setSourceLang] = useState('es'); // what you'll speak
  const [targetLang, setTargetLang] = useState('en');  // what you want it in
  const [sourceText, setSourceText] = useState('');    // final transcript
  const [translatedText, setTranslatedText] = useState('');
  const [speaking, setSpeaking] = useState(false);

  const audioUrlRef = useRef<string | null>(null);

  // Orpheus speaks English only — the voice button is enabled only when the
  // target language is English.
  const voiceAvailable = canSpeak(targetLang);

  // Surface any transcription error from the hook.
  useEffect(() => {
    if (sttError) showError(sttError);
  }, [sttError, showError]);

  useEffect(() => {
    return () => {
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    };
  }, []);

  const startRecording = async () => {
    setSourceText('');
    setTranslatedText('');
    setPhase('recording');
    // Stream live transcript via the free /ws/tts-translator (Whisper chunks).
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
    // Translate the final text (FREE).
    try {
      const targetName = languageByCode(targetLang)?.name || targetLang;
      const translated = await translateText(cleaned, targetName);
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
    // CRITICAL for mobile (iOS): unlock audio SYNCHRONOUSLY inside this tap,
    // BEFORE the awaited /speak fetch. Otherwise the user-gesture activation
    // expires during the network round-trip and play() is blocked (no sound).
    unlockAudio();
    setSpeaking(true);
    try {
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
      const url = await speak(translatedText);
      audioUrlRef.current = url;
      // Play through the pre-unlocked shared element (reuses the tap's activation).
      await playUrl(url, {
        onended: () => setSpeaking(false),
        onerror: () => setSpeaking(false),
      });
    } catch (err) {
      // Surface the REAL playback error (MediaError code etc.) so device-specific
      // failures are diagnosable, not hidden behind a generic message.
      const detail = err instanceof Error ? err.message : String(err);
      showError(`Audio playback failed: ${detail}`);
      setSpeaking(false);
    }
  };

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
            </p>
          </div>
        </header>

        {/* Language selectors */}
        <div className="flex items-end gap-3 bg-surface-container rounded-xl p-4 border border-outline/10">
          <label className="flex-1">
            <span className="block text-[11px] text-on-surface-variant mb-1">I'll speak</span>
            <select
              value={sourceLang}
              onChange={(e) => setSourceLang(e.target.value)}
              disabled={phase === 'recording' || phase === 'processing'}
              className="w-full px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
            >
              {LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.flag} {l.name}</option>)}
            </select>
          </label>
          <span className="pb-2 text-on-surface-variant">→</span>
          <label className="flex-1">
            <span className="block text-[11px] text-on-surface-variant mb-1">Translate to</span>
            <select
              value={targetLang}
              onChange={(e) => setTargetLang(e.target.value)}
              disabled={phase === 'recording' || phase === 'processing'}
              className="w-full px-3 py-2 text-[13px] bg-surface-container-highest border border-outline/20 rounded-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
            >
              {LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.flag} {l.name}</option>)}
            </select>
          </label>
        </div>

        {/* Record control */}
        <div className="flex flex-col items-center gap-3 py-4">
          {phase === 'processing' ? (
            <div className="flex flex-col items-center gap-2 text-on-surface-variant">
              <Loader2 size={40} className="animate-spin text-primary" />
              <span className="text-[13px]">Translating…</span>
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
                {sttStatus === 'connecting' ? 'Starting…' : 'Stop'}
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

        {/* Live transcript — streams in while recording */}
        {phase === 'recording' && (
          <div className="bg-surface-container rounded-xl p-4 border border-outline/10 min-h-[80px]">
            <p className="text-[11px] font-semibold text-on-surface-variant uppercase tracking-wider mb-1 flex items-center gap-1.5">
              <span className="w-1.5 h-1.5 rounded-full bg-red-500 animate-pulse" />
              Listening ({languageByCode(sourceLang)?.name})
            </p>
            <p className="text-[15px] text-on-surface leading-relaxed">
              {liveText || <span className="text-on-surface-variant italic">Start speaking…</span>}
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
                      ? 'Hear this translation (uses 0.1 credit)'
                      : 'Voice is available for English translations only'}
                    className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[12px] font-semibold transition-colors ${
                      voiceAvailable
                        ? 'bg-primary text-on-primary hover:bg-primary/90'
                        : 'bg-surface-container-highest text-on-surface-variant/50 cursor-not-allowed'
                    }`}
                  >
                    {speaking ? <Loader2 size={14} className="animate-spin" /> : <Volume2 size={14} />}
                    {speaking ? 'Speaking…' : 'Speak'}
                  </button>
                </div>
                <p className="text-[15px] text-on-surface leading-relaxed font-medium">{translatedText}</p>
                {!voiceAvailable && (
                  <p className="text-[11px] text-on-surface-variant mt-2">
                    🔊 Voice output is English-only for now. Choose English as the target to enable it.
                  </p>
                )}
              </div>
            )}
          </div>
        )}
    </div>
  );
}
