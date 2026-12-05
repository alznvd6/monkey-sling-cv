import { defineConfig } from 'vite';

export default defineConfig({
  server: {
    watch: {
      ignored: ['**/tmp/**'],
    },
  },
  // Rapier 0.21 ships a bundler-target WASM module. Vite/Rolldown handles it
  // natively (see the build output's rapier_wasm3d_bg asset), but the dep
  // pre-bundler wraps it in a way that breaks the WASM bindings in dev, so
  // serve the package source directly instead.
  optimizeDeps: {
    exclude: ['@dimforge/rapier3d'],
  },
});
