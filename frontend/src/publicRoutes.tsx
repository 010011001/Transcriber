import type { ReactNode } from 'react';
import Navbar from './components/common/Navbar';
import Footer from './components/common/Footer';
import Privacy from './pages/Privacy';
import Terms from './pages/Terms';
import Cookies from './pages/Cookies';
import Help from './pages/Help';
import HowItWorks from './pages/HowItWorks';
import Contact from './pages/Contact';
import UseCase from './pages/UseCase';
import RecordingConsent from './pages/RecordingConsent';

export const PublicLayout = ({ children }: { children: ReactNode }) => (
  <div className="min-h-screen flex flex-col bg-background text-on-surface overflow-x-hidden w-full">
    <Navbar />
    <main className="flex-1 pt-16 flex flex-col">
      {children}
    </main>
    <Footer />
  </div>
);

export const publicInfoRoutes = [
  { path: 'privacy', element: <PublicLayout><Privacy /></PublicLayout> },
  { path: 'terms', element: <PublicLayout><Terms /></PublicLayout> },
  { path: 'legal/privacy', element: <PublicLayout><Privacy /></PublicLayout> },
  { path: 'legal/terms', element: <PublicLayout><Terms /></PublicLayout> },
  { path: 'cookies', element: <PublicLayout><Cookies /></PublicLayout> },
  // Public help centre — readable before signup (it explains what each plan
  // unlocks), and reachable from the footer + in-app links.
  { path: 'help', element: <PublicLayout><Help /></PublicLayout> },
  { path: 'how-it-works', element: <PublicLayout><HowItWorks /></PublicLayout> },
  { path: 'contact', element: <PublicLayout><Contact /></PublicLayout> },
  // Audience landing pages. Plain Layout, not PublicRoute: these are the
  // pages strangers arrive on from search, and a signed-in user following a
  // link to one should read it rather than be bounced to /transcripts.
  // Unknown slugs redirect home from inside the component — see UseCase.tsx.
  { path: 'for/:slug', element: <PublicLayout><UseCase /></PublicLayout> },
  { path: 'legal/recording-consent', element: <PublicLayout><RecordingConsent /></PublicLayout> },
];
