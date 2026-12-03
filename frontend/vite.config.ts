import { publicPagesPlugin } from "./publicPagesPlugin"
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// Dev-server proxy target. Defaults to the host-published API (127.0.0.1:8002).
// Override with VITE_PROXY_TARGET when the API is only reachable on the Docker
// network IP (e.g. LAN preview: VITE_PROXY_TARGET=http://172.18.0.4:8002).
// This affects `vite dev` ONLY — production builds never use the proxy.
const API_TARGET = process.env.VITE_PROXY_TARGET || 'http://127.0.0.1:8002'
const WS_TARGET = API_TARGET.replace(/^http/, 'ws')

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    publicPagesPlugin(),
  ],
  server: {
    allowedHosts: [
      'jaclyn-prelingual-eighthly.ngrok-free.dev',
      'soundinked.com',
      'www.soundinked.com'
    ],
    proxy: {
      '/auth': {
        target: API_TARGET,
        changeOrigin: true,
        // `/auth/callback` is BOTH an API endpoint (POST, called by the SPA)
        // and a client route (GET navigation, the OAuth/email-confirm landing
        // page). In prod these live on different hosts (SPA on soundinked.com,
        // API on api.soundinked.com) so they never collide; in dev the proxy
        // catches the whole `/auth` prefix. Let browser GET navigations to
        // `/auth/callback` fall through to the SPA; everything else proxies.
        bypass: (req) => {
          if (
            req.method === 'GET' &&
            req.url?.split('?')[0] === '/auth/callback' &&
            (req.headers.accept || '').includes('text/html')
          ) {
            return '/index.html'
          }
          return undefined
        },
      },
      '/api': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/profile/me': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/profile/avatar': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/profile/update': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/profile/stats': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/profile/transcriptions': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/profile/change-password': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/status': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/dashboard-stats': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/transcribe': {
        target: API_TARGET,
        changeOrigin: true,
        timeout: 300000, // 5 minute timeout for large file uploads
      },
      '/admin/auth': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/admin/stats': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/admin/groq-pool': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/admin/ollama-pool': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/admin/users': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/usage-stats': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/generate': {
        target: API_TARGET,
        changeOrigin: true,
      },
      '/ws': {
        target: WS_TARGET,
        ws: true,
        changeOrigin: true,
      },
    }
  },
  build: {
    outDir: '../static',
    emptyOutDir: true
  }
})
