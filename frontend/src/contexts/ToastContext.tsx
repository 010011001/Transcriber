import { createContext, useContext, useState, useCallback, useRef } from 'react';
import type { ReactNode } from 'react';
import type { ToastType, ToastData } from '../utils/errorMessages';

/* ── Types ──────────────────────────────────────────────────────── */

interface ToastItem {
  id: number;
  message: string;
  type: ToastType;
  visible: boolean;
}

interface ToastContextValue {
  showToast: (data: ToastData) => void;
  showError: (message: string) => void;
  showWarning: (message: string) => void;
  showSuccess: (message: string) => void;
  showInfo: (message: string) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

/**
 * Defensive coercion: callers occasionally pass a non-string (e.g. an API
 * `detail` object like {error, message}) straight to showError. Without this,
 * React would render "[object Object]" or throw "Objects are not valid as a
 * React child". Always resolve to a safe display string.
 */
function coerceMessage(msg: unknown): string {
  if (typeof msg === 'string') return msg.trim() || 'Something went wrong. Please try again.';
  if (msg && typeof msg === 'object') {
    const m = msg as Record<string, unknown>;
    if (typeof m.message === 'string') return m.message;
    if (typeof m.detail === 'string') return m.detail;
    if (m.detail && typeof m.detail === 'object' && typeof (m.detail as any).message === 'string') {
      return (m.detail as any).message;
    }
  }
  return 'Something went wrong. Please try again.';
}

/* ── Provider ───────────────────────────────────────────────────── */

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const idRef = useRef(0);

  const removeToast = useCallback((id: number) => {
    setToasts(prev => prev.filter(t => t.id !== id));
  }, []);

  const hideToast = useCallback((id: number) => {
    setToasts(prev => prev.map(t => t.id === id ? { ...t, visible: false } : t));
    // Remove from DOM after fade-out animation
    setTimeout(() => removeToast(id), 300);
  }, [removeToast]);

  const showToast = useCallback((data: ToastData) => {
    const id = ++idRef.current;
    const message = coerceMessage(data.message);
    setToasts(prev => {
      // Cap at 3 visible toasts — remove oldest if needed
      const updated = prev.length >= 3 ? prev.slice(1) : prev;
      return [...updated, { id, message, type: data.type, visible: true }];
    });
    // Auto-dismiss after 5 seconds
    setTimeout(() => hideToast(id), 5000);
  }, [hideToast]);

  const showError = useCallback((msg: string) => showToast({ type: 'error', message: msg }), [showToast]);
  const showWarning = useCallback((msg: string) => showToast({ type: 'warning', message: msg }), [showToast]);
  const showSuccess = useCallback((msg: string) => showToast({ type: 'success', message: msg }), [showToast]);
  const showInfo = useCallback((msg: string) => showToast({ type: 'info', message: msg }), [showToast]);

  return (
    <ToastContext.Provider value={{ showToast, showError, showWarning, showSuccess, showInfo }}>
      {children}

      {/* ── Toast container ──────────────────────────────────── */}
      <div
        style={{
          position: 'fixed',
          bottom: 24,
          left: '50%',
          transform: 'translateX(-50%)',
          zIndex: 9999,
          display: 'flex',
          flexDirection: 'column',
          gap: 8,
          pointerEvents: 'none',
          width: 'max-content',
          maxWidth: '90vw',
        }}
      >
        {toasts.map(toast => (
          <Toast
            key={toast.id}
            toast={toast}
            onClose={() => hideToast(toast.id)}
          />
        ))}
      </div>
    </ToastContext.Provider>
  );
}

/* ── Hook ───────────────────────────────────────────────────────── */

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error('useToast must be used within <ToastProvider>');
  return ctx;
}

/* ── Individual toast ───────────────────────────────────────────── */

const ICONS: Record<ToastType, string> = {
  error: '✕',
  warning: '!',
  info: 'i',
  success: '✓',
};

const STYLE_MAP: Record<ToastType, { bg: string; border: string; text: string; iconBg: string }> = {
  error:   { bg: '#fef2f2', border: '#fecaca', text: '#991b1b', iconBg: '#fee2e2' },
  warning: { bg: '#fffbeb', border: '#fde68a', text: '#92400e', iconBg: '#fef3c7' },
  info:    { bg: '#eff6ff', border: '#bfdbfe', text: '#1e40af', iconBg: '#dbeafe' },
  success: { bg: '#f0fdf4', border: '#bbf7d0', text: '#166534', iconBg: '#dcfce7' },
};

function Toast({ toast, onClose }: { toast: ToastItem; onClose: () => void }) {
  const s = STYLE_MAP[toast.type];

  return (
    <div
      style={{
        pointerEvents: 'auto',
        display: 'flex',
        alignItems: 'center',
        gap: 10,
        padding: '12px 16px',
        borderRadius: 12,
        border: `1px solid ${s.border}`,
        background: s.bg,
        color: s.text,
        fontSize: 14,
        fontFamily: "'Inter', sans-serif",
        boxShadow: '0 4px 20px rgba(0,0,0,0.08)',
        transition: 'opacity 0.3s ease, transform 0.3s ease',
        opacity: toast.visible ? 1 : 0,
        transform: toast.visible ? 'translateY(0)' : 'translateY(12px)',
        maxWidth: 420,
      }}
    >
      <div
        style={{
          width: 22,
          height: 22,
          borderRadius: '50%',
          background: s.iconBg,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontSize: 11,
          fontWeight: 700,
          flexShrink: 0,
        }}
      >
        {ICONS[toast.type]}
      </div>
      <span style={{ flex: 1, lineHeight: 1.4 }}>{toast.message}</span>
      <span
        onClick={onClose}
        style={{
          fontSize: 18,
          cursor: 'pointer',
          opacity: 0.5,
          padding: '0 2px',
          lineHeight: 1,
        }}
        role="button"
        aria-label="Dismiss"
      >
        ×
      </span>
    </div>
  );
}
