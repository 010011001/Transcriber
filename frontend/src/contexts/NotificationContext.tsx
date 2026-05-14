import React, { createContext, useContext } from 'react';
import { useNotifications, Notification, NewNotification } from '../hooks/useNotifications';
import { useAuth } from './AuthContext';

interface NotificationContextType {
  notifications: Notification[];
  unreadCount: number;
  fetchNotifications: () => Promise<void>;
  pushLocalNotification: (notif: NewNotification) => void;
  markAllRead: () => Promise<void>;
  markOneRead: (id: string) => Promise<void>;
  clearAll: () => Promise<void>;
}

const NotificationContext = createContext<NotificationContextType>({
  notifications: [],
  unreadCount: 0,
  fetchNotifications: async () => {},
  pushLocalNotification: () => {},
  markAllRead: async () => {},
  markOneRead: async () => {},
  clearAll: async () => {},
});

export function NotificationProvider({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const notifs = useNotifications(!!user);

  return (
    <NotificationContext.Provider value={notifs}>
      {children}
    </NotificationContext.Provider>
  );
}

export function useNotificationContext() {
  return useContext(NotificationContext);
}
