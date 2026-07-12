import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev server proxies /api → uvicorn on :8000 so the SPA and API share an origin.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
