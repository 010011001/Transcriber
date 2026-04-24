import React, { useState, useEffect } from 'react';
import { adminApi } from '../../lib/adminApi';
import { SystemStats } from '../../types';

const SystemHealth: React.FC = () => {
  const [systemStats, setSystemStats] = useState<SystemStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchSystemStats = async () => {
    try {
      setLoading(true);
      const data = await adminApi.getSystemHealth();
      setSystemStats(data);
      setError(null);
    } catch (err) {
      setError('Failed to load system statistics');
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchSystemStats();

    // Poll every 15 seconds
    const interval = setInterval(fetchSystemStats, 15000);
    return () => clearInterval(interval);
  }, []);

  const getStatusColor = (status: string) => {
    switch (status.toLowerCase()) {
      case 'healthy':
      case 'connected':
        return 'bg-success-container text-on-success-container';
      case 'degraded':
      case 'warning':
        return 'bg-warning-container text-on-warning-container';
      case 'error':
      case 'disconnected':
        return 'bg-error-container text-on-error-container';
      default:
        return 'bg-surface-variant text-on-surface-variant';
    }
  };

  const getDiskUsageColor = (percent: number) => {
    if (percent > 80) return 'bg-error';
    if (percent > 60) return 'bg-warning';
    return 'bg-success';
  };

  if (loading) {
    return (
      <div className="h-64 flex items-center justify-center">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary"></div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="bg-error-container text-on-error-container p-4 rounded-lg">
        {error}
      </div>
    );
  }

  if (!systemStats) {
    return (
      <div className="bg-warning-container text-on-warning-container p-4 rounded-lg">
        No system statistics available
      </div>
    );
  }

  // Calculate queue health
  const maxQueueSize = 16; // From system configuration
  const queuePercentage = (systemStats.redis_queue_size / maxQueueSize) * 100;
  const queueHealthColor = queuePercentage > 80 ? 'text-error' : queuePercentage > 50 ? 'text-warning' : 'text-success';

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">System Health</h1>

      {/* System Status Overview */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6 mb-8">
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">API Status</h3>
          <p className="text-2xl font-bold">
            <span className={`px-3 py-1 rounded-full text-sm ${getStatusColor(systemStats.api_status)}`}>
              {systemStats.api_status}
            </span>
          </p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Supabase Status</h3>
          <p className="text-2xl font-bold">
            <span className={`px-3 py-1 rounded-full text-sm ${getStatusColor(systemStats.supabase_status)}`}>
              {systemStats.supabase_status}
            </span>
          </p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Active Workers</h3>
          <p className="text-3xl font-bold text-primary">{systemStats.worker_count}</p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Active Tasks</h3>
          <p className="text-3xl font-bold text-info">{systemStats.active_tasks}</p>
        </div>
      </div>

      {/* Queue and Disk Status */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-8">
        {/* Redis Queue */}
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-4">Redis Queue</h3>
          <div className="space-y-4">
            <div>
              <div className="flex justify-between mb-1">
                <span className="text-sm">Queue Size</span>
                <span className={`text-sm font-medium ${queueHealthColor}`}>
                  {systemStats.redis_queue_size} / {maxQueueSize}
                </span>
              </div>
              <div className="w-full bg-surface-variant rounded-full h-2">
                <div
                  className={`h-2 rounded-full ${queueHealthColor.replace('text-', 'bg-')}`}
                  style={{ width: `${Math.min(queuePercentage, 100)}%` }}
                ></div>
              </div>
            </div>
            <div className="text-sm text-on-surface-variant">
              <p>Current tasks in queue: {systemStats.redis_queue_size}</p>
              <p className="mt-1">
                {systemStats.redis_queue_size >= maxQueueSize
                  ? '⚠️ Queue is at maximum capacity!'
                  : systemStats.redis_queue_size > maxQueueSize * 0.75
                  ? '⚠️ Queue is getting full'
                  : '✅ Queue has sufficient capacity'}
              </p>
            </div>
          </div>
        </div>

        {/* Disk Usage */}
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-4">Disk Usage</h3>
          <div className="space-y-4">
            <div>
              <div className="flex justify-between mb-1">
                <span className="text-sm">Storage Used</span>
                <span className="text-sm font-medium">
                  {systemStats.disk_usage_gb.toFixed(2)} GB / {systemStats.disk_total_gb.toFixed(2)} GB
                </span>
              </div>
              <div className="w-full bg-surface-variant rounded-full h-2">
                <div
                  className={`h-2 rounded-full ${getDiskUsageColor(systemStats.disk_percent_used)}`}
                  style={{ width: `${Math.min(systemStats.disk_percent_used, 100)}%` }}
                ></div>
              </div>
            </div>
            <div className="text-sm text-on-surface-variant">
              <p>Disk usage: {systemStats.disk_percent_used.toFixed(1)}%</p>
              <p className="mt-1">
                {systemStats.disk_percent_used > 80
                  ? '⚠️ Disk space critically low!'
                  : systemStats.disk_percent_used > 60
                  ? '⚠️ Disk space running low'
                  : '✅ Sufficient disk space available'}
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Detailed System Components */}
      <div className="bg-surface rounded-lg shadow overflow-hidden mb-8">
        <div className="px-6 py-4 border-b border-outline">
          <h2 className="text-xl font-semibold">System Components Status</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-outline">
            <thead className="bg-surface-variant">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Component</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Status</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-outline">
              <tr>
                <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">API Server</td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <span className={`px-2 py-1 text-xs rounded-full ${getStatusColor(systemStats.api_status)}`}>
                    {systemStats.api_status}
                  </span>
                </td>
                <td className="px-6 py-4 text-sm text-on-surface-variant">
                  Main application server handling requests
                </td>
              </tr>
              <tr>
                <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">Database (Supabase)</td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <span className={`px-2 py-1 text-xs rounded-full ${getStatusColor(systemStats.supabase_status)}`}>
                    {systemStats.supabase_status}
                  </span>
                </td>
                <td className="px-6 py-4 text-sm text-on-surface-variant">
                  User data, transcriptions, and cache storage
                </td>
              </tr>
              <tr>
                <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">Redis Queue</td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <span className={`px-2 py-1 text-xs rounded-full ${getStatusColor(systemStats.redis_queue_size > 0 ? 'healthy' : 'healthy')}`}>
                    Healthy
                  </span>
                </td>
                <td className="px-6 py-4 text-sm text-on-surface-variant">
                  Task queue with {systemStats.redis_queue_size} items
                </td>
              </tr>
              <tr>
                <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">Workers</td>
                <td className="px-6 py-4 whitespace-nowrap">
                  <span className={`px-2 py-1 text-xs rounded-full ${getStatusColor(systemStats.worker_count > 0 ? 'healthy' : 'error')}`}>
                    {systemStats.worker_count > 0 ? 'Healthy' : 'Offline'}
                  </span>
                </td>
                <td className="px-6 py-4 text-sm text-on-surface-variant">
                  {systemStats.worker_count} active transcription workers
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      {/* System Health Recommendations */}
      <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
        <h2 className="text-xl font-semibold mb-4">System Health Recommendations</h2>
        <div className="space-y-3">
          {systemStats.disk_percent_used > 80 && (
            <div className="p-3 bg-warning-container text-on-warning-container rounded">
              ⚠️ High disk usage detected. Consider cleaning up old transcription files or expanding storage.
            </div>
          )}
          {systemStats.redis_queue_size >= maxQueueSize * 0.75 && (
            <div className="p-3 bg-warning-container text-on-warning-container rounded">
              ⚠️ Queue is approaching capacity. Consider adding more workers or optimizing processing speed.
            </div>
          )}
          {systemStats.worker_count === 0 && (
            <div className="p-3 bg-error-container text-on-error-container rounded">
              ❌ No active workers detected. Transcription processing is not functioning.
            </div>
          )}
          {systemStats.api_status === 'degraded' && (
            <div className="p-3 bg-warning-container text-on-warning-container rounded">
              ⚠️ API performance degraded. Check server logs for potential issues.
            </div>
          )}
          {(systemStats.api_status === 'healthy' &&
            systemStats.supabase_status === 'connected' &&
            systemStats.worker_count > 0 &&
            systemStats.disk_percent_used < 80) && (
            <div className="p-3 bg-success-container text-on-success-container rounded">
              ✅ All systems operational. No immediate action required.
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default SystemHealth;