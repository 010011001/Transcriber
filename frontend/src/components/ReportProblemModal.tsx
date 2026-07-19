import { useState } from 'react';
import { reportBug } from '../lib/api';
import { getRecentErrors } from '../lib/consoleBuffer';

const CATEGORIES = ['transcription', 'billing', 'live', 'ui', 'other'];
const CATEGORY_LABELS: Record<string, string> = {
  transcription: 'Transcription',
  billing: 'Billing & plans',
  live: 'Live transcription',
  ui: 'App / UI',
  other: 'General / suggestion',
};

export default function ReportProblemModal({ onClose }: { onClose: () => void }) {
  const [category, setCategory] = useState('transcription');
  const [whatDoing, setWhatDoing] = useState('');
  const [whatWrong, setWhatWrong] = useState('');
  const [whatExpected, setWhatExpected] = useState('');
  const [screenshot, setScreenshot] = useState<File | null>(null);
  const [status, setStatus] = useState<'idle' | 'sending' | 'done' | 'error'>('idle');
  const [error, setError] = useState('');

  const submit = async () => {
    if (!whatDoing.trim() || !whatWrong.trim()) {
      setError('Please add a short summary and your message.');
      return;
    }
    setStatus('sending');
    setError('');
    try {
      await reportBug({
        category,
        what_doing: whatDoing,
        what_wrong: whatWrong,
        what_expected: whatExpected || undefined,
        page_url: window.location.pathname,
        user_agent: navigator.userAgent,
        client_errors: getRecentErrors(),
        screenshot,
      });
      setStatus('done');
    } catch (e: any) {
      setStatus('error');
      setError(
        e?.response?.status === 429
          ? 'You have sent several reports recently. Please try again later.'
          : 'Could not send your report. Please try again.',
      );
    }
  };

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md rounded-2xl bg-surface p-6 shadow-ambient border border-outline/50"
        onClick={(e) => e.stopPropagation()}
      >
        {status === 'done' ? (
          <div className="text-center">
            <p className="text-lg font-semibold text-on-surface">
              Thanks — we've got your message and will take a look.
            </p>
            <button
              className="mt-4 rounded-full bg-primary px-5 py-2 text-on-primary font-semibold"
              onClick={onClose}
            >
              Close
            </button>
          </div>
        ) : (
          <>
            <h2 className="mb-1 text-lg font-bold text-on-surface">Have an issue or feedback?</h2>
            <p className="mb-4 text-[13px] text-on-surface-variant">
              Questions, suggestions, or something not working — tell us and we'll take a look.
            </p>
            <label className="mb-1 block text-sm text-on-surface-variant">Topic</label>
            <select
              className="mb-3 w-full rounded-lg border border-outline bg-surface p-2 text-on-surface"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {CATEGORY_LABELS[c] ?? c}
                </option>
              ))}
            </select>
            <label className="mb-1 block text-sm text-on-surface-variant">What's this about?</label>
            <textarea
              className="mb-3 w-full rounded-lg border border-outline bg-surface p-2 text-on-surface"
              rows={2}
              placeholder="A short summary"
              value={whatDoing}
              onChange={(e) => setWhatDoing(e.target.value)}
            />
            <label className="mb-1 block text-sm text-on-surface-variant">Tell us more</label>
            <textarea
              className="mb-3 w-full rounded-lg border border-outline bg-surface p-2 text-on-surface"
              rows={3}
              placeholder="Your feedback, question, or what went wrong"
              value={whatWrong}
              onChange={(e) => setWhatWrong(e.target.value)}
            />
            <label className="mb-1 block text-sm text-on-surface-variant">
              Anything you'd like to see? (optional)
            </label>
            <textarea
              className="mb-3 w-full rounded-lg border border-outline bg-surface p-2 text-on-surface"
              rows={2}
              value={whatExpected}
              onChange={(e) => setWhatExpected(e.target.value)}
            />
            <label className="mb-1 block text-sm text-on-surface-variant">
              Attach a screenshot? (optional)
            </label>
            <input
              type="file"
              accept="image/*"
              className="mb-3 w-full text-sm text-on-surface-variant"
              onChange={(e) => {
                const file = e.target.files?.[0] ?? null;
                if (file && file.size > 5 * 1024 * 1024) {
                  setError('Screenshot must be under 5 MB.');
                  return;
                }
                setError('');
                setScreenshot(file);
              }}
            />
            {error && <p className="mb-3 text-sm text-error">{error}</p>}
            <div className="flex justify-end gap-2">
              <button className="rounded-full px-4 py-2 text-on-surface-variant" onClick={onClose}>
                Cancel
              </button>
              <button
                className="rounded-full bg-primary px-5 py-2 text-on-primary font-semibold disabled:opacity-50"
                disabled={status === 'sending'}
                onClick={submit}
              >
                {status === 'sending' ? 'Sending…' : 'Send'}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
