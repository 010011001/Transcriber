import NotFound from './pages/NotFound';
// Build entry. Only the signed-out view of published pages is rendered here.
import { renderToStaticMarkup } from 'react-dom/server';
import { StaticRouter, useRoutes } from 'react-router-dom';
import { AuthProvider } from './contexts/AuthContext';
import Home from './pages/Home';
import Pricing from './pages/Pricing';
import { PublicLayout, publicInfoRoutes } from './publicRoutes';
import { PAGE_META } from './seo';

const publicRoutes = [
  { path: '/404', element: <PublicLayout><NotFound /></PublicLayout> },
  { path: '/', element: <PublicLayout><Home /></PublicLayout> },
  { path: '/pricing', element: <PublicLayout><Pricing /></PublicLayout> },
  ...publicInfoRoutes,
];

function PublicPage() {
  const page = useRoutes(publicRoutes);
  if (!page) throw new Error('Missing public page for prerendering');
  return page;
}

export function renderPublicBody(path: string): string {
  if (PAGE_META[path]?.noindex) return '';
  return renderToStaticMarkup(
    <StaticRouter location={path}>
      <AuthProvider><PublicPage /></AuthProvider>
    </StaticRouter>,
  );
}
