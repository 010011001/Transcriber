import React, { useState, useEffect } from 'react';
import { adminApi } from '../../lib/adminApi';
import { GroqKeyStatus, GroqPoolResponse } from '../../types';

const GroqPool: React.FC = () => {
  const [poolStatus, setPoolStatus] = useState<GroqPoolResponse['groq_pool'] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchPoolStatus = async () => {
    try {
      setLoading(true);
      const data = await adminApi.getGroqPoolStatus();
      setPoolStatus(data.groq_pool);
      setError(null);
    } catch (err) {
      setError('Failed to load Groq pool status');
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchPoolStatus();

    // Poll every 10 seconds
    const interval = setInterval(fetchPoolStatus, 10000);
    return () => clearInterval(interval);
  }, []);

  const formatCooldownTime = (cooldownUntil: number) => {
    if (!cooldownUntil) return '';
    const now = Date.now();
    const secondsLeft = Math.max(0, Math.floor((cooldownUntil * 1000 - now) / 1000));
    const minutes = Math.floor(secondsLeft / 60);
    const seconds = secondsLeft % 60;
    return `${minutes}:${seconds.toString().padStart(2, '0')}`;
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

  if (!poolStatus) {
    return (
      <div className="bg-warning-container text-on-warning-container p-4 rounded-lg">
        No Groq pool status available
      </div>
    );
  }

  // Create key status objects for display
  const keyStatuses: GroqKeyStatus[] = Object.keys(poolStatus.requests_this_minute).map(label => ({
    label,
    requests_this_minute: poolStatus.requests_this_minute[label],
    requests_today: poolStatus.requests_today[label],
    is_cooling: false, // This would need to come from the backend
    cooldown_until: 0 // This would need to come from the backend
  }));

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Groq API Key Pool</h1>

      {/* Pool Summary */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
        <div className="bg-surface rounded-lg shadow p-6">
          <h3 className="text-lg font-medium mb-2">Total Keys</h3>
          <p className="text-3xl font-bold text-primary">{poolStatus.total_keys}</p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6">
          <h3 className="text-lg font-medium mb-2">Available Keys</h3>
          <p className="text-3xl font-bold text-success">{poolStatus.available_keys}</p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6">
          <h3 className="text-lg font-medium mb-2">Cooling Keys</h3>
          <p className="text-3xl font-bold text-warning">{poolStatus.cooling_keys}</p>
        </div>
      </div>

      {/* Key Status Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {keyStatuses.map((keyStatus) => {
          const rpmPercentage = (keyStatus.requests_this_minute / 18) * 100; // 18 RPM limit
          const rpdPercentage = (keyStatus.requests_today / 1900) * 100; // 1900 RPD limit

          let rpmColor = 'bg-success';
          if (rpmPercentage > 80) rpmColor = 'bg-error';
          else if (rpmPercentage > 60) rpmColor = 'bg-warning';

          let rpdColor = 'bg-success';
          if (rpdPercentage > 80) rpdColor = 'bg-error';
          else if (rpdPercentage > 60) rpdColor = 'bg-warning';

          return (
            <div key={keyStatus.label} className="bg-surface rounded-lg shadow p-6">
              <div className="flex justify-between items-start mb-4">
                <h3 className="text-lg font-medium">{keyStatus.label}</h3>
                {keyStatus.is_cooling ? (
                  <span className="px-2 py-1 text-xs rounded-full bg-warning-container text-on-warning-container">
                    Cooling
                  </span>
                ) : (
                  <span className="px-2 py-1 text-xs rounded-full bg-success-container text-on-success-container">
                    Active
                  </span>
                )}
              </div>

              {/* RPM Progress */}
              <div className="mb-4">
                <div className="flex justify-between text-sm mb-1">
                  <span>RPM: {keyStatus.requests_this_minute}/18</span>
                  <span>{rpmPercentage.toFixed(1)}%</span>
                </div>
                <div className="w-full bg-surface-variant rounded-full h-2">
                  <div
                    className={`h-2 rounded-full ${rpmColor}`}
                    style={{ width: `${Math.min(rpmPercentage, 100)}%` }}
                  ></div>
                </div>
              </div>

              {/* RPD Progress */}
              <div className="mb-4">
                <div className="flex justify-between text-sm mb-1">
                  <span>RPD: {keyStatus.requests_today}/1900</span>
                  <span>{rpdPercentage.toFixed(1)}%</span>
                </div>
                <div className="w-full bg-surface-variant rounded-full h-2">
                  <div
                    className={`h-2 rounded-full ${rpdColor}`}
                    style={{ width: `${Math.min(rpdPercentage, 100)}%` }}
                  ></div>
                </div>
              </div>

              {/* Cooldown Timer */}
              {keyStatus.is_cooling && keyStatus.cooldown_until > 0 && (
                <div className="mt-4 pt-4 border-t border-outline">
                  <div className="text-sm text-on-surface-variant">
                    Cooldown time remaining: {formatCooldownTime(keyStatus.cooldown_until)}
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Legend */}
      <div className="mt-8 bg-surface rounded-lg shadow p-6">
        <h3 className="text-lg font-medium mb-4">Usage Legend</h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="flex items-center">
            <div className="w-4 h-4 bg-success rounded-full mr-2"></div>
            <span className="text-sm">Normal usage (&lt;60%)</span>
          </div>
          <div className="flex items-center">
            <div className="w-4 h-4 bg-warning rounded-full mr-2"></div>
            <span className="text-sm">High usage (60-80%)</span>
          </div>
          <div className="flex items-center">
            <div className="w-4 h-4 bg-error rounded-full mr-2"></div>
            <span className="text-sm">Critical usage (&gt;80%)</span>
          </div>
        </div>
      </div>
    </div>
  );
};

export default GroqPool;