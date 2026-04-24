import React, { useState, useEffect } from 'react';
import { adminApi } from '../../lib/adminApi';
import { CacheStats } from '../../types';

const Cache: React.FC = () => {
  const [cacheStats, setCacheStats] = useState<CacheStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchCacheStats = async () => {
    try {
      setLoading(true);
      const data = await adminApi.getCacheStats();
      setCacheStats(data);
      setError(null);
    } catch (err) {
      setError('Failed to load cache statistics');
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchCacheStats();

    // Poll every 60 seconds
    const interval = setInterval(fetchCacheStats, 60000);
    return () => clearInterval(interval);
  }, []);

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

  if (!cacheStats) {
    return (
      <div className="bg-warning-container text-on-warning-container p-4 rounded-lg">
        No cache statistics available
      </div>
    );
  }

  // Calculate cache hit rate
  const cacheHitRate = cacheStats.cache_hits_all_time > 0
    ? ((cacheStats.cache_hits_all_time / (cacheStats.cache_hits_all_time + cacheStats.total_cached_videos)) * 100).toFixed(1)
    : '0.0';

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Cache Statistics</h1>

      {/* Cache Summary Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6 mb-8">
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Total Cached Videos</h3>
          <p className="text-3xl font-bold text-primary">{cacheStats.total_cached_videos}</p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Cache Hits Today</h3>
          <p className="text-3xl font-bold text-success">{cacheStats.cache_hits_today}</p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Total Cache Hits</h3>
          <p className="text-3xl font-bold text-info">{cacheStats.cache_hits_all_time}</p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Cache Hit Rate</h3>
          <p className="text-3xl font-bold text-warning">{cacheHitRate}%</p>
        </div>
      </div>

      {/* Savings Metrics */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-8">
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Estimated Tokens Saved</h3>
          <p className="text-2xl font-bold">{cacheStats.estimated_tokens_saved.toLocaleString()}</p>
          <p className="text-sm text-on-surface-variant mt-1">
            Equivalent to {(cacheStats.estimated_tokens_saved / 1000).toFixed(0)}k transcriptions
          </p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Estimated Cost Saved</h3>
          <p className="text-2xl font-bold">${cacheStats.estimated_cost_saved_usd.toFixed(2)}</p>
          <p className="text-sm text-on-surface-variant mt-1">
            Based on ${(0.0001).toFixed(4)} per token
          </p>
        </div>
      </div>

      {/* Top 10 Videos Table */}
      <div className="bg-surface rounded-lg shadow overflow-hidden mb-8">
        <div className="px-6 py-4 border-b border-outline">
          <h2 className="text-xl font-semibold">Top 10 Cached Videos</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-outline">
            <thead className="bg-surface-variant">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Video</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Hits</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Cached Since</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-outline">
              {cacheStats.top_10_videos.map((video, index) => (
                <tr key={index} className="hover:bg-surface-variant">
                  <td className="px-6 py-4 whitespace-nowrap">
                    <div className="text-sm font-medium">{video.source_name}</div>
                    <div className="text-xs text-on-surface-variant truncate max-w-xs">
                      {video.source_url}
                    </div>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap">
                    <div className="text-sm font-bold text-primary">{video.hit_count}</div>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm">
                    {new Date(video.created_at).toLocaleDateString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Cache Efficiency Visualization */}
      <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
        <h2 className="text-xl font-semibold mb-4">Cache Efficiency</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div>
            <h3 className="text-lg font-medium mb-2">Hit Rate Visualization</h3>
            <div className="w-full bg-surface-variant rounded-full h-4 mb-2">
              <div
                className="h-4 rounded-full bg-primary"
                style={{ width: `${Math.min(parseFloat(cacheHitRate), 100)}%` }}
              ></div>
            </div>
            <p className="text-sm text-on-surface-variant">
              {cacheHitRate}% of requests are served from cache
            </p>
          </div>
          <div>
            <h3 className="text-lg font-medium mb-2">Cost Savings Impact</h3>
            <div className="flex items-center">
              <div className="mr-4">
                <div className="text-2xl font-bold text-success">${cacheStats.estimated_cost_saved_usd.toFixed(2)}</div>
                <div className="text-sm text-on-surface-variant">Saved</div>
              </div>
              <div className="flex-1">
                <div className="text-sm text-on-surface-variant">
                  This represents significant savings in API costs and processing time.
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Cache;