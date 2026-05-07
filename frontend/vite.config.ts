import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
  ],
  server: {
    allowedHosts: [
      'jaclyn-prelingual-eighthly.ngrok-free.dev',
      'soundinked.com',
      'www.soundinked.com'
    ],
    proxy: {
      '/auth': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/api': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/profile/me': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/profile/avatar': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/profile/update': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/profile/stats': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/profile/transcriptions': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/profile/change-password': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/status': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/dashboard-stats': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/transcribe': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
        timeout: 300000, // 5 minute timeout for large file uploads
      },
      '/admin/auth': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/admin/stats': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/admin/groq-pool': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/admin/ollama-pool': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/admin/users': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/usage-stats': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/generate': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://127.0.0.1:8002',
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
