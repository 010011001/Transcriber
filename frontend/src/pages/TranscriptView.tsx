import { useState, useEffect, useRef, useMemo } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import {
  ArrowLeft, Loader2, Sparkles, CheckSquare, FileDown, Lock, Clock,
  ChevronDown, ChevronUp, Star, Copy, Mail, Share2, User, Target,
  FileText, MessageSquare, MessageCircleQuestion,
} from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { api } from '../lib/api';
import { cardsPerDay, isTrialActive } from '../lib/plans';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { parseApiError } from '../utils/errorMessages';
import { useTaskPolling } from '../hooks';
import { Hint } from '../components';
import { useNotificationContext } from '../contexts/NotificationContext';

const MarkdownContent = ({ content }: { content: string }) => {
  // Clean up any raw HTML <br> tags the AI might have spit out
  const cleanedContent = content.replace(/<br\s*\/?>/gi, '\n');

  return (
    <div className="text-[13px] text-on-surface leading-relaxed">
      <ReactMarkdown 
        remarkPlugins={[remarkGfm]}
        components={{
          p: ({node, ...props}) => <p className="mb-3 last:mb-0" {...props} />,
          h1: ({node, ...props}) => <h1 className="text-lg font-bold mb-2 mt-4" {...props} />,
          h2: ({node, ...props}) => <h2 className="text-base font-bold mb-2 mt-4" {...props} />,
          h3: ({node, ...props}) => <h3 className="text-sm font-bold mb-2 mt-3" {...props} />,
          strong: ({node, ...props}) => <strong className="font-bold text-on-surface" {...props} />,
          ul: ({node, ...props}) => <ul className="list-disc pl-5 mb-3 space-y-1" {...props} />,
          ol: ({node, ...props}) => <ol className="list-decimal pl-5 mb-3 space-y-1" {...props} />,
          li: ({node, ...props}) => <li className="" {...props} />,
          table: ({node, ...props}) => (
            <div className="overflow-x-auto mb-4 border border-outline/30 rounded-lg">
              <table className="w-full text-left border-collapse text-sm" {...props} />
            </div>
          ),
          thead: ({node, ...props}) => <thead className="bg-surface-container border-b border-outline/30" {...props} />,
          th: ({node, ...props}) => <th className="p-2 font-semibold" {...props} />,
          td: ({node, ...props}) => <td className="p-2 border-b border-outline/10 last:border-0" {...props} />,
          a: ({node, ...props}) => <a className="text-primary hover:underline" {...props} />,
        }}
      >
        {cleanedContent}
      </ReactMarkdown>
    </div>
  );
};

