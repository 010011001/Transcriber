import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { useAdmin } from '../../contexts/AdminContext';
import axios from 'axios';

interface AdminRouteProps {
  children: React.ReactNode;
}

const AdminRoute: React.FC<AdminRouteProps> = ({ children }) => {
  const navigate = useNavigate();
  const { user, loading: userLoading } = useAuth();
  const { adminLoading, isAdminAuthenticated } = useAdmin();
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [checking, setChecking] = useState(false);

  useEffect(() => {
    // Check if user is logged in
    if (!userLoading && !user) {
      // User not logged in at all - redirect to home
      navigate('/', { replace: true });
      return;
    }

    // If user is logged in, check if they're allowed admin access
    const checkAdminAccess = async () => {
      if (user && !checking) {
        setChecking(true);
        try {
          const token = localStorage.getItem('soundink_admin_token');
          if (token) {
            // Verify admin token and check if user is allowed
            const response = await axios.get('/admin/auth/verify', {
              headers: {
                'Authorization': `Bearer ${token}`
              }
            });
            setAllowed(response.data.allowed);
          } else {
            // No admin token - this is fine, we'll let them reach the login page
            // The backend will verify their email when they submit credentials
            setAllowed(null); // null means "need to login"
          }
        } catch (error) {
          setAllowed(false);
        } finally {
          setChecking(false);
        }
      }
    };

    checkAdminAccess();
  }, [user, userLoading, checking]);

  useEffect(() => {
    // Redirect logic based on access checks
    if (!userLoading && user && allowed === false) {
      // User logged in but not allowed admin access - redirect to home
      navigate('/', { replace: true });
      return;
    }

    // If user has valid admin token but not authenticated in context, redirect to login
    if (user && allowed === true && !adminLoading && !isAdminAuthenticated) {
      navigate('/admin/login', { replace: true });
      return;
    }
  }, [user, userLoading, allowed, adminLoading, isAdminAuthenticated, navigate]);

  // Show loading state while checking auth
  if (userLoading || adminLoading || checking) {
    return (
      <div className="h-screen flex items-center justify-center font-semibold text-on-surface-variant">
        Loading...
      </div>
    );
  }

  // If user is not logged in, don't render children
  if (!user) {
    return null;
  }

  // If user is logged in but not allowed, redirect to home
  if (allowed === false) {
    return null;
  }

  // If user has valid admin access but context not ready, don't render children
  if (allowed === true && !isAdminAuthenticated) {
    return null;
  }

  // Render children if all checks pass OR if we're still determining access (null case)
  // The null case allows reaching the admin login page
  return <>{children}</>;
};

export default AdminRoute;
