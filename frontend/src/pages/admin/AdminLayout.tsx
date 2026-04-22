import React, { useState, useEffect } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useAdmin } from '../../contexts/AdminContext';

interface AdminLayoutProps {
  children: React.ReactNode;
}

const AdminLayout: React.FC<AdminLayoutProps> = ({ children }) => {
  const [currentTime, setCurrentTime] = useState(new Date());
  const { adminLogout } = useAdmin();
  const location = useLocation();

  // Update time every second
  useEffect(() => {
    const timer = setInterval(() => {
      setCurrentTime(new Date());
    }, 1000);

    return () => clearInterval(timer);
  }, []);

  const handleLogout = () => {
    adminLogout();
  };

  const isActive = (path: string) => {
    return location.pathname === path;
  };

  const navItems = [
    { name: 'Overview', path: '/admin/overview' },
    { name: 'Users', path: '/admin/users' },
    { name: 'Transcriptions', path: '/admin/transcriptions' },
    { name: 'API Pools', path: '/admin/api-pools' },
    { name: 'Cache', path: '/admin/cache' },
    { name: 'Revenue', path: '/admin/revenue' },
    { name: 'System Health', path: '/admin/system' },
  ];

  return (
    <div className="min-h-screen flex bg-background text-on-surface">
      {/* Sidebar */}
      <div className="w-64 bg-surface shadow-md flex flex-col">
        <div className="p-4 border-b border-outline">
          <h1 className="text-xl font-bold text-primary">Admin Dashboard</h1>
        </div>

        <nav className="flex-1 p-4">
          <ul className="space-y-2">
            {navItems.map((item) => (
              <li key={item.path}>
                <Link
                  to={item.path}
                  className={`block px-4 py-2 rounded-md transition-colors ${
                    isActive(item.path)
                      ? 'bg-primary text-on-primary'
                      : 'text-on-surface hover:bg-surface-variant'
                  }`}
                >
                  {item.name}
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
      <div className="flex-1 flex flex-col">
        {/* Header */}
        <header className="bg-surface shadow-sm p-4 flex justify-between items-center">
          <h2 className="text-lg font-semibold">Admin Panel</h2>
          <div className="text-sm text-on-surface-variant">
            {currentTime.toLocaleString()}
          </div>
        </header>

        {/* Content */}
        <main className="flex-1 p-6 overflow-auto">
          {children}
        </main>
      </div>
    </div>
  );
};

export default AdminLayout;