export default function TranscriptView() {
  const { id } = useParams<{ id: string }>();
  const { task, loading, error } = useTaskPolling(id, { pollInterval: 0 });

  const { user, checkAuth, refreshUser } = useAuth();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const { pushLocalNotification } = useNotificationContext();

  // Mobile Tab State
  const [mobileTab, setMobileTab] = useState<'transcript' | 'studio'>('transcript');

  // ── Studio AI State ────────────────────────────────────────────────
  type CardVersion = { version: number; content: string };

  type CardState = {
    versions: CardVersion[];      // all cached versions
    queue: number[];              // shuffled version numbers not yet shown
    currentVersion: number;       // version number user is viewing (0 = not loaded)
    generating: boolean;          // Ollama call in flight for this card
    expanded: boolean;
  };

  const [detectedType, setDetectedType] = useState<string | null>(null);
  const [detectionConfidence, setDetectionConfidence] = useState<number>(0);
  const [cards, setCards] = useState<{ id: string; label: string }[]>([]);
  const [detecting, setDetecting] = useState(false);
  const [cardStates, setCardStates] = useState<Record<string, CardState>>({});
  const [customPrompt, setCustomPrompt] = useState('');
  const [customResult, setCustomResult] = useState('');
  const [generatingCustom, setGeneratingCustom] = useState(false);
  const [forceLocked, setForceLocked] = useState(false);
  // First-time hint on the Studio AI rail — auto-dismissed once any card is opened.
  const [cardOpened, setCardOpened] = useState(false);

  // Interview Q&A card — pre-populated from the live session, expanded by default.
  const [interviewQAExpanded, setInterviewQAExpanded] = useState(true);
  // Only present for live interview sessions that captured at least one Q&A.
  const interviewQA =
    task?.coach_mode === 'interview' && Array.isArray(task?.coach_qa)
      ? task.coach_qa
      : [];

  // ── Translation State ──────────────────────────────────────────────
  const [detectedLanguage, setDetectedLanguage] = useState<{
    language: string;
    code: string;
    is_english: boolean;
  } | null>(null);
  const [showingTranslation, setShowingTranslation] = useState(false);
  const [translatedText, setTranslatedText] = useState<string | null>(null);
  const [isTranslating, setIsTranslating] = useState(false);
  const [translationError, setTranslationError] = useState<string | null>(null);
  const [languageDetected, setLanguageDetected] = useState(false);
  const [restoringState, setRestoringState] = useState(true); // Start true — hide translate button until restore check completes

  const displayedTranscript = useMemo(() => {
    if (showingTranslation && translatedText) return translatedText;
    return task?.transcript || '';
  }, [showingTranslation, translatedText, task?.transcript]);

  /** Live-only layout (timestamp per line). Never use bracket heuristic for url/file. */
  const isLiveTranscript = useMemo(() => {
    const sourceType = task?.source_type;
    const raw = task?.transcript || '';
    if (sourceType === 'live' || (['voice_ai', 'assistant_chat'].includes(sourceType || ''))
        || sourceType === 'widget_chat' || sourceType === 'messenger') return true;
    if (sourceType === 'url' || sourceType === 'file') return false;
    if (!raw.trim()) return false;
    // Fallback when API omits source_type: live saves "[MM:SS] sentence" per line
    return /^\[\d{1,2}:\d{2}(?::\d{2})?\]\s+\S/m.test(raw.trim());
  }, [task?.source_type, task?.transcript]);

  // Studio AI allowance for THIS user (mirrors user_service.card_daily_allowance):
  // free 0 / active trial 3 / starter 20 / creator 50 / pro 100. Beyond it a card
  // costs credits from trial → sub → addon (never the daily file/URL pool).
  const cardAllowance = useMemo(
    () => cardsPerDay(user?.subscription_tier, isTrialActive(user)),
    [user],
  );
  const spendableCredits = useMemo(
    () => (user?.trial_credits || 0) + (user?.sub_credits || 0) + (user?.addon_credits || 0),
    [user],
  );
  // 2026-07-20: free (non-trial) gets NO complimentary cards, so a free account
  // with nothing spendable can't generate at all — show the locked panel instead
  // of a "0 cards left" counter that would only 402 on click.
  const isLocked = useMemo(() => {
    return forceLocked || (!!user && cardAllowance === 0 && spendableCredits <= 0);
  }, [forceLocked, user, cardAllowance, spendableCredits]);

  // ── HELPER: shuffle array ──────────────────────────
  const shuffleArray = <T,>(arr: T[]): T[] => {
    const a = [...arr];
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  };

  // ── HELPER: preference debounce ref ────────────────
  const prefDebounceRef = useRef<Record<string, ReturnType<typeof setTimeout>>>({});

  // Refresh credits/tier on mount — deduction happened in worker, UI may be stale
  useEffect(() => {
    refreshUser();
  }, []);

  // ── Detection useEffect ────────────────────────────────────────────
  useEffect(() => {
    if (!task?.transcript || detectedType !== null || !id) return;

    const runDetection = async () => {
      setDetecting(true);
      try {
        const res = await api.get(`/generate/detect-type/${id}`);
        const data = res.data;
        setDetectedType(data.content_type);
        setDetectionConfidence(data.confidence);
        setCards(data.cards);

        // Initialise cardStates for all cards (collapsed, no versions yet)
        const initial: Record<string, CardState> = {};
        data.cards.forEach((c: { id: string }) => {
          initial[c.id] = {
            versions: [],
            queue: [],
            currentVersion: 0,
            generating: false,
            expanded: false,
          };
        });

        // ── Auto-restore persisted state (cards + translation) ──
        setRestoringState(true);
        try {
          const stateRes = await api.get(`/generate/restore-state/${id}`);
          const savedState = stateRes.data;

          // Auto-populate cards that have cached versions
          if (savedState.cards) {
            Object.entries(savedState.cards).forEach(([cardId, cardData]: [string, any]) => {
              if (cardData.versions && cardData.versions.length > 0 && initial[cardId]) {
                const allVersionNums: number[] = cardData.versions.map((v: CardVersion) => v.version);
                const shuffledQueue: number[] = shuffleArray(allVersionNums) as number[];
                const startVersion = cardData.user_last_version > 0
                  ? cardData.user_last_version
                  : shuffledQueue[0];
                const remainingQueue = shuffledQueue.filter((v: number) => v !== startVersion);

                initial[cardId] = {
                  versions: cardData.versions,
                  queue: remainingQueue,
                  currentVersion: startVersion,
                  generating: false,
                  expanded: true, // Auto-expand cards with cached content
                };
              }
            });
          }

          // Auto-restore translation if user already paid
          if (savedState.translation?.available && savedState.translation?.translated_text) {
            setTranslatedText(savedState.translation.translated_text);
            setShowingTranslation(true);
            setDetectedLanguage({
              language: savedState.translation.source_language,
              code: savedState.translation.source_language_code,
              is_english: false,
            });
            setLanguageDetected(true);
          }
        } catch (restoreErr) {
          // Silent fail — restore is best-effort, cards still work manually
          console.warn('[RestoreState] Failed to restore cached state:', restoreErr);
        } finally {
          setRestoringState(false);
        }

        setCardStates(initial);

      } catch (err) {
        const axiosErr = err as { response?: { status?: number; data?: { error?: string } } };
        if (axiosErr.response?.status === 403 &&
            axiosErr.response?.data?.error === 'free_tier_locked') {
          setForceLocked(true);
          setRestoringState(false);
          return;
        }
        showToast(parseApiError(err));
        setDetectedType('generic');
        setCards([]);
        setRestoringState(false);
      } finally {
        setDetecting(false);
      }
    };

    runDetection();
  }, [task?.transcript, detectedType, id]);

  // Silent language detection on transcript load
  useEffect(() => {
    console.log('[LangDetect] Running check:', {
      hasTranscript: !!task?.transcript,
      languageDetected,
      id
    });

    if (!task?.transcript || languageDetected || !id) return;

    const detectLanguage = async () => {
      console.log('[LangDetect] Calling API...');
      try {
        const res = await api.get(`/generate/detect-language/${id}`);
        console.log('[LangDetect] Result:', res.data);
        const data = res.data;
        if (!data.is_english) {
          setDetectedLanguage({
            language: data.language,
            code: data.code,
            is_english: data.is_english,
          });
        }
        setLanguageDetected(true);
      } catch (err) {
        console.error('[LangDetect] Error:', err);
        setLanguageDetected(true);
        // Silent — language detection failure doesn't need a user toast
      }
    };

    detectLanguage();
  }, [task?.transcript, languageDetected, id]);

  const handleTranslate = async () => {
    if (!id || isTranslating) return;
    setIsTranslating(true);
    setTranslationError(null);
    setTranslatedText('');
    setShowingTranslation(true);

    try {
      const res = await api.post(`/generate/translate/${id}`);
      const data = res.data;

      if (data.status === 'processing') {
        const pollInterval = setInterval(async () => {
          try {
            const statusRes = await api.get(`/generate/translate-status/${id}`);
            const statusData = statusRes.data;
            
            if (statusData.status === 'completed') {
              clearInterval(pollInterval);
              setTranslatedText(statusData.translated_text);
              setIsTranslating(false);
              pushLocalNotification({
                type: 'translation',
                title: 'Translation complete',
                message: 'Your transcript has been translated to English.',
                link: `/transcript/${id}`,
              });
              if (statusData.credits_used > 0) {
                if (checkAuth) await checkAuth();
              }
            } else if (statusData.status === 'failed' || statusData.status === 'not_found') {
              clearInterval(pollInterval);
              setTranslationError(statusData.message || 'Translation failed');
              setIsTranslating(false);
              pushLocalNotification({
                type: 'translation',
                title: 'Translation failed',
                message: 'Translation failed. Please try again.',
                link: `/transcript/${id}`,
              });
            }
          } catch (e) {
            console.error("Polling error:", e);
          }
        }, 2000);
      } else if (data.status === 'completed') {
        setTranslatedText(data.translated_text);
        setIsTranslating(false);
        if (data.credits_used > 0 && !data.cached) {
          if (checkAuth) await checkAuth();
        }
      } else {
        setTranslatedText(data.translated_text);
        setIsTranslating(false);
      }
    } catch (err: any) {
      console.error("Translation failed:", err);
      const toastData = parseApiError(err);
      setTranslationError(toastData.message);
      showToast(toastData);
      setIsTranslating(false);
      pushLocalNotification({
        type: 'translation',
        title: 'Translation failed',
        message: toastData.message,
        link: `/transcript/${id}`,
      });
    }
  };

  // ── EXPAND CARD ──────────────────────────────────────────────────────
  // Simply toggles the expanded/collapsed state. Content is only loaded
  // when the user clicks "Generate" (handleGenerateCard).
  // Returning users get their cards pre-populated via restore-state on load.
  const handleExpandCard = (cardId: string) => {
    const current = cardStates[cardId];
    const willExpand = !current?.expanded;
    if (willExpand) setCardOpened(true);

    setCardStates(prev => ({
      ...prev,
      [cardId]: {
        ...(prev[cardId] ?? { versions: [], queue: [], currentVersion: 0, generating: false, expanded: false }),
        expanded: willExpand,
      }
    }));
  };

  // ── SAVE PREFERENCE (debounced 500ms) ───────────────
  const savePreference = (cardId: string, version: number) => {
    if (!id) return;
    if (prefDebounceRef.current[cardId]) {
      clearTimeout(prefDebounceRef.current[cardId]);
    }
    prefDebounceRef.current[cardId] = setTimeout(async () => {
      try {
        await api.post(`/generate/card-preference/${id}/${cardId}`, { version });
      } catch {
        // Silent fail
      }
    }, 500);
  };

  // ── GENERATE CARD ───────────────────────────────────
  const handleGenerateCard = async (cardId: string) => {
    if (!id) return;

    setCardStates(prev => ({
      ...prev,
      [cardId]: { ...prev[cardId], generating: true, expanded: true }
    }));

    try {
      const res = await api.get(`/generate/card/${id}/${cardId}`);
      const { versions, user_last_version, new_version_generated } = res.data;
      if (checkAuth) await checkAuth();

      const shuffledQueue = shuffleArray(
        versions.map((v: CardVersion) => v.version)
      );

      const startVersion = user_last_version > 0 && !new_version_generated
        ? user_last_version
        : shuffledQueue[0];

      const remainingQueue = shuffledQueue.filter(v => v !== startVersion);

      setCardStates(prev => ({
        ...prev,
        [cardId]: {
          ...(prev[cardId] || { versions: [], queue: [], currentVersion: 0, generating: false, expanded: false }),
          versions,
          queue: remainingQueue,
          currentVersion: startVersion,
          generating: false,
          expanded: true,  // keep expanded after fetch
        } as CardState
      }));

      // Persist the user's preference so restore-state can find it on re-login
      savePreference(cardId, startVersion);

      pushLocalNotification({
        type: 'ai_card',
        title: 'AI card ready',
        message: `Your card has been generated.`,
        link: `/transcript/${id}`,
      });
    } catch (err) {
      const toastData = parseApiError(err);
      showToast(toastData);
      pushLocalNotification({
        type: 'ai_card',
        title: 'Card generation failed',
        message: toastData.message,
        link: `/transcript/${id}`,
      });

      const axiosErr = err as { response?: { status?: number; data?: { detail?: any; error?: string; message?: string } } };
      const detailObj = axiosErr.response?.data?.detail;
      const errCode = (typeof detailObj === 'object' ? detailObj?.error : undefined) || axiosErr.response?.data?.error;
      const errMsg = toastData.message;

      // Handle 402 AI card limit
      if (axiosErr.response?.status === 402 && errCode === 'ai_card_limit') {
        setCardStates(prev => ({
          ...prev,
          [cardId]: {
            ...(prev[cardId] || { versions: [], queue: [], currentVersion: 0, generating: false, expanded: false }),
            versions: [{ version: -1, content: `⚠️ ${errMsg}` }],
            currentVersion: -1,
            generating: false,
          } as CardState
        }));
        return;
      }
      // Show error as a fake version so UI doesn't break
      setCardStates(prev => ({
        ...prev,
        [cardId]: {
          ...(prev[cardId] || { versions: [], queue: [], currentVersion: 0, generating: false, expanded: false }),
          versions: [{ version: -1, content: `Error: ${errMsg}` }],
          currentVersion: -1,
          generating: false,
        } as CardState
      }));
    }
  };

  // ── REGENERATE (cycle queue or call Ollama) ─────────
  const handleRegenerate = async (cardId: string) => {
    const state = cardStates[cardId];
    if (!state || !id) return;

    // Queue has remaining unshown versions → show next one (no Ollama)
    if (state.queue.length > 0) {
      const nextVersion = state.queue[0];
      const remainingQueue = state.queue.slice(1);

      setCardStates(prev => ({
        ...prev,
        [cardId]: {
          ...prev[cardId],
          currentVersion: nextVersion,
          queue: remainingQueue,
        }
      }));

      savePreference(cardId, nextVersion);
      return;
    }

    // Queue exhausted → call Ollama for a new version
    setCardStates(prev => ({
      ...prev,
      [cardId]: { ...prev[cardId], generating: true }
    }));

    try {
      const res = await api.post(`/generate/card/${id}/${cardId}/new`);
      const newVersion: CardVersion = res.data;
      if (checkAuth) await checkAuth();

      setCardStates(prev => {
        const existing = prev[cardId];
        return {
          ...prev,
          [cardId]: {
            ...existing,
            versions: [...existing.versions, newVersion],
            currentVersion: newVersion.version,
            queue: [],
            generating: false,
          }
        };
      });

      savePreference(cardId, newVersion.version);
      pushLocalNotification({
        type: 'ai_card',
        title: 'AI card ready',
        message: 'A new version has been generated.',
        link: `/transcript/${id}`,
      });
    } catch (err) {
      const toastData = parseApiError(err);
      showToast(toastData);
      pushLocalNotification({
        type: 'ai_card',
        title: 'Card generation failed',
        message: toastData.message,
        link: `/transcript/${id}`,
      });

      const axiosErr = err as { response?: { status?: number; data?: { detail?: any; error?: string; message?: string } } };
      const detailObj = axiosErr.response?.data?.detail;
      const errCode = (typeof detailObj === 'object' ? detailObj?.error : undefined) || axiosErr.response?.data?.error;

      if (axiosErr.response?.status === 402 && errCode === 'ai_card_limit') {
        setCardStates(prev => ({
          ...prev,
          [cardId]: {
            ...prev[cardId],
            versions: [{ version: -1, content: `⚠️ ${toastData.message}` }],
            currentVersion: -1,
            generating: false,
          }
        }));
        return;
      }
      setCardStates(prev => ({
        ...prev,
        [cardId]: { ...prev[cardId], generating: false }
      }));
    }
  };

  // ── CUSTOM PROMPT ───────────────────────────────────
  const handleCustomGenerate = async () => {
    if (!id || !customPrompt.trim()) return;
    setGeneratingCustom(true);
    try {
      const res = await api.post(`/generate/custom/${id}`, { prompt: customPrompt });
      setCustomResult(res.data.content);
      if (checkAuth) await checkAuth();
    } catch (err) {
      const toastData = parseApiError(err);
      showToast(toastData);
      setCustomResult(`Error: ${toastData.message}`);
    } finally {
      setGeneratingCustom(false);
    }
  };

  // ── Helpers (unchanged) ────────────────────────────────────────────
  const getYoutubeVideoId = (url: string) => {
    if (!url) return null;
    try {
      const parsed = new URL(url);
      if (parsed.hostname.includes('youtube.com') || parsed.hostname.includes('youtu.be')) {
        return parsed.searchParams.get('v') || parsed.pathname.slice(1);
      }
    } catch {}
    return null;
  };

  type Segment = { start: number; end: number; text: string; speaker?: string | null; role?: string };

  const parseTimestampToSeconds = (hOrM: string, mOrS: string, sOpt?: string): number => {
    if (sOpt !== undefined) {
      return parseInt(hOrM, 10) * 3600 + parseInt(mOrS, 10) * 60 + parseInt(sOpt, 10);
    }
    return parseInt(hOrM, 10) * 60 + parseInt(mOrS, 10);
  };

  const parseTranscript = (raw: string, liveMode = false): Segment[] => {
    if (!raw) return [];

    // ── Live path: never parse as URL JSON segments ──
    if (liveMode) {
      if (/\[\d{1,2}:\d{2}(?::\d{2})?\]/.test(raw)) {
        const segments: Segment[] = [];
        const lines = raw.includes('\n')
          ? raw.split(/\n+/).map((l) => l.trim()).filter(Boolean)
          : raw.split(/(?=\[\d{1,2}:\d{2}(?::\d{2})?\])/).map((p) => p.trim()).filter(Boolean);

        for (const line of lines) {
          const m = line.match(/^\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]\s*([\s\S]*)$/);
          if (m && m[4].trim()) {
            const start = parseTimestampToSeconds(m[1], m[2], m[3]);
            segments.push({ start, end: start, text: m[4].trim() });
          }
        }
        if (segments.length > 0) return segments;
      }

      // Live capture is stored speaker-free, so nothing is carried through for
      // it. Saved CONVERSATIONS take this same branch and do name their
      // speakers, and dropping that field was why a Messenger transcript could
      // only ever be labelled by role.
      try {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed) && parsed.length > 0 && 'text' in parsed[0]) {
          return parsed.map((s: Segment) => ({
            start: Number(s.start) || 0,
            end: Number(s.end) || Number(s.start) || 0,
            text: String(s.text).trim(),
            // Chat Assistant conversations carry a role (user|assistant) per turn.
            ...(s.role ? { role: s.role } : {}),
            ...(s.speaker ? { speaker: s.speaker } : {}),
          }));
        }
      } catch {
        /* plain text */
      }
      return [];
    }

    // ── URL / file / YouTube: JSON segments → paragraph grouping ──
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed) && parsed.length > 0 && 'text' in parsed[0]) {
        return parsed.map((s: Segment) => ({
          ...s,
          start: Number(s.start) || 0,
          end: Number(s.end) || Number(s.start) || 0,
          text: s.text.trim(),
        })) as Segment[];
      }
    } catch {}

    // Plain text fallback: split into ~4-sentence chunks
    const sentences = raw.match(/[^.!?]+[.!?]+/g) || [raw];
    const segments: Segment[] = [];
    let chunk = '';
    sentences.forEach((s, i) => {
      chunk += s.trim() + ' ';
      if ((i + 1) % 4 === 0 || i === sentences.length - 1) {
        segments.push({ start: 0, end: 0, text: chunk.trim() });
        chunk = '';
      }
    });
    return segments;
  };

  const formatSegmentTimestamp = (seconds: number) => {
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    if (h > 0) {
      return `${h.toString().padStart(2, '0')}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
    }
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  };

  /**
   * URL / file / YouTube: flowing article-style paragraphs (matches plain-text cache output).
   * Ignores Whisper phrase boundaries — those create choppy blocks when read from Redis JSON.
   */
  const formatMediaTranscriptParagraphs = (segments: Segment[]): string[] => {
    const fullText = segments
      .map((s) => s.text.trim())
      .filter(Boolean)
      .join(' ')
      .replace(/\s+/g, ' ');

    if (!fullText) return [];

    const sentences =
      fullText.match(/[^.!?…]+[.!?…]+|[^.!?…]+$/g)?.map((s) => s.trim()).filter(Boolean) ||
      [fullText];

    // Unpunctuated source (e.g. some auto-style captions) collapses into one
    // giant "sentence" — grouping by sentence would render a single wall of
    // text. Fall back to word-count paragraphs so it still reads in blocks.
    // (New transcriptions avoid this: the backend now skips unpunctuated
    // captions and transcribes with punctuation instead.)
    const wordList = fullText.split(' ');
    if (sentences.length <= 2 && wordList.length > 80) {
      const WORDS_PER_PARAGRAPH = 70;
      const paras: string[] = [];
      for (let i = 0; i < wordList.length; i += WORDS_PER_PARAGRAPH) {
        paras.push(wordList.slice(i, i + WORDS_PER_PARAGRAPH).join(' '));
      }
      return paras;
    }

    const SENTENCES_PER_PARAGRAPH = 5;
    const paragraphs: string[] = [];
    for (let i = 0; i < sentences.length; i += SENTENCES_PER_PARAGRAPH) {
      paragraphs.push(sentences.slice(i, i + SENTENCES_PER_PARAGRAPH).join(' '));
    }
    return paragraphs;
  };

  const capitalizeParagraph = (text: string) => {
    const cleaned = text.trim();
    if (!cleaned) return '';
    return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
  };

  // Who to print in front of a turn.
  //
  // A stored conversation names its own speakers (`speaker` per turn) — the
  // Page name and the visitor's real name, resolved when it was saved, so a
  // transcript stays readable after the Page is renamed or disconnected.
  //
  // Older transcripts have no `speaker`, so they fall back by source. "You" is
  // right for voice_ai, where the owner is the one talking, and wrong for a
  // Messenger or website conversation, where the owner is READING what a
  // stranger said to their assistant.
  const speakerLabel = (seg: Segment): string => {
    if (seg.speaker) return seg.speaker;
    const src = task?.source_type;
    if (seg.role === 'user') {
      return src === 'messenger' || src === 'widget_chat' ? 'Visitor' : 'You';
    }
    return 'Assistant';
  };

  const getFormattedTranscript = (rawTranscript: string) => {
    try {
      const segments = parseTranscript(rawTranscript, isLiveTranscript);
      if (!segments || segments.length === 0) return rawTranscript;
      if (isLiveTranscript) {
        // Live transcripts: one [MM:SS] line per sentence, no speaker prefix
        // (live capture is speaker-free as of the recent refactor).
        return segments
          .map((seg) => {
            const cleaned = seg.text.trim();
            const display = cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
            // Chat Assistant turns are labelled; live/url/file segments carry no
            // role and stay bare, so those transcripts render exactly as before.
            const who = seg.role ? `${speakerLabel(seg)}: ` : '';
            return `[${formatSegmentTimestamp(seg.start)}] ${who}${display}`;
          })
          .join('\n');
      }
      const paragraphs = formatMediaTranscriptParagraphs(segments);
      return paragraphs.map((para) => capitalizeParagraph(para)).join('\n\n');
    } catch (e) {
      return rawTranscript;
    }
  };


  const copyToClipboard = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      showToast({ type: 'error', message: 'Failed to copy to clipboard.' });
    }
  };

  const downloadFile = (content: string, extension: string, mimeType: string) => {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${task?.source_name || 'transcript'}_ai_result.${extension}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  // ── Card icon mapping ──────────────────────────────────────────────
  const getCardIcon = (cardId: string) => {
    const id = cardId.toLowerCase();
    if (id.startsWith('summary') || id.startsWith('summarise') || id.startsWith('overview') || id.startsWith('episode') || id.startsWith('message') || id.startsWith('pitch') || id.startsWith('document') || id.startsWith('session') || id.startsWith('news') || id.startsWith('blog') || id.startsWith('interview') || id.startsWith('meeting') || id.startsWith('conversation'))
      return <Sparkles size={16} />;
    if (id.startsWith('action') || id.startsWith('tasks') || id.startsWith('steps') || id.startsWith('key_steps') || id.startsWith('decisions') || id.startsWith('action_plan') || id.startsWith('action_required') || id.startsWith('application'))
      return <CheckSquare size={16} />;
    if (id.startsWith('email') || id.startsWith('draft') || id.startsWith('followup') || id.startsWith('follow'))
      return <Mail size={16} />;
    if (id.startsWith('quote') || id.startsWith('notable') || id.startsWith('key_quotes') || id.startsWith('reactor') || id.startsWith('highlight'))
      return <MessageSquare size={16} />;
    if (id.startsWith('key') || id.startsWith('takeaway') || id.startsWith('core') || id.startsWith('verdict') || id.startsWith('key_insights') || id.startsWith('key_themes') || id.startsWith('key_points') || id.startsWith('key_concepts') || id.startsWith('key_facts') || id.startsWith('key_moments') || id.startsWith('key_clauses'))
      return <Star size={16} />;
    if (id.startsWith('social') || id.startsWith('seo') || id.startsWith('further') || id.startsWith('show_notes') || id.startsWith('topics'))
      return <Share2 size={16} />;
    if (id.startsWith('guest') || id.startsWith('bio') || id.startsWith('profile') || id.startsWith('reflection'))
      return <User size={16} />;
    if (id.startsWith('client') || id.startsWith('proposal') || id.startsWith('cost') || id.startsWith('objection') || id.startsWith('competitor') || id.startsWith('risk') || id.startsWith('next') || id.startsWith('plans_'))
      return <Target size={16} />;
    if (id.startsWith('timeline') || id.startsWith('prerequisites') || id.startsWith('phases') || id.startsWith('study') || id.startsWith('quiz') || id.startsWith('tips'))
      return <Clock size={16} />;
    return <FileText size={16} />;
  };

  // ── Loading / error states ─────────────────────────────────────────
  if (loading) {
    return (
      <div className="w-full flex-1 flex items-center justify-center">
        <Loader2 className="animate-spin text-primary" size={48} />
      </div>
    );
  }

  if (error || !task) {
    return (
      <div className="w-full max-w-[1200px] mx-auto px-6 py-8">
        <div className="text-error bg-error/10 p-6 rounded-lg border border-error/30 text-center font-semibold">
          {error || 'Transcript not found'}
        </div>
      </div>
    );
  }

  const videoId = task?.source_name ? getYoutubeVideoId(task.source_name) : null;

  return (
    <div className="w-full h-full flex flex-col lg:flex-row bg-background">

      {/* Mobile Tabs */}
      <div className="flex lg:hidden bg-surface-container p-1 shrink-0 border-b border-outline/30">
        <button
          onClick={() => setMobileTab('transcript')}
          className={`flex-1 py-3 text-sm font-bold transition-all ${mobileTab === 'transcript' ? 'bg-primary/10 text-primary border-b-2 border-primary' : 'text-on-surface-variant'}`}
        >
          Transcript
        </button>
        <button
          onClick={() => setMobileTab('studio')}
          className={`flex-1 py-3 text-sm font-bold transition-all ${mobileTab === 'studio' ? 'bg-secondary/10 text-secondary border-b-2 border-secondary' : 'text-on-surface-variant'}`}
        >
           Studio AI
        </button>
      </div>

      {/* ── LEFT COLUMN: Transcript (untouched) ── */}
      <div className={`flex-1 flex flex-col border-r border-outline/30 relative min-w-0 ${mobileTab !== 'transcript' ? 'hidden lg:flex' : 'flex'}`}>

        {/* Header */}
        <div className="px-6 lg:px-10 pt-8 pb-6 border-b border-outline/30 shrink-0 bg-surface">
           <Link
             to="/transcripts"
             className="text-xs font-semibold text-on-surface-variant hover:text-primary flex items-center gap-1.5 mb-4 w-fit transition-colors"
           >
             <ArrowLeft size={14} /> Transcripts
           </Link>

           <h1 className="text-2xl font-bold font-display text-on-surface mb-4 truncate">
             {task.source_name || 'Untitled Transcript'}
           </h1>

           <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
             {/* Badges */}
             <div className="flex flex-wrap items-center gap-2 lg:gap-3">
               <span className="flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold bg-green/10 text-green border border-green/20">
                 <CheckSquare size={12} /> Done
               </span>
               {task.completed_at && (() => {
                 const d = new Date(task.completed_at * 1000);
                 const label = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
                 return (
                   <span className="flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold text-on-surface-variant border border-outline/30">
                     <Clock size={12} /> {label}
                   </span>
                 );
               })()}
               {!task.completed_at && (
                 <span className="flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold text-on-surface-variant border border-outline/30">
                   <Clock size={12} /> {task.duration || '—'}
                 </span>
               )}
             </div>

             {/* Actions */}
             <div className="flex flex-wrap items-center gap-2">
                {/* Translation controls */}
                <div className="flex items-center gap-2">
                  {restoringState && !translatedText && (
                    <div className="flex items-center gap-1.5 px-3 py-1.5">
                      <div className="w-24 h-5 bg-surface-container rounded-md animate-pulse" />
                    </div>
                  )}

                  {!restoringState && detectedLanguage && !translatedText && (
                    <button
                      onClick={handleTranslate}
                      disabled={isTranslating}
                      className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold
                                 bg-primary/10 text-primary hover:bg-primary/20 rounded-lg
                                 transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      {isTranslating ? (
                        <><Loader2 size={12} className="animate-spin" /> Translating...</>
                      ) : (
                        <>Translate to English</>
                      )}
                    </button>
                  )}

                  {translatedText && (
                    <div className="flex items-center bg-surface-container rounded-lg p-0.5 text-xs font-semibold">
                      <button
                        onClick={() => setShowingTranslation(false)}
                        className={`px-3 py-1.5 rounded-md transition-all ${
                          !showingTranslation
                            ? 'bg-white shadow-sm text-on-surface'
                            : 'text-on-surface-variant hover:text-on-surface'
                        }`}
                      >
                        Original
                      </button>
                      <button
                        onClick={() => setShowingTranslation(true)}
                        className={`px-3 py-1.5 rounded-md transition-all ${
                          showingTranslation
                            ? 'bg-white shadow-sm text-on-surface'
                            : 'text-on-surface-variant hover:text-on-surface'
                        }`}
                      >
                        English
                      </button>
                    </div>
                  )}

                  {translationError && (
                    <span className="text-xs text-error">{translationError}</span>
                  )}
                </div>

                <button
                  onClick={() => displayedTranscript && copyToClipboard(getFormattedTranscript(displayedTranscript))}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-semibold text-on-surface-variant hover:bg-surface-container hover:text-on-surface border border-outline/30 transition-colors"
                >
                  <Copy size={14} /> Copy
                </button>
                <button
                  onClick={() => displayedTranscript && downloadFile(getFormattedTranscript(displayedTranscript), 'txt', 'text/plain')}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-semibold text-on-surface-variant hover:bg-surface-container hover:text-on-surface border border-outline/30 transition-colors"
                >
                  <FileDown size={14} /> Export
                </button>
             </div>
           </div>
        </div>

        {videoId && (
           <div className="w-full aspect-video bg-black shrink-0 border-b border-outline/30 relative z-10">
             <iframe
               src={`https://www.youtube.com/embed/${videoId}?rel=0`}
               className="w-full h-full"
               allowFullScreen
               allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
             />
           </div>
        )}

        {/* Transcript Text */}
        <div className="flex-1 overflow-y-auto px-6 lg:px-10 py-8 bg-surface relative scroll-smooth">
           {isTranslating ? (
             <div id="translation-output" className="w-full text-[15px] text-on-surface leading-[1.85] tracking-[0.01em] whitespace-pre-wrap min-h-[100px]">
               {translatedText || (
                 <div className="flex items-center gap-3 text-on-surface-variant italic py-8 justify-center">
                   <Loader2 className="animate-spin" size={20} />
                   Translating transcript (this may take a few minutes)...
                 </div>
               )}
             </div>
           ) : displayedTranscript ? (
             <div className="w-full flex flex-col gap-3">
               {(() => {
                  if (isLiveTranscript) {
                    const liveSegments = parseTranscript(displayedTranscript, true);
                    if (liveSegments.length === 0) {
                      return (
                        <p className="text-[15px] text-on-surface leading-[1.85] whitespace-pre-wrap">
                          {displayedTranscript}
                        </p>
                      );
                    }
                    // Flat timestamped list — one row per sentence, no speaker
                    // grouping. Matches the live-capture view exactly.
                    return liveSegments.map((seg, idx) => {
                      const cleaned = seg.text.trim();
                      const display = cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
                      return (
                        <div key={idx} className="flex gap-4 items-baseline">
                          <span className="shrink-0 w-14 text-[11px] font-mono text-on-surface-variant tabular-nums">
                            {formatSegmentTimestamp(seg.start)}
                          </span>
                          <p className="text-[15px] text-on-surface leading-7 flex-1">
                            {display}
                          </p>
                        </div>
                      );
                    });
                  }

                  const segments = parseTranscript(displayedTranscript, false);
                  const paragraphs = formatMediaTranscriptParagraphs(segments);
                  return paragraphs.map((para, idx) => (
                    <p
                      key={idx}
                      className="text-[15px] text-on-surface leading-[1.85] tracking-[0.01em] mb-6 last:mb-0"
                    >
                      {capitalizeParagraph(para)}
                    </p>
                  ));
               })()}
             </div>
           ) : (
             <div className="h-full flex flex-col items-center justify-center text-on-surface-variant gap-4">
               <Loader2 className="animate-spin" size={32} />
               <p className="text-sm font-medium">Generating transcript...</p>
             </div>
           )}
        </div>
      </div>

      {/* ── RIGHT COLUMN: Studio AI (rebuilt) ── */}
      <div className={`w-full lg:w-[30%] shrink-0 bg-surface-container-low flex flex-col border-l border-outline/30 ${mobileTab !== 'studio' ? 'hidden lg:flex' : 'flex'}`}>

        {/* Studio AI Header */}
        <div className="px-6 py-5 border-b border-outline/30 bg-surface-container-low shrink-0">
          <div className="flex items-center gap-2 text-primary mb-1">
            <Star size={18} className="fill-primary" />
            <h2 className="text-lg font-bold font-display text-on-surface">Studio AI</h2>
          </div>

          {/* Detection status row */}
          {detecting ? (
            <div className="flex items-center gap-2 text-on-surface-variant text-sm">
              <Loader2 size={14} className="animate-spin" />
              Detecting content type...
            </div>
          ) : detectedType ? (
            <div className="flex items-center justify-between">
              <span className="px-3 py-1 rounded-full text-xs font-bold
                               bg-primary/10 text-primary border border-primary/20 capitalize">
                {detectedType.replace('_', ' ')} · {Math.round(detectionConfidence * 100)}%
              </span>
              <button
                onClick={() => {
                  setDetectedType(null);
                  setCards([]);
                  setCardStates({});
                }}
                className="text-xs text-on-surface-variant hover:text-primary transition-colors"
              >
                Not {detectedType.replace('_', ' ')}? Redetect
              </button>
            </div>
          ) : (
            <p className="text-sm text-on-surface-variant mt-1">Run AI cards on this transcript</p>
          )}

          {/* AI Cards indicator. Free (non-trial) has no complimentary allowance,
              so show the per-card credit price instead of a "0 left" counter. */}
          {user && !isLocked && (
            <div className="flex items-center gap-1 text-xs text-on-surface-variant mt-1">
              <Sparkles size={11} />
              <span>
                {cardAllowance > 0 ? (
                  <>
                    {`${Math.max(0, cardAllowance - (user.ai_cards_used_today || 0))} free AI cards left today`}
                    {' · '}
                    <span className="text-on-surface-variant/60">then 1 credit each</span>
                  </>
                ) : (
                  <>1 credit per AI card</>
                )}
              </span>
            </div>
          )}
        </div>

        {isLocked ? (
          <div className="flex-1 flex flex-col items-center justify-center gap-4 p-6 text-center">
            <div className="w-12 h-12 rounded-full bg-surface-container flex items-center justify-center">
              <Lock size={20} className="text-on-surface-variant" />
            </div>
            <div>
              <p className="font-bold text-on-surface">Studio AI Locked</p>
              <p className="text-sm text-on-surface-variant mt-1">
                Studio AI is included on every paid plan (and during your free trial).
                Subscribe to unlock summaries, action items, and Q&A.
              </p>
            </div>
            <div className="flex items-center gap-3">
              <button onClick={() => navigate('/pricing')} className="px-4 py-2 bg-primary text-white rounded-lg text-sm font-bold hover:brightness-110 transition-all">
                View Plans
              </button>
              <button onClick={() => navigate('/help#plans')} className="text-sm font-semibold text-on-surface-variant hover:text-primary transition-colors">
                Learn more
              </button>
            </div>
          </div>
        ) : (
          <>
        {/* Card list */}
        <div className="flex-1 overflow-y-auto p-6 flex flex-col gap-4">

          <Hint id="ai_cards" autoDismiss={cardOpened} className="shrink-0">
            These are AI-generated summaries and insights from your transcript. Click any card to expand and read the full version.
          </Hint>

          {/* Skeleton while detecting */}
          {detecting && (
            <>
              <div className="bg-surface border border-outline/40 rounded-xl h-[56px] animate-pulse" />
              <div className="bg-surface border border-outline/40 rounded-xl h-[56px] animate-pulse" />
              <div className="bg-surface border border-outline/40 rounded-xl h-[56px] animate-pulse" />
            </>
          )}

          {/* Interview Q&A — pre-populated from the live session.
              Only for live interview sessions that captured Q&A; no
              Generate button since the answers already exist. */}
          {interviewQA.length > 0 && (
            <div className="bg-surface border border-outline/40 rounded-xl overflow-hidden shadow-sm shrink-0">
              <button
                onClick={() => setInterviewQAExpanded(v => !v)}
                className="w-full flex items-center justify-between p-4 hover:bg-surface-container-low transition-colors"
              >
                <div className="flex items-center gap-3">
                  <div className="w-8 h-8 rounded-lg bg-surface-container flex items-center justify-center text-primary shrink-0">
                    <MessageCircleQuestion size={16} />
                  </div>
                  <span className="font-bold text-[15px] text-on-surface text-left">Interview Q&amp;A</span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-[11px] text-on-surface-variant/60 font-medium">
                    {interviewQA.length}
                  </span>
                  {interviewQAExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                </div>
              </button>

              {interviewQAExpanded && (
                <div className="p-4 pt-0 border-t border-outline/10 space-y-4">
                  {interviewQA.map((qa, i) => (
                    <div key={i} className="pt-3">
                      {/* Detected question */}
                      <div className="flex items-start gap-2 mb-1.5">
                        <span className="text-[11px] font-bold uppercase tracking-wider text-on-surface-variant/70 shrink-0 mt-0.5">Q</span>
                        <p className="text-[13.5px] font-semibold text-on-surface leading-snug">{qa.question}</p>
                      </div>
                      {/* AI suggested answer */}
                      <div className="flex items-start gap-2">
                        <span className="text-[11px] font-bold uppercase tracking-wider text-primary shrink-0 mt-0.5">A</span>
                        <p className="text-[14px] text-on-surface/90 leading-relaxed">{qa.answer}</p>
                      </div>
                      <button
                        onClick={() => copyToClipboard(qa.answer)}
                        className="flex items-center gap-1 text-xs text-on-surface-variant hover:text-primary transition-colors mt-2 ml-5"
                      >
                        <Copy size={12} /> Copy answer
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Dynamic cards */}
          {!detecting && cards.map(card => {
            const state = cardStates[card.id];
            const currentContent = state?.versions.find(v => v.version === state.currentVersion)?.content;
            const totalVersions = state?.versions.length ?? 0;

            return (
              <div key={card.id} className="bg-surface border border-outline/40 rounded-xl overflow-hidden shadow-sm shrink-0">
                {/* Card header */}
                <button
                  onClick={() => handleExpandCard(card.id)}
                  className="w-full flex items-center justify-between p-4 hover:bg-surface-container-low transition-colors"
                >
                  <div className="flex items-center gap-3">
                    <div className="w-8 h-8 rounded-lg bg-surface-container flex items-center justify-center text-primary shrink-0">
                      {getCardIcon(card.id)}
                    </div>
                    <span className="font-bold text-[15px] text-on-surface text-left">{card.label}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {state?.expanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                  </div>
                </button>

                {/* Card body */}
                {state?.expanded && (
                  <div className="p-4 pt-0 border-t border-outline/10">

                    {/* Generating spinner */}
                    {state.generating && (
                      <div className="flex items-center gap-2 text-on-surface-variant py-3">
                        <Loader2 size={16} className="animate-spin" />
                        <span className="text-sm">Generating...</span>
                      </div>
                    )}

                    {/* No content yet — show Generate button */}
                    {!state.generating && !currentContent && (
                      <div className="pt-3">
                        <button
                          onClick={() => handleGenerateCard(card.id)}
                          className="w-full py-2 bg-primary/10 text-primary hover:bg-primary/20
                                     rounded-lg text-sm font-bold transition-all
                                     flex items-center justify-center gap-2"
                        >
                          <Sparkles size={14} /> Generate
                        </button>
                        <p className="text-[11px] text-on-surface-variant/60 text-center mt-1">
                          1 AI credit
                        </p>
                      </div>
                    )}

                    {/* Content exists */}
                    {!state.generating && currentContent && (
                      <div className="mt-3">

                        {/* Content text */}
                        <div className="text-[14px] text-on-surface leading-relaxed">
                          <MarkdownContent content={currentContent} />
                        </div>

                        {/* Version navigator + actions */}
                        <div className="flex items-center justify-between mt-4 pt-3 border-t border-outline/10">

                          {/* Version navigator — only shown if more than 1 version */}
                          {totalVersions > 1 ? (
                            <div className="flex items-center gap-2 text-xs text-on-surface-variant">
                              <span>
                                {state.versions.findIndex(v => v.version === state.currentVersion) + 1}
                                {' / '}
                                {totalVersions}
                              </span>
                            </div>
                          ) : <div />}

                          {/* Action buttons */}
                          <div className="flex items-center gap-3">
                            <button
                              onClick={() => copyToClipboard(currentContent)}
                              className="flex items-center gap-1 text-xs text-on-surface-variant hover:text-primary transition-colors"
                            >
                              <Copy size={12} /> Copy
                            </button>
                            <button
                              onClick={() => handleRegenerate(card.id)}
                              disabled={state.generating}
                              className="flex items-center gap-1 text-xs text-on-surface-variant hover:text-primary transition-colors disabled:opacity-40"
                            >
                              <Sparkles size={12} />
                              {state.queue.length > 0
                                ? `Next version (${state.queue.length} left)`
                                : 'Regenerate'}
                            </button>
                          </div>
                        </div>

                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}

          {/* Ask Anything card — always rendered after detected cards */}
          {!detecting && (
            <div className="bg-surface border border-outline/40 rounded-xl overflow-hidden shadow-sm shrink-0">
              <div className="p-4 flex items-center gap-3 border-b border-outline/10">
                <div className="w-8 h-8 rounded-lg bg-surface-container flex items-center justify-center text-primary">
                  <MessageSquare size={16} />
                </div>
                <span className="font-bold text-[15px] text-on-surface">Ask anything</span>
              </div>
              <div className="p-4">
                <textarea
                  value={customPrompt}
                  onChange={e => setCustomPrompt(e.target.value)}
                  placeholder="Ask anything about this transcript..."
                  className="w-full text-sm bg-surface-container rounded-lg p-3
                             border border-outline/30 focus:outline-none
                             focus:border-primary resize-none text-on-surface
                             placeholder:text-on-surface-variant/50"
                  rows={3}
                />
                {customResult && (
                  <div className="mt-3 text-[14px] text-on-surface leading-relaxed
                                  whitespace-pre-wrap bg-surface-container rounded-lg p-3">
                    <MarkdownContent content={customResult} />
                    <button
                      onClick={() => copyToClipboard(customResult)}
                      className="flex items-center gap-1 text-xs text-on-surface-variant
                                 hover:text-primary transition-colors mt-2"
                    >
                      <Copy size={12} /> Copy
                    </button>
                  </div>
                )}
                <button
                  onClick={handleCustomGenerate}
                  disabled={!customPrompt.trim() || generatingCustom}
                  className="w-full py-2 mt-2 bg-primary text-white rounded-lg text-sm font-bold
                             disabled:opacity-50 disabled:cursor-not-allowed
                             flex items-center justify-center gap-2 transition-all hover:brightness-110"
                >
                  {generatingCustom
                    ? <><Loader2 size={14} className="animate-spin" /> Generating...</>
                    : <><Sparkles size={14} /> Ask</>}
                </button>
              </div>
            </div>
          )}
        </div>


          </>
        )}
      </div>

    </div>
  );
}
