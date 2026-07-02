import { useEffect, useRef, useState } from 'react';
import { Mic, Square, Volume2, Loader2, Languages } from 'lucide-react';
import { useToast } from '../contexts/ToastContext';
import { LANGUAGES, canSpeak, languageByCode } from '../lib/languages';
import { processClip, speak, type TtsProcessResult } from '../lib/ttsTranslator';
import { apiErrorMessage } from '../lib/api';

type Phase = 'idle' | 'recording' | 'processing' | 'done';

export default function TtsTranslator() {
  const { showError } = useToast();
  const [phase, setPhase] = useState<Phase>('idle');
  const [sourceLang, setSourceLang] = useState('es'); // what you'll speak
  const [targetLang, setTargetLang] = useState('en');  // what you want it in
  const [result, setResult] = useState<TtsProcessResult | null>(null);
  const [speaking, setSpeaking] = useState(false);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const audioUrlRef = useRef<string | null>(null);

  // Orpheus speaks English only — the voice button is enabled only when the
  // target language is English.
  const voiceAvailable = canSpeak(targetLang);

  useEffect(() => {
    return () => {
      // Cleanup on unmount: stop tracks + revoke any object URL.
      streamRef.current?.getTracks().forEach((t) => t.stop());
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    };
  }, []);

  const startRecording = async () => {
    setResult(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      chunksRef.current = [];
      const mr = new MediaRecorder(stream);
      mr.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      mr.onstop = () => {
        streamRef.current?.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: 'audio/webm' });
        void handleProcess(blob);
      };
      mediaRecorderRef.current = mr;
      mr.start();
      setPhase('recording');
    } catch {
      showError('Could not access the microphone. Please grant permission and try again.');
    }
  };

  const stopRecording = () => {
    if (mediaRecorderRef.current && phase === 'recording') {
      mediaRecorderRef.current.stop();
      setPhase('processing');
    }
  };

  const handleProcess = async (blob: Blob) => {
    const targetName = languageByCode(targetLang)?.name || targetLang;
    try {
      const res = await processClip(blob, targetName);
      setResult(res);
      setPhase('done');
    } catch (err) {
      showError(apiErrorMessage(err, 'Failed to process the recording.'));
      setPhase('idle');
    }
  };

  const handleSpeak = async () => {
    if (!result?.translated_text) return;
    setSpeaking(true);
    try {
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
      const url = await speak(result.translated_text);
      audioUrlRef.current = url;
      const audio = new Audio(url);
      audio.onended = () => setSpeaking(false);
      audio.onerror = () => setSpeaking(false);
      await audio.play();
    } catch (err) {
      showError(apiErrorMessage(err, 'Could not generate speech.'));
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
              Record, translate to text, then optionally hear it aloud.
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
              <span className="text-[13px]">Transcribing & translating…</span>
            </div>
          ) : phase === 'recording' ? (
            <button
              onClick={stopRecording}
              className="w-24 h-24 rounded-full bg-red-500 text-white flex flex-col items-center justify-center gap-1 shadow-lg hover:bg-red-600 transition-all animate-pulse"
            >
              <Square size={28} />
              <span className="text-[11px] font-semibold">Stop</span>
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

        {/* Result */}
        {result && phase === 'done' && (
          <div className="space-y-3">
            <div className="bg-surface-container rounded-xl p-4 border border-outline/10">
              <p className="text-[11px] font-semibold text-on-surface-variant uppercase tracking-wider mb-1">
                Heard ({result.source_language})
              </p>
              <p className="text-[14px] text-on-surface-variant italic leading-relaxed">{result.source_text}</p>
            </div>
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
              <p className="text-[15px] text-on-surface leading-relaxed font-medium">{result.translated_text}</p>
              {!voiceAvailable && (
                <p className="text-[11px] text-on-surface-variant mt-2">
                  🔊 Voice output is English-only for now. Choose English as the target to enable it.
                </p>
              )}
            </div>
          </div>
        )}
    </div>
  );
}
