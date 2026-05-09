import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { useAdmin } from '../../contexts/AdminContext';

// Only this email can access admin routes
const ADMIN_EMAIL = 'REDACTED_PRIVATE_CREDENTIAL';

const AdminLogin: React.FC = () => {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [allowed, setAllowed] = useState(false);
  const navigate = useNavigate();
  const { user, loading: userLoading } = useAuth();
  const { adminLogin, isAdminAuthenticated } = useAdmin();

  useEffect(() => {
    if (userLoading) return;

    // Not logged in or wrong email → go home silently
    if (!user || user.email !== ADMIN_EMAIL) {
      navigate('/', { replace: true });
      return;
    }

    // Already authenticated as admin → go to dashboard
    if (isAdminAuthenticated) {
      navigate('/admin/overview', { replace: true });
      return;
    }

    // Correct email, show the login form
    setAllowed(true);
  }, [user, userLoading, isAdminAuthenticated, navigate]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);
    setError('');

    try {
      const result = await adminLogin(username, password);

      if (result.success) {
        navigate('/admin/overview');
      } else {
        setError(result.error);
      }
    } catch (err) {
      setError('An unexpected error occurred. Please try again.');
    } finally {
      setIsLoading(false);
    }
  };

  // Don't render anything while checking or if not allowed
  if (userLoading || !allowed) {
    return (
      <div className="h-screen flex items-center justify-center font-semibold text-on-surface-variant">
        Loading...
      </div>
    );
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-background px-4">
      <div className="w-full max-w-md">
        <div className="bg-surface rounded-lg shadow-lg p-8">
          <div className="text-center mb-6">
            <h1 className="text-2xl font-bold text-on-surface">Admin Login</h1>
            <p className="text-on-surface-variant mt-2">
              Enter your administrator credentials
            </p>
          </div>

          {error && (
            <div className="mb-4 p-3 bg-error-container text-on-error-container rounded-lg text-sm">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="username" className="block text-sm font-medium text-on-surface mb-1">
                Username
              </label>
              <input
                id="username"
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                className="w-full px-3 py-2 border border-outline rounded-md focus:outline-none focus:ring-2 focus:ring-primary"
                placeholder="Enter username"
                required
              />
            </div>

            <div>
              <label htmlFor="password" className="block text-sm font-medium text-on-surface mb-1">
                Password
              </label>
              <input
                id="password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                className="w-full px-3 py-2 border border-outline rounded-md focus:outline-none focus:ring-2 focus:ring-primary"
                placeholder="Enter password"
                required
              />
            </div>

            <button
              type="submit"
              disabled={isLoading}
              className={`w-full py-2 px-4 rounded-md text-on-primary bg-primary hover:bg-primary-hover focus:outline-none focus:ring-2 focus:ring-primary-focus ${
                isLoading ? 'opacity-75 cursor-not-allowed' : ''
              }`}
            >
              {isLoading ? 'Signing in...' : 'Sign In'}
            </button>
          </form>

          <div className="mt-6 text-center text-sm text-on-surface-variant">
            <p>This is a restricted area. Unauthorized access is prohibited.</p>
          </div>
        </div>
      </div>
    </div>
  );
};

export default AdminLogin;