import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// During development the Flask API runs on :5000; Vite proxies /api to it.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': 'http://127.0.0.1:5000' },
  },
})
