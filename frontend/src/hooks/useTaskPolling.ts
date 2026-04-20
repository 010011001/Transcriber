import { useState, useEffect, useRef } from 'react';
import { api } from '../lib/api';
import { TaskStatus } from '../types';

interface UseTaskPollingOptions {
  /** Polling interval in ms. Default 2000. Set to 0 for one-shot fetch. */
  pollInterval?: number;
}

interface UseTaskPollingResult {
  task: TaskStatus | null;
  loading: boolean;
  error: string;
}

export function useTaskPolling(
  taskId: string | undefined,
  options: UseTaskPollingOptions = {}
): UseTaskPollingResult {
  const { pollInterval = 2000 } = options;
  const [task, setTask] = useState<TaskStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const taskRef = useRef<TaskStatus | null>(null);
  const errorRef = useRef('');

  useEffect(() => {
    let isMounted = true;

    if (!taskId) {
      setLoading(false);
      return;
    }

    const fetchStatus = async () => {
      try {
        const response = await api.get<TaskStatus>(`/status/${taskId}`);
        if (!isMounted) return;

        const data = response.data;
        setTask(data);
        taskRef.current = data;
        setLoading(false);

        if (data.status === 'failed') {
          const errMsg = data.error || 'Transcription failed.';
          setError(errMsg);
          errorRef.current = errMsg;
        }
      } catch (err: unknown) {
        if (!isMounted) return;
        const axiosErr = err as { response?: { status?: number; data?: { detail?: string } } };

        // When polling (pollInterval > 0), ignore 404s — Redis may be slow.
        // When one-shot (pollInterval === 0), surface all errors immediately.
        if (pollInterval === 0 || axiosErr.response?.status !== 404) {
          const errMsg = axiosErr.response?.data?.detail || 'Failed to fetch status.';
          setError(errMsg);
          errorRef.current = errMsg;
          setLoading(false);
        }
      }
    };

    fetchStatus();

    let intervalId: ReturnType<typeof setInterval> | undefined;
    if (pollInterval > 0) {
      intervalId = setInterval(() => {
        const status = taskRef.current?.status;
        if (status !== 'completed' && status !== 'failed' && !errorRef.current) {
          fetchStatus();
        }
      }, pollInterval);
    }

    return () => {
      isMounted = false;
      if (intervalId) clearInterval(intervalId);
    };
  }, [taskId, pollInterval]);

  return { task, loading, error };
}
