import { useState, useCallback, useEffect, useRef } from 'react';
import { api } from '../lib/api';

export interface Notification {
  id: string;
  type: 'transcription' | 'translation' | 'ai_card' | 'credits' | 'subscription';
  title: string;
  message: string;
  is_read: boolean;
  link?: string;
  created_at: string;
}

export type NewNotification = Omit<Notification, 'id' | 'created_at' | 'is_read'> & {
  // Optional per-event anchor (e.g. payment_id) so the backend can dedup
  // repeated creates (e.g. a payment-result page reload re-running verify).
  dedup_key?: string;
};

export function useNotifications(isAuthenticated: boolean = false) {
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  // Track temp notifications in a ref so fetchNotifications doesn't need state deps
  const tempNotifsRef = useRef<Notification[]>([]);

  const fetchNotifications = useCallback(async () => {
    if (!isAuthenticated) return; // Skip for unauthenticated users
    try {
      const res = await api.get('/api/notifications');
      const dbNotifs: Notification[] = res.data.notifications;
      const dbUnread: number = res.data.unread_count;

      // Get current temp notifications from the ref
      const currentTemps = tempNotifsRef.current;

      // Deduplicate: drop temp notifications that now have a matching DB record
      const survivingTemps = currentTemps.filter(
        t => !dbNotifs.some(d => d.title === t.title && d.message === t.message)
      );

      // Update the ref with surviving temps
      tempNotifsRef.current = survivingTemps;

      // Merge: temp notifications on top, then DB notifications
      setNotifications([...survivingTemps, ...dbNotifs]);

      // Count unread: DB unread + unread temp notifications
      const tempUnread = survivingTemps.filter(n => !n.is_read).length;
      setUnreadCount(dbUnread + tempUnread);
    } catch {
      // Silently fail — notifications are non-critical
    }
  }, [isAuthenticated]);

  const markAllRead = useCallback(async () => {
    try {
      await api.post('/api/notifications/read');
      setNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
      // Also mark temp notifications as read
      tempNotifsRef.current = tempNotifsRef.current.map(n => ({ ...n, is_read: true }));
      setUnreadCount(0);
    } catch {}
  }, []);

  const markOneRead = useCallback(async (id: string) => {
    try {
      // For temp notifications, don't call the API
      if (id.startsWith('temp-')) {
        setNotifications(prev =>
          prev.map(n => n.id === id ? { ...n, is_read: true } : n)
        );
        tempNotifsRef.current = tempNotifsRef.current.map(
          n => n.id === id ? { ...n, is_read: true } : n
        );
        setUnreadCount(prev => Math.max(0, prev - 1));
        return;
      }
      await api.post(`/api/notifications/read/${id}`);
      setNotifications(prev =>
        prev.map(n => n.id === id ? { ...n, is_read: true } : n)
      );
      setUnreadCount(prev => Math.max(0, prev - 1));
    } catch {}
  }, []);

  const clearAll = useCallback(async () => {
    try {
      await api.delete('/api/notifications');
      setNotifications([]);
      tempNotifsRef.current = [];
      setUnreadCount(0);
    } catch {}
  }, []);

  // Optimistic: instantly push a notification into local state.
  // Temp notifications persist across DB fetches until matched by a DB record.
  const pushLocalNotification = useCallback((notif: NewNotification) => {
    const tempNotif: Notification = {
      ...notif,
      id: `temp-${Date.now()}`,
      is_read: false,
      created_at: new Date().toISOString(),
    };
    // Store in ref so fetchNotifications can preserve it
    tempNotifsRef.current = [tempNotif, ...tempNotifsRef.current];
    setNotifications(prev => [tempNotif, ...prev]);
    setUnreadCount(prev => prev + 1);

    // Persist to DB in the background (fire-and-forget)
    api.post('/api/notifications', {
      type: notif.type,
      title: notif.title,
      message: notif.message,
      link: notif.link,
      dedup_key: notif.dedup_key,
    }).then(() => {
      // Remove from temp ref — the next fetch will pick up the real DB record
      tempNotifsRef.current = tempNotifsRef.current.filter(n => n.id !== tempNotif.id);
    }).catch(() => {
      // Silently fail — the temp notification remains in local state
    });
  }, []);

  // Initial fetch on mount + 60s poll — only when authenticated
  useEffect(() => {
    if (!isAuthenticated) {
      // Clear state when user logs out
      setNotifications([]);
      setUnreadCount(0);
      tempNotifsRef.current = [];
      if (intervalRef.current) clearInterval(intervalRef.current);
      return;
    }
    fetchNotifications();
    intervalRef.current = setInterval(fetchNotifications, 60000);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [isAuthenticated, fetchNotifications]);

  return {
    notifications,
    unreadCount,
    fetchNotifications,
    pushLocalNotification,
    markAllRead,
    markOneRead,
    clearAll,
  };
}
