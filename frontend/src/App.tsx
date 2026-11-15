import { createBrowserRouter, RouterProvider, Navigate, Outlet, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import { ToastProvider } from './contexts/ToastContext';
import { NotificationProvider } from './contexts/NotificationContext';
import { Navbar, Footer, AdminRoute, AppLayout } from './components';
import { usePageMeta } from './seo';
import { ActivityTracker } from './components/common/ActivityTracker';
import Home from './pages/Home';
import Signin from './pages/Signin';
import Signup from './pages/Signup';
import Onboarding from './pages/Onboarding';
import AuthCallback from './pages/AuthCallback';
import RequireOnboarding from './components/auth/RequireOnboarding';
import Transcripts from './pages/Transcripts';
import LiveTranscription from './pages/LiveTranscription';
import FloatWindow from './pages/FloatWindow';
import TranscriptView from './pages/TranscriptView';
import Processing from './pages/Processing';
import Profile from './pages/Profile';
import Developer from './pages/Developer';
import Connectors from './pages/Connectors';
import TtsTranslator from './pages/TtsTranslator';
import ChatAssistant from './pages/ChatAssistant';
import Pricing from './pages/Pricing';
import PaymentSuccess from './pages/PaymentSuccess';
import Privacy from './pages/Privacy';
import Terms from './pages/Terms';
import Cookies from './pages/Cookies';
import Help from './pages/Help';
import HowItWorks from './pages/HowItWorks';
import Contact from './pages/Contact';
import UseCase from './pages/UseCase';
import RecordingConsent from './pages/RecordingConsent';
import Assistant from './pages/Assistant';
import ForgotPassword from './pages/ForgotPassword';
import ResetPassword from './pages/ResetPassword';
import { PwaProvider } from './contexts/PwaContext';
import { AdminProvider } from './contexts/AdminContext';
import AdminLogin from './pages/admin/AdminLogin';
import AdminLayout from './pages/admin/AdminLayout';
import Overview from './pages/admin/Overview';
import Users from './pages/admin/Users';
import Transcriptions from './pages/admin/Transcriptions';
import Finance from './pages/admin/Finance';
import Disputes from './pages/admin/Disputes';
import Infrastructure from './pages/admin/Infrastructure';
import Settings from './pages/admin/Settings';

const ProtectedRoute = ({ children }: { children: React.ReactNode }) => {
  const { user, loading } = useAuth();
  if (loading) return <div className="h-screen flex items-center justify-center font-semibold text-on-surface-variant">Loading...</div>;
  if (!user) return <Navigate to="/" replace />;
  // Auth redesign: every authenticated route funnels incomplete signups to
  // /signup/onboarding (URL-bar entry included — see RequireOnboarding).
  return <RequireOnboarding>{children}</RequireOnboarding>;
};

const PublicRoute = ({ children }: { children: React.ReactNode }) => {
  const { user, loading } = useAuth();
  if (loading) return <div className="h-screen flex items-center justify-center font-semibold text-on-surface-variant">Loading...</div>;
  if (user) return <Navigate to="/transcripts" replace />;
  return <>{children}</>;
};

const Layout = ({ children }: { children: React.ReactNode }) => (
  <div className="min-h-screen flex flex-col bg-background text-on-surface overflow-x-hidden w-full">
    <Navbar />
    <main className="flex-1 pt-16 flex flex-col">
      {children}
    </main>
    <Footer />
  </div>
);

const PricingRoute = () => {
  const { user, loading } = useAuth();
  if (loading) return <div className="h-screen flex items-center justify-center font-semibold text-on-surface-variant">Loading...</div>;
  if (user) return <RequireOnboarding><AppLayout><Pricing /></AppLayout></RequireOnboarding>;
  return <Layout><Pricing /></Layout>;
};

const OnboardingRoute = () => {
  const { user, loading } = useAuth();
  if (loading) return <div className="h-screen flex items-center justify-center font-semibold text-on-surface-variant">Loading...</div>;
  if (!user) return <Navigate to="/signin" replace />;
  return <Layout><Onboarding /></Layout>;
};

const ActivityTrackerWrapper = ({ children }: { children: React.ReactNode }) => {
  const location = useLocation();
  const isAdminRoute = location.pathname.startsWith('/admin');
  return (
    <ActivityTracker disabled={isAdminRoute}>
      {children}
    </ActivityTracker>
  );
};

// Renders nothing; keeps <title>, description and canonical in step with the
// route. Every route serves the same index.html, so without it each page would
// claim the homepage as its canonical and drop out of search results.
const PageMeta = () => {
  usePageMeta();
  return null;
};

const Providers = ({ children }: { children: React.ReactNode }) => (
  <AuthProvider>
    <ToastProvider>
      <NotificationProvider>
        <PwaProvider>
          <ActivityTrackerWrapper>
            <PageMeta />
            {children}
          </ActivityTrackerWrapper>
        </PwaProvider>
      </NotificationProvider>
    </ToastProvider>
  </AuthProvider>
);

const router = createBrowserRouter([
  {
    path: '/',
    element: <Providers><Outlet /></Providers>,
    children: [
      { index: true, element: <PublicRoute><Layout><Home /></Layout></PublicRoute> },
      { path: 'signin', element: <PublicRoute><Layout><Signin /></Layout></PublicRoute> },
      { path: 'signup', element: <PublicRoute><Layout><Signup /></Layout></PublicRoute> },
      // 1-release redirects for bookmarks/old links — deleted in Phase 8.
      { path: 'login', element: <Navigate to="/signin" replace /> },
      { path: 'register', element: <Navigate to="/signup" replace /> },
      // Onboarding is protected but must NOT be wrapped by RequireOnboarding
      // (redirect loop) — hence a bare auth check instead of ProtectedRoute.
      { path: 'signup/onboarding', element: <OnboardingRoute /> },
      // OAuth redirect landing — public, minimal chrome (no Navbar/Footer).
      { path: 'auth/callback', element: <AuthCallback /> },
      { path: 'forgot-password', element: <PublicRoute><Layout><ForgotPassword /></Layout></PublicRoute> },
      { path: 'reset-password', element: <Layout><ResetPassword /></Layout> },
      { path: 'pricing', element: <PricingRoute /> },
      { path: 'privacy', element: <Layout><Privacy /></Layout> },
      { path: 'terms', element: <Layout><Terms /></Layout> },
      { path: 'legal/privacy', element: <Layout><Privacy /></Layout> },
      { path: 'legal/terms', element: <Layout><Terms /></Layout> },
      { path: 'cookies', element: <Layout><Cookies /></Layout> },
      // Public help centre — readable before signup (it explains what each plan
      // unlocks), and reachable from the footer + in-app links.
      { path: 'help', element: <Layout><Help /></Layout> },
      { path: 'how-it-works', element: <Layout><HowItWorks /></Layout> },
      { path: 'contact', element: <Layout><Contact /></Layout> },
      // Audience landing pages. Plain Layout, not PublicRoute: these are the
      // pages strangers arrive on from search, and a signed-in user following a
      // link to one should read it rather than be bounced to /transcripts.
      // Unknown slugs redirect home from inside the component — see UseCase.tsx.
      { path: 'for/:slug', element: <Layout><UseCase /></Layout> },
      { path: 'legal/recording-consent', element: <Layout><RecordingConsent /></Layout> },
      {
        path: 'transcripts',
        element: <ProtectedRoute><AppLayout><Transcripts /></AppLayout></ProtectedRoute>,
      },
      {
        path: 'payment/success',
        element: <ProtectedRoute><AppLayout><PaymentSuccess /></AppLayout></ProtectedRoute>,
      },
      {
        path: 'transcript/:id',
        element: <ProtectedRoute><AppLayout><TranscriptView /></AppLayout></ProtectedRoute>,
      },
      {
        path: 'processing/:id',
        element: <ProtectedRoute><AppLayout><Processing /></AppLayout></ProtectedRoute>,
      },
      {
        path: 'live',
        element: <ProtectedRoute><LiveTranscription /></ProtectedRoute>,
      },
      {
        path: 'live/float',
        element: <FloatWindow />,
      },
      {
        path: 'developer',
        element: <ProtectedRoute><AppLayout><Developer /></AppLayout></ProtectedRoute>,
      },
      {
        path: '/connectors',
        element: <ProtectedRoute><AppLayout><Connectors /></AppLayout></ProtectedRoute>,
      },
      {
        path: 'assistant',
        element: <ProtectedRoute><AppLayout><Assistant /></AppLayout></ProtectedRoute>,
      },
      {
        path: 'tts-translator',
        element: <ProtectedRoute><AppLayout><TtsTranslator /></AppLayout></ProtectedRoute>,
      },
      {
        path: 'voice-agent',
        element: <Navigate to="/chat-assistant" replace />,
      },
      {
        path: 'chat-assistant',
        element: <ProtectedRoute><AppLayout><ChatAssistant /></AppLayout></ProtectedRoute>,
      },
      {
        path: 'profile',
        element: <ProtectedRoute><AppLayout><Profile /></AppLayout></ProtectedRoute>,
      },
      {
        // Admin subtree — isolated so the AdminProvider only mounts when
        // a user actually enters admin territory. Both /admin/login
        // (unauthenticated) and /admin/* (gated by AdminRoute) share
        // the same provider so the auth context is available to
        // AdminLogin, AdminLayout, and AdminRoute alike.
        path: 'admin',
        element: <AdminProvider><Outlet /></AdminProvider>,
        children: [
          { path: 'login', element: <AdminLogin /> },
          {
            path: '',
            element: <AdminRoute><AdminLayout><Outlet /></AdminLayout></AdminRoute>,
            children: [
              { index: true, element: <Navigate to="/admin/overview" replace /> },
              { path: 'overview', element: <Overview /> },
              { path: 'users', element: <Users /> },
              { path: 'transcriptions', element: <Transcriptions /> },
              { path: 'finance', element: <Finance /> },
              { path: 'disputes', element: <Disputes /> },
              { path: 'infrastructure', element: <Infrastructure /> },
              { path: 'settings', element: <Settings /> },
            ],
          },
        ],
      },
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
]);

export default function App() {
  return <RouterProvider router={router} />;
}