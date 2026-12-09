/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The API runs on 8015 locally (backend: uvicorn app.main:create_app --factory --port 8015).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: { '/api': 'http://127.0.0.1:8015' } },
  test: { environment: 'jsdom', setupFiles: ['./src/test/setup.ts'], css: false },
})
