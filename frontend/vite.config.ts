import path from 'path';
import fs from 'node:fs';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { VitePWA } from 'vite-plugin-pwa';

// VITE_SUPABASE_ANON_KEY is intentionally NOT required here: a missing key
// disables the savings leaderboard at runtime (see src/lib/supabase.ts) rather
// than failing the build, so the package/app stays publishable without it.
// ultron gui sets the proxy target without exposing an absolute API URL to the
// browser, so requests stay on Vite's origin even on a custom frontend port.
const apiTarget = process.env.OPENJARVIS_VITE_PROXY_TARGET
  || process.env.VITE_API_URL
  || 'http://localhost:8000';
const visionDir = path.resolve(import.meta.dirname, 'node_modules/@mediapipe/tasks-vision');
const visionFiles = ['LICENSE', 'NOTICE', 'vision_bundle.mjs',
  ...fs.readdirSync(path.join(visionDir, 'wasm')).map(name => `wasm/${name}`)];

export default defineConfig({
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  plugins: [
    {
      name: 'offline-vision',
      generateBundle() {
        for (const file of visionFiles) {
          this.emitFile({ type: 'asset', fileName: `vision-tracker/${file}`, source: fs.readFileSync(path.join(visionDir, file)) });
        }
      },
      configureServer(server) {
        // The sandboxed tracker has an opaque origin, so its own files need CORS in dev
        // too (the FastAPI build serves them with it in production).
        const models = ['gesture_recognizer.task', 'efficientdet_lite0.tflite'];
        server.middlewares.use('/vision-tracker', (req, res, next) => {
          const file = req.url?.slice(1) || '';
          const packaged = visionFiles.includes(file);
          if (!packaged && !models.includes(file)) return next();
          res.setHeader('Access-Control-Allow-Origin', '*');
          res.setHeader('Content-Type', file.endsWith('.wasm') ? 'application/wasm' : file.endsWith('.mjs') ? 'text/javascript' : 'application/octet-stream');
          fs.createReadStream(path.join(packaged ? visionDir : path.resolve(import.meta.dirname, 'public/vision-tracker'), file)).pipe(res);
        });
      },
    },
    react(),
    tailwindcss(),
    VitePWA({
      registerType: 'autoUpdate',
      manifest: {
        name: 'Ultron',
        short_name: 'Ultron',
        description: 'On-device AI assistant',
        theme_color: '#161618',
        background_color: '#161618',
        display: 'standalone',
        icons: [
          { src: 'pwa-192x192.png', sizes: '192x192', type: 'image/png' },
          { src: 'pwa-512x512.png', sizes: '512x512', type: 'image/png' },
        ],
      },
      workbox: {
        globPatterns: ['**/*.{js,css,html,ico,png,svg}'],
        globIgnores: ['vision-tracker/**'],
        navigateFallbackDenylist: [/^\/vision-tracker\//, /^\/v1\//, /^\/health/, /^\/dashboard/, /^\/api\//],
      },
    }),
  ],
  build: {
    outDir: '../src/ultron/server/static',
    emptyOutDir: true,
    // Preserve the Vite 6 browser baseline for existing desktop webviews.
    target: ['es2020', 'edge88', 'firefox78', 'chrome87', 'safari14'],
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: 'react', test: /node_modules[\\/](react|react-dom)[\\/]/ },
            {
              name: 'markdown',
              test: /node_modules[\\/](react-markdown|rehype-highlight|remark-gfm)[\\/]/,
            },
            { name: 'charts', test: /node_modules[\\/]recharts[\\/]/ },
            { name: 'router', test: /node_modules[\\/]react-router[\\/]/ },
          ],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      // ws: true is required for the /v1/agents/events WebSocket. Without it
      // Vite proxies the HTTP request but not the upgrade, so the socket never
      // opens — no error, no close event, just silence — and every live agent
      // view sits empty in dev while working in a production build.
      '/v1': {
        target: apiTarget,
        changeOrigin: true,
        ws: true,
      },
      '/health': apiTarget,
      '/api': apiTarget,
      // Voice mode talks to the local OmniRoute gateway directly: ~0.3s to
      // first token vs ~4.6s through the agent server's tool-laden prompt.
      '/omni': {
        target: process.env.OMNIROUTE_URL || 'http://127.0.0.1:20128',
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/omni/, ''),
      },
    },
  },
});
