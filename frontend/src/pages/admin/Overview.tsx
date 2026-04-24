import React, { useState, useEffect } from 'react';
import { adminApi } from '../../lib/adminApi';
import { OverviewStats } from '../../types';

const Overview: React.FC = () => {
  const [stats, setStats] = useState<OverviewStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | object | null>(null);

  const fetchStats = async () => {
    try {
      const data = await adminApi.getOverviewStats();
      setStats(data);
      setError(null);
    } catch (err: unknown) {
      console.error('Overview fetch error:', err);
      const axiosErr = err as { response?: { status?: number; data?: unknown }; request?: unknown; message?: string };
      if (axiosErr.response) {
        setError({
          message: 'Failed to load overview statistics',
          status: axiosErr.response.status,
          data: axiosErr.response.data
        });
      } else if (axiosErr.request) {
        setError({
          message: 'Network error - no response received',
          request: axiosErr.request
        });
      } else {
        setError({
          message: 'Error setting up request',
          error: axiosErr.message
        });
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchStats();

    // Poll every 30 seconds
    const interval = setInterval(fetchStats, 30000);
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
      <div style={{padding: '20px', color: 'red'}}>
        <h2>Error Loading Overview</h2>
        <pre>{JSON.stringify(error, null, 2)}</pre>
      </div>
    );
  }

  if (!stats) {
    return (
      <div className="bg-warning-container text-on-warning-container p-4 rounded-lg">
        No statistics available
      </div>
    );
  }

  const statCards = [
    { title: 'Total Users', value: stats.total_users, icon: '👥' },
    { title: 'Active Users Today', value: stats.active_users_today, icon: '🟢' },
    { title: 'Transcriptions Today', value: stats.total_transcriptions_today, icon: '📝' },
    { title: 'Cache Hit Rate', value: `${stats.cache_hit_rate_today}%`, icon: '⚡' },
    { title: 'Groq Requests Today', value: stats.total_groq_requests_today, icon: '⚙️' },
    { title: 'Credits Consumed Today', value: stats.total_credits_consumed_today.toFixed(2), icon: '💳' },
    { title: 'Revenue Today', value: `$${stats.revenue_today.toFixed(2)}`, icon: '💰' },
    { title: 'Revenue This Month', value: `$${stats.revenue_this_month.toFixed(2)}`, icon: '📅' },
  ];

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Dashboard Overview</h1>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6 mb-8">
        {statCards.map((card, index) => (
          <div key={index} className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-medium text-on-surface-variant">{card.title}</p>
                <p className="text-2xl font-bold mt-2">{card.value}</p>
              </div>
              <div className="text-3xl">{card.icon}</div>
            </div>
          </div>
        ))}
      </div>

      <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
        <h2 className="text-xl font-semibold mb-4">System Information</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="p-4 bg-surface-variant rounded">
            <h3 className="font-medium text-on-surface">Total Transcriptions</h3>
            <p className="text-2xl font-bold mt-1">{stats.total_transcriptions_all_time}</p>
          </div>
          <div className="p-4 bg-surface-variant rounded">
            <h3 className="font-medium text-on-surface">Active Users Today</h3>
            <p className="text-2xl font-bold mt-1">{stats.active_users_today}</p>
          </div>
          <div className="p-4 bg-surface-variant rounded">
            <h3 className="font-medium text-on-surface">Cache Efficiency</h3>
            <p className="text-2xl font-bold mt-1">{stats.cache_hit_rate_today}%</p>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Overview;