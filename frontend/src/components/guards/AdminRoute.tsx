import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { useAdmin } from '../../contexts/AdminContext';

interface AdminRouteProps {
  children: React.ReactNode;
}

const AdminRoute: React.FC<AdminRouteProps> = ({ children }) => {
  const navigate = useNavigate();
  const { user, loading: userLoading } = useAuth();
  const { adminLoading, isAdminAuthenticated, isAdminEligible } = useAdmin();
  const [checked, setChecked] = useState(false);

  useEffect(() => {
    // Wait for auth to finish loading
    if (userLoading || adminLoading) return;

    // Rule 1: Not logged in → go home silently
    if (!user) {
      navigate('/', { replace: true });
      return;
    }

    // Rule 2: Account is not eligible → go home silently
    if (!isAdminEligible) {
      navigate('/', { replace: true });
      return;
    }

    // Rule 3: Eligible account but no admin session → admin login page
    if (!isAdminAuthenticated) {
      navigate('/admin/login', { replace: true });
      return;
    }

    // Rule 4: All checks pass
    setChecked(true);
  }, [user, userLoading, adminLoading, isAdminAuthenticated, isAdminEligible, navigate]);

  // Show nothing while checking (prevents flash of content)
  if (userLoading || adminLoading || !checked) {
    return (
      <div className="h-screen flex items-center justify-center font-semibold text-on-surface-variant">
        Loading...
      </div>
    );
  }

  return <>{children}</>;
};

export default AdminRoute;
