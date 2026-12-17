import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

/**
 * M5.8.3-R1 审阅页（仅 dev server）静态映射：
 * /r1/<filename> → 仓库根 M5.8.3_R1/comparisons/<filename>，避免复制 ~10MB 对照图进 public。
 */
function r1ReviewAssets(): Plugin {
  const dir = fileURLToPath(new URL('../../M5.8.3_R1/comparisons', import.meta.url));
  return {
    name: 'r1-review-assets',
    configureServer(server) {
      server.middlewares.use('/r1', (req, res, next) => {
        const rel = decodeURIComponent((req.url ?? '').split('?')[0] ?? '').replace(/^\/+/, '');
        if (!rel || rel.includes('..')) {
          res.statusCode = 400;
          res.end('bad request');
          return;
        }
        const file = path.join(dir, rel);
        if (!fs.existsSync(file) || !fs.statSync(file).isFile()) {
          next();
          return;
        }
        const ext = path.extname(file).toLowerCase();
        res.setHeader('Content-Type', ext === '.png' ? 'image/png' : ext === '.jpg' || ext === '.jpeg' ? 'image/jpeg' : 'application/octet-stream');
        fs.createReadStream(file).pipe(res);
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), r1ReviewAssets()],
  resolve: {
    alias: {
      '@': path.resolve(process.cwd(), 'src'),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5273,
    strictPort: false,
    open: false,
  },
  build: {
    target: 'es2020',
    sourcemap: false,
  },
});
