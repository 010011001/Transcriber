import { useState, useRef, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell, Trash2 } from 'lucide-react';
import { useNotificationContext } from '../contexts/NotificationContext';
import type { Notification } from '../hooks/useNotifications';

const TYPE_ICONS: Record<string, string> = {
  transcription: '🎙️',
  translation: '🌐',
  ai_card: '✨',
  credits: '⚡',
  subscription: '🌟',
};

// Notifications carry the same `type` for both outcomes (e.g. "transcription"
// for complete AND failed), so derive success/failure from the title/message and
// show a distinct icon — otherwise a failed event looks identical to a success.
// FAIL is checked FIRST and includes negated phrasings ("not completed",
// "didn't go through") so e.g. "Payment not completed" is never read as success
// just because it contains the word "completed".
const FAIL_RE = /\b(fail|failed|error|unsuccessful|couldn'?t|could ?not|did ?n'?t|denied|declined|insufficient|cancell?ed|not completed|not complete)\b/i;
const OK_RE = /\b(complete|completed|ready|saved|success|succeeded|activated|purchased|done)\b/i;

function statusIcon(n: Notification): string {
  const text = `${n.title} ${n.message}`;
  if (FAIL_RE.test(text)) return '❌';   // failure wins over a stray "completed"
  if (OK_RE.test(text)) return '✅';
  return TYPE_ICONS[n.type] || '🔔';
}

function timeAgo(date: string): string {
  const seconds = Math.floor((Date.now() - new Date(date).getTime()) / 1000);
  if (seconds < 60) return 'just now';
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

export default function NotificationBell() {
  const [open, setOpen] = useState(false);
  const { notifications, unreadCount, markAllRead, markOneRead, clearAll } = useNotificationContext();
  const ref = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();

  // Close dropdown on outside click
  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, []);

  async function handleNotificationClick(n: Notification) {
    if (!n.is_read) await markOneRead(n.id);
    setOpen(false);
    if (n.link) navigate(n.link);
  }

  async function handleClearAll() {
    await clearAll();
  }

  return (
    <div ref={ref} className="relative">
      {/* Bell button */}
      <button
        onClick={() => setOpen(o => !o)}
        className="relative p-1.5 rounded-lg text-on-surface-variant hover:bg-surface-container transition-colors"
        aria-label="Notifications"
        id="notification-bell"
      >
        <Bell size={18} />
        {unreadCount > 0 && (
          <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 flex items-center justify-center bg-error text-on-error text-[10px] font-bold rounded-full px-1 leading-none">
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {/* Dropdown */}
      {open && (
        <div className="absolute right-0 top-10 w-80 bg-surface border border-outline rounded-xl shadow-glow z-50 overflow-hidden">
          {/* Header */}
          <div className="flex items-center justify-between px-4 py-3 border-b border-outline">
            <span className="text-sm font-semibold text-on-surface">
              Notifications
            </span>
            <div className="flex items-center gap-3">
              {unreadCount > 0 && (
                <button
                  onClick={markAllRead}
                  className="text-xs font-medium text-secondary hover:opacity-70 transition-opacity"
                >
                  Mark all read
                </button>
              )}
              {notifications.length > 0 && (
                <button
                  onClick={handleClearAll}
                  className="text-xs font-medium text-error hover:opacity-70 transition-opacity flex items-center gap-1"
                  title="Clear all notifications"
                >
                  <Trash2 size={12} />
                  Clear
                </button>
              )}
            </div>
          </div>

          {/* Notification list */}
          <div className="max-h-96 overflow-y-auto">
            {notifications.length === 0 ? (
              <div className="py-10 text-center text-sm text-on-surface-variant">
                No notifications yet
              </div>
            ) : (
              notifications.map(n => (
                <div
                  key={n.id}
                  onClick={() => handleNotificationClick(n)}
                  className={`flex gap-3 px-4 py-3 border-b border-outline/50 cursor-pointer hover:bg-surface-container-low transition-colors ${
                    !n.is_read ? 'bg-surface-container-low' : ''
                  }`}
                >
                  <span className="text-base flex-shrink-0 mt-0.5">
                    {statusIcon(n)}
                  </span>
                  <div className="flex-1 min-w-0">
                    <div className={`text-[13px] leading-snug text-on-surface ${!n.is_read ? 'font-semibold' : 'font-normal'}`}>
                      {n.title}
                    </div>
                    <div className="text-xs text-on-surface-variant leading-relaxed mt-0.5 line-clamp-2">
                      {n.message}
                    </div>
                    <div className="text-[11px] text-on-surface-variant opacity-50 mt-1">
                      {timeAgo(n.created_at)}
                    </div>
                  </div>
                  {!n.is_read && (
                    <div className="w-2 h-2 rounded-full bg-secondary flex-shrink-0 mt-2" />
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
