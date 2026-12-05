// Bundles the Electron main process and preload script (Node side) with esbuild.
import { build } from 'esbuild';

const common = { bundle: true, platform: 'node', target: 'node22', sourcemap: 'linked', external: ['electron'], logLevel: 'warning' };
await build({ ...common, entryPoints: ['src/main/main.ts'], outfile: 'dist/main/main.js', format: 'cjs' });
// The preload runs sandboxed: one CommonJS file with no Node imports beyond electron.
await build({ ...common, entryPoints: ['src/preload/preload.ts'], outfile: 'dist/main/preload.js', format: 'cjs' });
console.log('main + preload built');
