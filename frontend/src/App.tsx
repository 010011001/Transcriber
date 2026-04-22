import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import { Navbar, Footer, AdminRoute } from './components';
import Home from './pages/Home';
import Login from './pages/Login';
import Register from './pages/Register';
import Transcripts from './pages/Transcripts';
import TranscriptView from './pages/TranscriptView';
import Processing from './pages/Processing';
import Profile from './pages/Profile';
import Pricing from './pages/Pricing';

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
  if (!user) return <Navigate to="/login" replace />;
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

export default function App() {
  return (
    <AuthProvider>
      <AdminProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/" element={<Layout><Home /></Layout>} />
            <Route path="/login" element={<Layout><Login /></Layout>} />
            <Route path="/register" element={<Layout><Register /></Layout>} />

            <Route path="/transcripts" element={
              <ProtectedRoute>
                <Layout><Transcripts /></Layout>
              </ProtectedRoute>
            } />
            <Route path="/pricing" element={
              <Layout><Pricing /></Layout>
            } />

            <Route path="/transcript/:id" element={
              <ProtectedRoute>
                <Layout><TranscriptView /></Layout>
              </ProtectedRoute>
            } />

            <Route path="/processing/:id" element={
              <ProtectedRoute>
                <Layout><Processing /></Layout>
              </ProtectedRoute>
            } />

            <Route path="/profile" element={
              <ProtectedRoute>
                <Layout><Profile /></Layout>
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
    </AuthProvider>
  );
}