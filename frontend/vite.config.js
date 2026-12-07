import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// API address; override with LOGPULSE_API when port 8000 is taken
const API = process.env.LOGPULSE_API || 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: API, changeOrigin: true },
      '/ws': { target: API.replace(/^http/, 'ws'), ws: true },
    },
  },
  // three.js is large; it ships as its own chunk, loaded only by the home page's 3D terrain
  build: { chunkSizeWarningLimit: 1000 },
})
