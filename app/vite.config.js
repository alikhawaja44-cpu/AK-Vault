import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'

// Builds straight into the repo root, which is what the live host serves.
// `vite --mode demo` swaps Firebase for an in-memory fake (UI testing only).
const mock = fileURLToPath(new URL('./test/mock-db.js', import.meta.url))
export default defineConfig(({ mode }) => ({
  plugins: [react(), mode === 'demo' && { name: 'mock-db', enforce: 'pre', resolveId: (id, from) => id === './db.js' && from?.includes('/src/') ? mock : null }],
  base: './', build: { outDir: '..', emptyOutDir: false, chunkSizeWarningLimit: 1500 },
}))
