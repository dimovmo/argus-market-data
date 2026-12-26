import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@app': new URL('./src/App.tsx', import.meta.url).pathname,
      '@': new URL('./src', import.meta.url).pathname,
      '@api': new URL('./src/api/index.ts', import.meta.url).pathname,
    },
  },
  server: {
    proxy: { '/api': { target: 'http://127.0.0.1:8765', changeOrigin: true } },
  },
  build: {
    outDir: '../src/market_data/dashboard/static',
    emptyOutDir: false,
    rollupOptions: {
      output: { entryFileNames: 'app.js', assetFileNames: 'style[extname]' },
    },
  },
})
