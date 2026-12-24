import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

const backend = process.env.TMI_BACKEND_URL ?? 'http://127.0.0.1:8001'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5174,
    proxy: {
      '/api': { target: backend, ws: false },
      '/media': backend,
    },
  },
})
