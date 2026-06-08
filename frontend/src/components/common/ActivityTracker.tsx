import React, { createContext, useContext, useEffect, useRef, useState, ReactNode, useCallback } from 'react';
import { useAuth } from '../../contexts/AuthContext';

interface ActivityLockContextType {
  acquireLock: (lockId: string) => void;
  releaseLock: (lockId: string) => void;
  hasLock: (lockId: string) => boolean;
}

export const ActivityLockContext = createContext<ActivityLockContextType | null>(null);

export const useActivityLock = () => {
  const context = useContext(ActivityLockContext);
  if (!context) throw new Error('useActivityLock must be used within an ActivityTracker');
  return context;
};

export const useTranscriptionLock = (isActive: boolean) => {
  const { acquireLock, releaseLock } = useActivityLock();
  
  useEffect(() => {
    if (isActive) {
      acquireLock('live-transcription');
    } else {
      releaseLock('live-transcription');
    }
    return () => releaseLock('live-transcription');
  }, [isActive, acquireLock, releaseLock]);
};

interface ActivityTrackerProps {
  children: ReactNode;
  disabled?: boolean;
}

const IDLE_WARNING_THRESHOLD = 55 * 60 * 1000; // 55 minutes
const IDLE_LOGOUT_THRESHOLD = 60 * 60 * 1000; // 60 minutes
const ACTIVITY_THROTTLE = 10 * 1000; // 10 seconds

export const ActivityTracker = ({ children, disabled = false }: ActivityTrackerProps) => {
  const { logout, user } = useAuth();
  
  const locksRef = useRef<Set<string>>(new Set());
  const lastActivityRef = useRef<number>(Date.now());
  const lastActivityUpdateRef = useRef<number>(Date.now());
  
  const [showWarning, setShowWarning] = useState(false);
  const [countdown, setCountdown] = useState(60);

  const acquireLock = useCallback((lockId: string) => {
    locksRef.current.add(lockId);
  }, []);

  const releaseLock = useCallback((lockId: string) => {
    locksRef.current.delete(lockId);
  }, []);

  const hasLock = useCallback((lockId: string) => {
    return locksRef.current.has(lockId);
  }, []);

  // Track activity with throttling
  useEffect(() => {
    if (disabled || !user) return;

    const trackActivity = () => {
      const now = Date.now();
      if (now - lastActivityUpdateRef.current > ACTIVITY_THROTTLE) {
        lastActivityRef.current = now;
        lastActivityUpdateRef.current = now;
      }
    };

    const events = ['mousemove', 'keydown', 'click', 'scroll', 'touchstart'];
    events.forEach(event => window.addEventListener(event, trackActivity, { passive: true }));

    // Treat extension transcript messages as activity heartbeats.
    // The extension broadcasts EXTENSION_TRANSCRIPT every time a word is
    // transcribed, even when the user is on another page. This keeps the
    // session alive during background live transcription.
    const onExtensionMessage = (event: MessageEvent) => {
      if (event.source !== window) return;
      const msg = event.data;
      if (
        msg &&
        typeof msg === 'object' &&
        msg.source === 'soundinked-extension' &&
        msg.type === 'EXTENSION_TRANSCRIPT'
      ) {
        trackActivity();
      }
    };
    window.addEventListener('message', onExtensionMessage);

    return () => {
      events.forEach(event => window.removeEventListener(event, trackActivity));
      window.removeEventListener('message', onExtensionMessage);
    };
  }, [disabled, user]);

  // Check for idle timeouts
  useEffect(() => {
    if (disabled || !user) return;

    const checkInterval = setInterval(() => {
      if (locksRef.current.size > 0) {
        // If we have locks (like live transcription), implicitly count as active
        lastActivityRef.current = Date.now();
        return;
      }

      const now = Date.now();
      const idleTime = now - lastActivityRef.current;

      if (showWarning) {
        // Already showing warning, do nothing here (countdown effect handles logout)
        return;
      }

      if (idleTime > IDLE_WARNING_THRESHOLD) {
        setShowWarning(true);
        setCountdown(Math.max(1, Math.floor((IDLE_LOGOUT_THRESHOLD - idleTime) / 1000)));
      }
    }, 30 * 1000); // check every 30 seconds

    return () => clearInterval(checkInterval);
  }, [disabled, user, showWarning]);

  // Handle countdown when warning is shown
  useEffect(() => {
    if (!showWarning) return;

    const countdownInterval = setInterval(() => {
      setCountdown((prev) => {
        if (prev <= 1) {
          clearInterval(countdownInterval);
          logout();
          setShowWarning(false);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);

    return () => clearInterval(countdownInterval);
  }, [showWarning, logout]);

  const keepAlive = () => {
    lastActivityRef.current = Date.now();
    lastActivityUpdateRef.current = Date.now();
    setShowWarning(false);
  };

  return (
    <ActivityLockContext.Provider value={{ acquireLock, releaseLock, hasLock }}>
      {children}
      {showWarning && (
        <div className="fixed inset-0 bg-black/50 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-gray-800 rounded-2xl shadow-xl max-w-sm w-full p-6 text-center animate-in fade-in zoom-in duration-200">
            <h3 className="text-xl font-semibold mb-2 text-gray-900 dark:text-white">Still there?</h3>
            <p className="text-gray-500 dark:text-gray-400 mb-6">
              You will be logged out in <span className="font-bold text-red-500">{countdown}s</span> due to inactivity.
            </p>
            <button
              onClick={keepAlive}
              className="w-full py-3 px-4 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-medium transition-colors focus:ring-2 focus:ring-offset-2 focus:ring-indigo-500 dark:focus:ring-offset-gray-800"
            >
              Keep me logged in
            </button>
          </div>
        </div>
      )}
    </ActivityLockContext.Provider>
  );
};
