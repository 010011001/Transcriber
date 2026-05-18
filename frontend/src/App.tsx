import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import { ToastProvider } from './contexts/ToastContext';
import { NotificationProvider } from './contexts/NotificationContext';
import { Navbar, Footer, AdminRoute, AppLayout } from './components';
import Home from './pages/Home';
import Login from './pages/Login';
import Register from './pages/Register';
import Transcripts from './pages/Transcripts';
import LiveTranscription from './pages/LiveTranscription';
import TranscriptView from './pages/TranscriptView';
import Processing from './pages/Processing';
import Profile from './pages/Profile';
import Developer from './pages/Developer';
import Pricing from './pages/Pricing';
import PaymentSuccess from './pages/PaymentSuccess';
import Privacy from './pages/Privacy';
import Terms from './pages/Terms';
import Cookies from './pages/Cookies';

// Admin components
import { AdminProvider } from './contexts/AdminContext';

import AdminLogin from './pages/admin/AdminLogin';
import AdminLayout from './pages/admin/AdminLayout';
import Overview from './pages/admin/Overview';
import Users from './pages/admin/Users';
import Transcriptions from './pages/admin/Transcriptions';
import ApiPools from './pages/admin/ApiPools';
import Cache from './pages/admin/Cache';
import Revenue from './pages/admin/Revenue';
import SystemHealth from './pages/admin/SystemHealth';

const ProtectedRoute = ({ children }: { children: React.ReactNode }) => {
  const { user, loading } = useAuth();
  if (loading) return <div className="h-screen flex items-center justify-center font-semibold text-on-surface-variant">Loading...</div>;
  if (!user) return <Navigate to="/" replace />;
  return <>{children}</>;
};

const PublicRoute = ({ children }: { children: React.ReactNode }) => {
  const { user, loading } = useAuth();
  if (loading) return <div className="h-screen flex items-center justify-center font-semibold text-on-surface-variant">Loading...</div>;
  if (user) return <Navigate to="/transcripts" replace />;
  return <>{children}</>;
};

// Simple layout wrapper for routes that need the Navbar
const Layout = ({ children }: { children: React.ReactNode }) => (
  <div className="min-h-screen flex flex-col bg-background text-on-surface">
    <Navbar />
    <main className="flex-1 pt-16 flex flex-col">
      {children}
    </main>
    <Footer />
  </div>
);

// Smart wrapper: uses AppLayout (with notification bell) for authenticated users
const PricingRoute = () => {
  const { user, loading } = useAuth();
  if (loading) return <div className="h-screen flex items-center justify-center font-semibold text-on-surface-variant">Loading...</div>;
  if (user) return <AppLayout><Pricing /></AppLayout>;
  return <Layout><Pricing /></Layout>;
};

export default function App() {
  return (
    <AuthProvider>
      <ToastProvider>
      <NotificationProvider>
      <AdminProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/" element={<PublicRoute><Layout><Home /></Layout></PublicRoute>} />
            <Route path="/login" element={<PublicRoute><Layout><Login /></Layout></PublicRoute>} />
            <Route path="/register" element={<PublicRoute><Layout><Register /></Layout></PublicRoute>} />
            <Route path="/pricing" element={<PricingRoute />} />
            <Route path="/privacy" element={<Layout><Privacy /></Layout>} />
            <Route path="/terms" element={<Layout><Terms /></Layout>} />
            <Route path="/cookies" element={<Layout><Cookies /></Layout>} />

            <Route path="/transcripts" element={
              <ProtectedRoute>
                <AppLayout><Transcripts /></AppLayout>
              </ProtectedRoute>
            } />
            <Route path="/payment/success" element={
              <ProtectedRoute>
                <AppLayout><PaymentSuccess /></AppLayout>
              </ProtectedRoute>
            } />

            <Route path="/transcript/:id" element={
              <ProtectedRoute>
                <AppLayout><TranscriptView /></AppLayout>
              </ProtectedRoute>
            } />

            <Route path="/processing/:id" element={
              <ProtectedRoute>
                <AppLayout><Processing /></AppLayout>
              </ProtectedRoute>
            } />

            <Route path="/live" element={
              <ProtectedRoute>
                <AppLayout><LiveTranscription /></AppLayout>
              </ProtectedRoute>
            } />

            <Route path="/developer" element={
              <ProtectedRoute>
                <AppLayout><Developer /></AppLayout>
              </ProtectedRoute>
            } />

            <Route path="/profile" element={
              <ProtectedRoute>
                <AppLayout><Profile /></AppLayout>
              </ProtectedRoute>
            } />

            {/* Admin Routes */}
            <Route path="/admin/login" element={<AdminLogin />} />
            <Route path="/admin/*" element={
              <AdminRoute>
                <AdminLayout>
                  <Routes>
                    <Route index element={<Navigate to="/admin/overview" replace />} />
                    <Route path="/overview" element={<Overview />} />
                    <Route path="/users" element={<Users />} />
                    <Route path="/transcriptions" element={<Transcriptions />} />
                    <Route path="/api-pools" element={<ApiPools />} />
                    <Route path="/cache" element={<Cache />} />
                    <Route path="/revenue" element={<Revenue />} />
                    <Route path="/system" element={<SystemHealth />} />
                  </Routes>
                </AdminLayout>
              </AdminRoute>
            } />

            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </AdminProvider>
      </NotificationProvider>
      </ToastProvider>
    </AuthProvider>
  );
}