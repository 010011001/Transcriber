import React, { useState, useEffect } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useAdmin } from '../../contexts/AdminContext';
import { adminApi } from '../../lib/adminApi';

interface AdminLayoutProps {
  children: React.ReactNode;
}

const AdminLayout: React.FC<AdminLayoutProps> = ({ children }) => {
  const [currentTime, setCurrentTime] = useState(new Date());
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [openDisputes, setOpenDisputes] = useState(0);
  const { adminLogout } = useAdmin();
  const location = useLocation();

  useEffect(() => {
    const timer = setInterval(() => setCurrentTime(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);

  // Poll the open-dispute count so the sidebar badge nags until it's handled.
  useEffect(() => {
    const load = () => adminApi.getDisputesSummary()
      .then((s) => setOpenDisputes(s.disputes.open))
      .catch(() => {});
    load();
    const i = setInterval(load, 60000);
    return () => clearInterval(i);
  }, []);

  // Close the mobile drawer whenever the route changes.
  useEffect(() => {
    setSidebarOpen(false);
  }, [location.pathname]);

  const handleLogout = () => adminLogout();
  const isActive = (path: string) => location.pathname === path;

  const navItems = [
    { name: 'Overview', path: '/admin/overview' },
    { name: 'Users', path: '/admin/users' },
    { name: 'Finance', path: '/admin/finance' },
    { name: 'Disputes', path: '/admin/disputes' },
    { name: 'Transcriptions', path: '/admin/transcriptions' },
    { name: 'Infrastructure', path: '/admin/infrastructure' },
    { name: 'Settings', path: '/admin/settings' },
  ];

  return (
    <div className="min-h-screen flex bg-background text-on-surface">
      {/* Mobile backdrop */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 bg-black/40 z-30 md:hidden"
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Sidebar — fixed drawer on mobile, static column on md+ */}
      <div
        className={`fixed inset-y-0 left-0 z-40 w-64 bg-surface shadow-md flex flex-col
                    transform transition-transform duration-200
                    md:static md:translate-x-0
                    ${sidebarOpen ? 'translate-x-0' : '-translate-x-full'}`}
      >
        <div className="p-4 border-b border-outline flex items-center justify-between">
          <h1 className="text-xl font-bold text-primary">Admin Dashboard</h1>
          <button
            className="md:hidden text-2xl leading-none px-1"
            onClick={() => setSidebarOpen(false)}
            aria-label="Close menu"
          >
            ×
          </button>
        </div>

        <nav className="flex-1 p-4 overflow-y-auto">
          <ul className="space-y-2">
            {navItems.map((item) => (
              <li key={item.path}>
                <Link
                  to={item.path}
                  className={`flex items-center justify-between px-4 py-2 rounded-md transition-colors ${
                    isActive(item.path)
                      ? 'bg-primary text-on-primary'
                      : 'text-on-surface hover:bg-surface-variant'
                  }`}
                >
                  <span>{item.name}</span>
                  {item.path === '/admin/disputes' && openDisputes > 0 && (
                    <span className="ml-2 min-w-[20px] text-center text-[11px] font-bold px-1.5 py-0.5 rounded-full bg-red-500 text-white">
                      {openDisputes}
                    </span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        </nav>

        <div className="p-4 border-t border-outline">
          <button
            onClick={handleLogout}
            className="w-full px-4 py-2 text-left rounded-md text-on-surface hover:bg-surface-variant"
          >
            Logout
          </button>
        </div>
      </div>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="bg-surface shadow-sm p-4 flex justify-between items-center gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              className="md:hidden text-2xl leading-none px-1"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open menu"
            >
              ☰
            </button>
            <h2 className="text-lg font-semibold truncate">Admin Panel</h2>
          </div>
          <div className="text-sm text-on-surface-variant hidden sm:block">
            {currentTime.toLocaleString()}
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 overflow-auto">{children}</main>
      </div>
    </div>
  );
};

export default AdminLayout;
