import React, { useState, useEffect, useCallback } from 'react';
import { adminApi } from '../../lib/adminApi';
import { AdminUserRecord } from '../../types';
import UserDetailPanel from './UserDetailPanel';

const Users: React.FC = () => {
  const [users, setUsers] = useState<AdminUserRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [selected, setSelected] = useState<AdminUserRecord | null>(null);

  const fetchUsers = useCallback(async (p: number, term: string) => {
    try {
      setLoading(true);
      const data = await adminApi.getUsers(p, 10, term);
      setUsers(data.users);
      setTotalPages(data.pages);
      setError(null);
    } catch (err) {
      setError('Failed to load users');
      console.error(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchUsers(page, search);
    const t = setInterval(() => fetchUsers(page, search), 60000);
    return () => clearInterval(t);
  }, [page, search, fetchUsers]);

  if (loading && users.length === 0) {
    return (
      <div className="h-64 flex items-center justify-center">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary"></div>
      </div>
    );
  }
  if (error) return <div className="bg-error-container text-on-error-container p-4 rounded-lg">{error}</div>;

  return (
    <div>
      <h1 className="text-2xl font-bold mb-6">Users</h1>

      <div className="bg-surface rounded-lg shadow p-4 mb-6">
        <form onSubmit={(e) => { e.preventDefault(); setPage(1); fetchUsers(1, search); }} className="flex gap-2">
          <input
            type="text" value={search} onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by email or name…"
            className="flex-1 px-3 py-2 border border-outline rounded-md bg-surface-variant"
          />
          <button type="submit" className="px-4 py-2 bg-primary text-on-primary rounded-md">Search</button>
        </form>
      </div>

      <div className="bg-surface rounded-lg shadow overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-outline">
            <thead className="bg-surface-variant">
              <tr>
                {['Email', 'Tier', 'Credits', 'Status', 'Last login', 'Joined', ''].map((h) => (
                  <th key={h} className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-outline">
              {users.map((u) => (
                <tr key={u.id} className="hover:bg-surface-variant cursor-pointer" onClick={() => setSelected(u)}>
                  <td className="px-4 py-3">
                    <span className={u.online ? 'text-success' : 'text-on-surface-variant'}>{u.online ? '●' : '○'}</span>{' '}
                    {u.email}
                  </td>
                  <td className="px-4 py-3"><span className="px-2 py-0.5 text-xs rounded-full bg-primary-container text-on-primary-container">{u.subscription_tier}</span></td>
                  <td className="px-4 py-3">{u.total_credits.toFixed(0)}</td>
                  <td className="px-4 py-3">{u.suspended ? <span className="text-error">⊘ suspended</span> : <span className="text-success">active</span>}</td>
                  <td className="px-4 py-3 text-sm">{u.last_login_at ? u.last_login_at.slice(0, 10) : '—'}</td>
                  <td className="px-4 py-3 text-sm">{u.created_at ? u.created_at.slice(0, 10) : '—'}</td>
                  <td className="px-4 py-3 text-sm text-primary">Manage →</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {totalPages > 1 && (
          <div className="px-6 py-4 flex items-center justify-between border-t border-outline">
            <span className="text-sm text-on-surface-variant">Page {page} of {totalPages}</span>
            <div className="flex space-x-2">
              <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page === 1}
                className="px-3 py-1 rounded border border-outline disabled:opacity-50">Previous</button>
              <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page === totalPages}
                className="px-3 py-1 rounded border border-outline disabled:opacity-50">Next</button>
            </div>
          </div>
        )}
      </div>

      {selected && (
        <UserDetailPanel
          user={selected}
          onClose={() => setSelected(null)}
          onChanged={() => fetchUsers(page, search)}
        />
      )}
    </div>
  );
};

export default Users;
