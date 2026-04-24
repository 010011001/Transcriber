import React, { useState, useEffect } from 'react';
import { adminApi } from '../../lib/adminApi';
import { RevenueStats } from '../../types';

const Revenue: React.FC = () => {
  const [revenueStats, setRevenueStats] = useState<RevenueStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchRevenueStats = async () => {
    try {
      setLoading(true);
      const data = await adminApi.getRevenueStats();
      setRevenueStats(data);
      setError(null);
    } catch (err) {
      setError('Failed to load revenue statistics');
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchRevenueStats();

    // Poll every 60 seconds
    const interval = setInterval(fetchRevenueStats, 60000);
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

  if (!revenueStats) {
    return (
      <div className="bg-warning-container text-on-warning-container p-4 rounded-lg">
        No revenue statistics available
      </div>
    );
  }

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Revenue Dashboard</h1>

      {/* Revenue Summary Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6 mb-8">
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Revenue Today</h3>
          <p className="text-3xl font-bold text-success">${revenueStats.revenue_today.toFixed(2)}</p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Revenue This Month</h3>
          <p className="text-3xl font-bold text-primary">${revenueStats.revenue_this_month.toFixed(2)}</p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Pack Sales Today</h3>
          <p className="text-3xl font-bold text-info">
            {revenueStats.basic_pack_sales_today + revenueStats.pro_pack_sales_today}
          </p>
          <p className="text-sm text-on-surface-variant mt-1">
            Basic: {revenueStats.basic_pack_sales_today}, Pro: {revenueStats.pro_pack_sales_today}
          </p>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Credits Consumed Today</h3>
          <p className="text-3xl font-bold text-warning">{revenueStats.credits_consumed_today.toFixed(2)}</p>
        </div>
      </div>

      {/* Credits Breakdown */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Credits Issued (Free)</h3>
          <p className="text-2xl font-bold">{revenueStats.credits_issued_free_today.toFixed(2)}</p>
          <div className="mt-2 h-2 bg-surface-variant rounded-full">
            <div
              className="h-2 bg-success rounded-full"
              style={{
                width: `${Math.min((revenueStats.credits_issued_free_today / 1000) * 100, 100)}%`
              }}
            ></div>
          </div>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Credits Purchased Today</h3>
          <p className="text-2xl font-bold">{revenueStats.credits_purchased_today.toFixed(2)}</p>
          <div className="mt-2 h-2 bg-surface-variant rounded-full">
            <div
              className="h-2 bg-primary rounded-full"
              style={{
                width: `${Math.min((revenueStats.credits_purchased_today / 1000) * 100, 100)}%`
              }}
            ></div>
          </div>
        </div>
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-2">Credits Consumed Today</h3>
          <p className="text-2xl font-bold">{revenueStats.credits_consumed_today.toFixed(2)}</p>
          <div className="mt-2 h-2 bg-surface-variant rounded-full">
            <div
              className="h-2 bg-warning rounded-full"
              style={{
                width: `${Math.min((revenueStats.credits_consumed_today / 1000) * 100, 100)}%`
              }}
            ></div>
          </div>
        </div>
      </div>

      {/* Revenue Charts Section */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-8">
        {/* Daily Revenue Chart */}
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-4">Daily Revenue Breakdown</h3>
          <div className="space-y-4">
            <div>
              <div className="flex justify-between mb-1">
                <span className="text-sm">Today's Revenue</span>
                <span className="text-sm font-medium">${revenueStats.revenue_today.toFixed(2)}</span>
              </div>
              <div className="w-full bg-surface-variant rounded-full h-2">
                <div
                  className="h-2 rounded-full bg-success"
                  style={{ width: `${Math.min((revenueStats.revenue_today / 50) * 100, 100)}%` }}
                ></div>
              </div>
            </div>
            <div>
              <div className="flex justify-between mb-1">
                <span className="text-sm">Monthly Revenue</span>
                <span className="text-sm font-medium">${revenueStats.revenue_this_month.toFixed(2)}</span>
              </div>
              <div className="w-full bg-surface-variant rounded-full h-2">
                <div
                  className="h-2 rounded-full bg-primary"
                  style={{ width: `${Math.min((revenueStats.revenue_this_month / 1000) * 100, 100)}%` }}
                ></div>
              </div>
            </div>
          </div>
        </div>

        {/* Pack Sales Chart */}
        <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
          <h3 className="text-lg font-medium mb-4">Pack Sales Today</h3>
          <div className="space-y-4">
            <div>
              <div className="flex justify-between mb-1">
                <span className="text-sm">Basic Packs</span>
                <span className="text-sm font-medium">{revenueStats.basic_pack_sales_today}</span>
              </div>
              <div className="w-full bg-surface-variant rounded-full h-2">
                <div
                  className="h-2 rounded-full bg-info"
                  style={{ width: `${Math.min((revenueStats.basic_pack_sales_today / 20) * 100, 100)}%` }}
                ></div>
              </div>
            </div>
            <div>
              <div className="flex justify-between mb-1">
                <span className="text-sm">Pro Packs</span>
                <span className="text-sm font-medium">{revenueStats.pro_pack_sales_today}</span>
              </div>
              <div className="w-full bg-surface-variant rounded-full h-2">
                <div
                  className="h-2 rounded-full bg-primary"
                  style={{ width: `${Math.min((revenueStats.pro_pack_sales_today / 10) * 100, 100)}%` }}
                ></div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Financial Summary */}
      <div className="bg-surface rounded-lg shadow p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
        <h2 className="text-xl font-semibold mb-4">Financial Summary</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="p-4 bg-surface-variant rounded">
            <h3 className="font-medium text-on-surface">Conversion Rate</h3>
            <p className="text-2xl font-bold mt-1">
              {revenueStats.credits_purchased_today > 0
                ? ((revenueStats.credits_purchased_today / (revenueStats.credits_issued_free_today + revenueStats.credits_purchased_today)) * 100).toFixed(1)
                : '0.0'}%
            </p>
            <p className="text-sm text-on-surface-variant">Paid credits / Total credits</p>
          </div>
          <div className="p-4 bg-surface-variant rounded">
            <h3 className="font-medium text-on-surface">Avg Revenue Per User</h3>
            <p className="text-2xl font-bold mt-1">
              ${(revenueStats.revenue_today > 0 ? revenueStats.revenue_today / 10 : 0).toFixed(2)}
            </p>
            <p className="text-sm text-on-surface-variant">Est. based on 10 active users</p>
          </div>
          <div className="p-4 bg-surface-variant rounded">
            <h3 className="font-medium text-on-surface">Cost Per Credit</h3>
            <p className="text-2xl font-bold mt-1">
              ${(revenueStats.credits_consumed_today > 0 ? revenueStats.revenue_today / revenueStats.credits_consumed_today : 0).toFixed(4)}
            </p>
            <p className="text-sm text-on-surface-variant">Revenue / Credits consumed</p>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Revenue;