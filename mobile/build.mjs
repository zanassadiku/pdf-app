import { build } from 'esbuild';

// www/ is the Capacitor webDir: index.html and launcher.css are committed, launcher.js is generated (git-ignored).
await build({
  entryPoints: ['src/main.ts'],
  bundle: true,
  minify: true,
  target: 'es2020',
  format: 'iife',
  outfile: 'www/launcher.js',
  // Optional server address filled in for the user, e.g. CONVERTLY_SERVER=https://x.trycloudflare.com
  define: { __DEFAULT_SERVER__: JSON.stringify(process.env.CONVERTLY_SERVER ?? '') },
  logLevel: 'info',
});
