import { resolve } from 'node:path';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// One renderer bundle, several small pages. Loaded from disk with file://, so paths stay relative.
export default defineConfig({
	root: resolve(__dirname, 'src/renderer'),
	base: './',
	plugins: [react()],
	publicDir: resolve(__dirname, '../../assets/brand'),
	build: {
		outDir: resolve(__dirname, 'dist/renderer'),
		emptyOutDir: true,
		target: 'chrome130',
		// Never inline assets as data: URLs. The pages' CSP (script-src 'self') blocks a data: audio worklet, which
		// would silently break the microphone pipeline (wake word, listening, push-to-talk).
		assetsInlineLimit: 0,
		rollupOptions: {
			input: {
				capsule: resolve(__dirname, 'src/renderer/capsule.html'),
				overlay: resolve(__dirname, 'src/renderer/overlay.html'),
				home: resolve(__dirname, 'src/renderer/home.html'),
				preview: resolve(__dirname, 'src/renderer/preview.html'),
			},
		},
	},
});
