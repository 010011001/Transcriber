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
      'jaclyn-prelingual-eighthly.ngrok-free.dev'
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
      '/profile': {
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
      },
      '/admin': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
    }
  },
  build: {
    outDir: '../static',
    emptyOutDir: true
  }
})
