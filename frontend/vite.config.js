import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The backend is served by FastAPI on port 8000.
// /api/* is proxied there with the prefix stripped, ready for when the
// mock API in src/mock/api.js is replaced by real fetch() calls.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
