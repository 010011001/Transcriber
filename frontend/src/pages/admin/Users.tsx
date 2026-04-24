import React, { useState, useEffect } from 'react';
import { adminApi } from '../../lib/adminApi';
import { AdminUserRecord } from '../../types';

const Users: React.FC = () => {
  const [users, setUsers] = useState<AdminUserRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [currentPage, setCurrentPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [expandedUserId, setExpandedUserId] = useState<string | null>(null);
  const [creditsForm, setCreditsForm] = useState<{ [key: string]: { free: number; basic: number; pro: number } }>({});

  const fetchUsers = async (page: number = 1, searchTerm: string = '') => {
    try {
      setLoading(true);
      const data = await adminApi.getUsers(page, 10, searchTerm);

      setUsers(data.users);
      setTotalPages(data.pages);
      setError(null);
    } catch (err) {
      setError('Failed to load users');
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchUsers(currentPage, search);

    // Poll every 60 seconds
    const interval = setInterval(() => {
      fetchUsers(currentPage, search);
    }, 60000);

    return () => clearInterval(interval);
  }, [currentPage, search]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    setCurrentPage(1);
    fetchUsers(1, search);
  };

  const handlePageChange = (newPage: number) => {
    if (newPage >= 1 && newPage <= totalPages) {
      setCurrentPage(newPage);
    }
  };

  const toggleExpand = (userId: string) => {
    setExpandedUserId(expandedUserId === userId ? null : userId);
  };

  const handleCreditsChange = (userId: string, field: string, value: number) => {
    setCreditsForm({
      ...creditsForm,
      [userId]: {
        ...creditsForm[userId],
        [field]: value
      }
    });
  };

  const handleAdjustCredits = async (userId: string) => {
    try {
      const formData = creditsForm[userId] || { free: 0, basic: 0, pro: 0 };

      await adminApi.updateUserCredits(userId, {
        free_credits: formData.free,
        basic_credits: formData.basic,
        pro_credits: formData.pro
      });

      // Refresh users list
      fetchUsers(currentPage, search);

      // Reset form for this user
      const newForm = { ...creditsForm };
      delete newForm[userId];
      setCreditsForm(newForm);

      alert('Credits adjusted successfully');
    } catch (err) {
      alert('Failed to adjust credits');
      console.error(err);
    }
  };

  const handleSuspendUser = async (userId: string, suspend: boolean) => {
    try {
      await adminApi.suspendUser(userId, suspend);

      // Refresh users list
      fetchUsers(currentPage, search);

      alert(`User ${suspend ? 'suspended' : 'unsuspended'} successfully`);
    } catch (err) {
      alert(`Failed to ${suspend ? 'suspend' : 'unsuspend'} user`);
      console.error(err);
    }
  };

  if (loading && users.length === 0) {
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

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">User Management</h1>

      {/* Search Form */}
      <div className="bg-surface rounded-lg shadow p-4 mb-6">
        <form onSubmit={handleSearch} className="flex gap-2">
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search users by email or name..."
            className="flex-1 px-3 py-2 border border-outline rounded-md focus:outline-none focus:ring-2 focus:ring-primary"
          />
          <button
            type="submit"
            className="px-4 py-2 bg-primary text-on-primary rounded-md hover:bg-primary-hover"
          >
            Search
          </button>
        </form>
      </div>

      {/* Users Table */}
      <div className="bg-surface rounded-lg shadow overflow-hidden transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 border border-transparent">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-outline">
            <thead className="bg-surface-variant">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">User</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Tier</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Credits</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Activity</th>
                <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wider">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-outline">
              {users.map((user) => (
                <React.Fragment key={user.id}>
                  <tr className="hover:bg-surface-variant">
                    <td className="px-6 py-4 whitespace-nowrap">
                      <div className="text-sm font-medium">{user.full_name || 'N/A'}</div>
                      <div className="text-sm text-on-surface-variant">{user.email}</div>
                    </td>
                    <td className="px-6 py-4 whitespace-nowrap">
                      <span className="px-2 py-1 text-xs rounded-full bg-primary-container text-on-primary-container">
                        {user.subscription_tier}
                      </span>
                    </td>
                    <td className="px-6 py-4 whitespace-nowrap">
                      <div className="text-sm">
                        <div>Total: {user.total_credits.toFixed(2)}</div>
                        <div className="text-xs text-on-surface-variant">
                          Free: {user.free_credits.toFixed(2)}, Basic: {user.basic_credits.toFixed(2)}, Pro: {user.pro_credits.toFixed(2)}
                        </div>
                      </div>
                    </td>
                    <td className="px-6 py-4 whitespace-nowrap">
                      <div className="text-sm">
                        <div>Transcriptions: {user.total_transcriptions}</div>
                        <div className="text-xs text-on-surface-variant">
                          Credits used: {user.total_credits_consumed.toFixed(2)}
                        </div>
                      </div>
                    </td>
                    <td className="px-6 py-4 whitespace-nowrap text-sm">
                      <button
                        onClick={() => toggleExpand(user.id)}
                        className="text-primary hover:text-primary-hover mr-3"
                      >
                        {expandedUserId === user.id ? 'Hide' : 'Details'}
                      </button>
                      <button
                        onClick={() => handleSuspendUser(user.id, true)}
                        className="text-error hover:text-error-hover"
                      >
                        Suspend
                      </button>
                    </td>
                  </tr>

                  {expandedUserId === user.id && (
                    <tr>
                      <td colSpan={5} className="px-6 py-4 bg-surface-variant">
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                          <div>
                            <h3 className="font-medium mb-2">Adjust Credits</h3>
                            <div className="space-y-2">
                              <div>
                                <label className="block text-xs text-on-surface-variant">Free Credits</label>
                                <input
                                  type="number"
                                  step="0.01"
                                  value={creditsForm[user.id]?.free ?? user.free_credits}
                                  onChange={(e) => handleCreditsChange(user.id, 'free', parseFloat(e.target.value) || 0)}
                                  className="w-full px-2 py-1 border border-outline rounded text-sm"
                                />
                              </div>
                              <div>
                                <label className="block text-xs text-on-surface-variant">Basic Credits</label>
                                <input
                                  type="number"
                                  step="0.01"
                                  value={creditsForm[user.id]?.basic ?? user.basic_credits}
                                  onChange={(e) => handleCreditsChange(user.id, 'basic', parseFloat(e.target.value) || 0)}
                                  className="w-full px-2 py-1 border border-outline rounded text-sm"
                                />
                              </div>
                              <div>
                                <label className="block text-xs text-on-surface-variant">Pro Credits</label>
                                <input
                                  type="number"
                                  step="0.01"
                                  value={creditsForm[user.id]?.pro ?? user.pro_credits}
                                  onChange={(e) => handleCreditsChange(user.id, 'pro', parseFloat(e.target.value) || 0)}
                                  className="w-full px-2 py-1 border border-outline rounded text-sm"
                                />
                              </div>
                              <button
                                onClick={() => handleAdjustCredits(user.id)}
                                className="mt-2 px-3 py-1 bg-primary text-on-primary text-sm rounded hover:bg-primary-hover"
                              >
                                Update Credits
                              </button>
                            </div>
                          </div>

                          <div>
                            <h3 className="font-medium mb-2">User Details</h3>
                            <div className="text-sm space-y-1">
                              <div>ID: {user.id}</div>
                              <div>Created: {new Date(user.created_at).toLocaleDateString()}</div>
                              <div>Last Login: {user.last_login_at ? new Date(user.last_login_at).toLocaleString() : 'Never'}</div>
                            </div>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              ))}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="px-6 py-4 flex items-center justify-between border-t border-outline">
            <div className="text-sm text-on-surface-variant">
              Page {currentPage} of {totalPages}
            </div>
            <div className="flex space-x-2">
              <button
                onClick={() => handlePageChange(currentPage - 1)}
                disabled={currentPage === 1}
                className="px-3 py-1 rounded border border-outline disabled:opacity-50"
              >
                Previous
              </button>
              <button
                onClick={() => handlePageChange(currentPage + 1)}
                disabled={currentPage === totalPages}
                className="px-3 py-1 rounded border border-outline disabled:opacity-50"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default Users;