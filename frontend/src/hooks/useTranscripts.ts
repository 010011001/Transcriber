import { useState, useEffect, useRef } from 'react';
import { api } from '../lib/api';
import { Task, RecentTask } from '../types';

interface UseTranscriptsOptions {
  /** Page size for paginated history. Default 25. */
  limit?: number;
  /** Polling interval in ms for active tasks refresh. Default 5000. */
  pollInterval?: number;
}

interface UseTranscriptsResult {
  activeTasks: Task[];
  recentTasks: RecentTask[];
  loadingMore: boolean;
  hasMore: boolean;
  loadMore: () => void;
  /** Pure state mutation — removes a task from recentTasks by id. */
  removeTask: (id: string) => void;
  totalTranscripts: number;
  totalMinutes: number;
}

export function useTranscripts(
  options: UseTranscriptsOptions = {}
): UseTranscriptsResult {
  const { limit = 25, pollInterval = 5000 } = options;
  const [activeTasks, setActiveTasks] = useState<Task[]>([]);
  const [recentTasks, setRecentTasks] = useState<RecentTask[]>([]);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const [totalTranscripts, setTotalTranscripts] = useState(0);
  const [totalMinutes, setTotalMinutes] = useState(0);
  const skipRef = useRef(0);

  const fetchData = async (isLoadMore: boolean, currentSkip: number) => {
    try {
      if (isLoadMore) setLoadingMore(true);

      const requests = [api.get(`/api/recent?limit=${limit}&skip=${currentSkip}`)];
      if (!isLoadMore) requests.push(api.get('/dashboard-stats'));

      const results = await Promise.all(requests);
      const recentRes = results[0];
      const statsRes = results[1];

      if (recentRes.data.tasks) {
        const tasks: RecentTask[] = recentRes.data.tasks;
        if (isLoadMore) {
          setRecentTasks(prev => [...prev, ...tasks]);
        } else {
          setRecentTasks(tasks);
        }
        setHasMore(tasks.length === limit);
      }

      if (statsRes?.data) {
        if (statsRes.data.active_tasks) {
          setActiveTasks(statsRes.data.active_tasks);
        }
        if (statsRes.data.total_transcripts !== undefined) {
          setTotalTranscripts(statsRes.data.total_transcripts);
        }
        if (statsRes.data.total_minutes_transcribed !== undefined) {
          setTotalMinutes(statsRes.data.total_minutes_transcribed);
        }
      }
    } catch (e) {
      console.error('Transcripts poll failed', e);
    } finally {
      if (isLoadMore) setLoadingMore(false);
    }
  };

  useEffect(() => {
    fetchData(false, 0);
    const interval = setInterval(() => fetchData(false, 0), pollInterval);
    return () => clearInterval(interval);
  }, [pollInterval, limit]);

  const loadMore = () => {
    const nextSkip = skipRef.current + limit;
    skipRef.current = nextSkip;
    fetchData(true, nextSkip);
  };

  const removeTask = (id: string) => {
    setRecentTasks(prev => prev.filter(t => (t.task_id || t.id) !== id));
  };

  return { activeTasks, recentTasks, loadingMore, hasMore, loadMore, removeTask, totalTranscripts, totalMinutes };
}
