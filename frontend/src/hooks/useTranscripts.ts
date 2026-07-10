import { useState, useEffect, useRef, useCallback } from 'react';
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
  /** Optimistically rename a task in recentTasks. */
  renameTask: (id: string, newName: string) => void;
  /** Force a data refresh from the server. */
  refreshNow: () => void;
  totalTranscripts: number;
  totalMinutes: number;
  /** True once the first page + stats fetch has completed (success or not). */
  initialLoaded: boolean;
}

export function useTranscripts(
  options: UseTranscriptsOptions = {}
): UseTranscriptsResult {
  const { limit = 25, pollInterval = 5000 } = options;
  const [activeTasks, setActiveTasks] = useState<Task[]>([]);
  const [recentTasks, setRecentTasks] = useState<RecentTask[]>([]);
  const [loadingMore, setLoadingMore] = useState(false);
  const [initialLoaded, setInitialLoaded] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const [totalTranscripts, setTotalTranscripts] = useState(0);
  const [totalMinutes, setTotalMinutes] = useState(0);
  // Tracks how many items have been loaded so far (page 1 + any "load more" pages)
  const loadedCountRef = useRef(0);

  const fetchData = useCallback(async (isLoadMore: boolean, currentSkip: number) => {
    try {
      if (isLoadMore) setLoadingMore(true);

      // For polling refreshes (isLoadMore=false), fetch ALL currently loaded items
      // so we don't wipe out paginated results the user already loaded.
      const fetchLimit = isLoadMore ? limit : Math.max(limit, loadedCountRef.current);
      const fetchSkip = isLoadMore ? currentSkip : 0;

      const requests: Promise<any>[] = [api.get(`/api/recent?limit=${fetchLimit}&skip=${fetchSkip}`)];
      if (!isLoadMore) requests.push(api.get('/dashboard-stats'));

      const results = await Promise.all(requests);
      const recentRes = results[0];
      const statsRes = results[1];

      if (recentRes.data.tasks) {
        const tasks: RecentTask[] = recentRes.data.tasks;
        if (isLoadMore) {
          setRecentTasks(prev => [...prev, ...tasks]);
          loadedCountRef.current += tasks.length;
        } else {
          setRecentTasks(tasks);
          // On initial load or refresh, sync the loaded count
          if (loadedCountRef.current === 0) {
            loadedCountRef.current = tasks.length;
          }
        }
        // hasMore is based on whether the page-sized fetch returned a full page
        if (isLoadMore) {
          setHasMore(tasks.length === limit);
        }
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
      else setInitialLoaded(true);
    }
  }, [limit]);

  useEffect(() => {
    fetchData(false, 0);
    const interval = setInterval(() => fetchData(false, 0), pollInterval);
    return () => clearInterval(interval);
  }, [pollInterval, fetchData]);

  const loadMore = () => {
    const nextSkip = loadedCountRef.current;
    fetchData(true, nextSkip);
  };

  const removeTask = (id: string) => {
    setRecentTasks(prev => prev.filter(t => (t.task_id || t.id) !== id));
    loadedCountRef.current = Math.max(0, loadedCountRef.current - 1);
  };

  const renameTask = (id: string, newName: string) => {
    setRecentTasks(prev =>
      prev.map(t =>
        (t.task_id || t.id) === id
          ? { ...t, source_name: newName, title: newName }
          : t
      )
    );
  };

  const refreshNow = useCallback(() => {
    fetchData(false, 0);
  }, [fetchData]);

  return { activeTasks, recentTasks, loadingMore, hasMore, loadMore, removeTask, renameTask, refreshNow, totalTranscripts, totalMinutes, initialLoaded };
}
