import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 3000,
    proxy: {
      '/api':         { target: 'http://localhost:8000', changeOrigin: true },
      // Regex with trailing slash so the SPA route "/captures" still loads
      // index.html; only the image paths "/captures/<file>" hit the backend.
      '^/captures/.+': { target: 'http://localhost:8000', changeOrigin: true },
      '/ws':          { target: 'ws://localhost:8000',  ws: true },
    },
  },
});
