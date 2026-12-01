import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
import stylex from '@stylexjs/unplugin';

// The built app is served by the review server at /v2/ (see src/clipforge/web/server.py).
// `npm run dev` proxies the API to a running `clipforge ui` on 127.0.0.1:8765.
// StyleX compiles only our own stylex.create() calls; Astryx components come prebuilt (astryx.css).
export default defineConfig({
  base: '/v2/',
  plugins: [stylex.vite(), react()],
  build: {outDir: '../src/clipforge/web/static_v2', emptyOutDir: true},
  server: {
    port: 5173,
    proxy: {'/api': 'http://127.0.0.1:8765', '/media': 'http://127.0.0.1:8765'},
  },
});
