import { copyFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import react from '@vitejs/plugin-react';
import { defineConfig, type Plugin } from 'vite';

// Two builds from the same renderer source:
//
//  - default (`vite build`): the desktop app. One renderer bundle, several small pages, loaded from disk with file://,
//    so paths stay relative (base './'). Output: dist/renderer, which Electron's main process loads.
//  - pages (`vite build --mode pages`): the public website on GitHub Pages, served from a sub-path
//    (https://raunak77711.github.io/yuna-ai/). Only the home page and the state gallery; no desktop bridge exists
//    there, so every live control shows as unavailable and the page labels itself as a web demo.
//    Output: dist/pages. Override the sub-path with YUNA_PAGES_BASE (e.g. '/' for a custom domain).
export default defineConfig(({ mode }) => {
	const pages = mode === 'pages';
	const base = pages ? normaliseBase(process.env.YUNA_PAGES_BASE ?? '/yuna-ai/') : './';
	return {
		root: resolve(__dirname, 'src/renderer'),
		base,
		plugins: [react(), ...(pages ? [pagesSite()] : [])],
		publicDir: resolve(__dirname, '../../assets/brand'),
		build: {
			outDir: resolve(__dirname, pages ? 'dist/pages' : 'dist/renderer'),
			emptyOutDir: true,
			// The desktop build targets Electron's Chromium only; the website must run in other current browsers too.
			target: pages ? 'es2022' : 'chrome130',
			// Never inline assets as data: URLs. The pages' CSP (script-src 'self') blocks a data: audio worklet, which
			// would silently break the microphone pipeline (wake word, listening, push-to-talk).
			assetsInlineLimit: 0,
			rollupOptions: {
				input: pages
					? {
							home: resolve(__dirname, 'src/renderer/home.html'),
							preview: resolve(__dirname, 'src/renderer/preview.html'),
						}
					: {
							capsule: resolve(__dirname, 'src/renderer/capsule.html'),
							overlay: resolve(__dirname, 'src/renderer/overlay.html'),
							widget: resolve(__dirname, 'src/renderer/widget.html'),
							zoom: resolve(__dirname, 'src/renderer/zoom.html'),
							pointer: resolve(__dirname, 'src/renderer/pointer.html'),
							board: resolve(__dirname, 'src/renderer/board.html'),
							orb: resolve(__dirname, 'src/renderer/orb.html'),
							media: resolve(__dirname, 'src/renderer/media.html'),
							home: resolve(__dirname, 'src/renderer/home.html'),
							preview: resolve(__dirname, 'src/renderer/preview.html'),
						},
			},
		},
	};
});

function normaliseBase(value: string): string {
	const trimmed = value.trim().replace(/^\/+|\/+$/g, '');
	return trimmed ? `/${trimmed}/` : '/';
}

/** GitHub Pages serves index.html at the site root: make it the home page, and turn off Jekyll processing. */
function pagesSite(): Plugin {
	let outDir = '';
	return {
		name: 'yuna-pages-site',
		apply: 'build',
		configResolved(config) {
			outDir = config.build.outDir;
		},
		closeBundle() {
			copyFileSync(resolve(outDir, 'home.html'), resolve(outDir, 'index.html'));
			// Same page for unknown paths, so a mistyped link still lands on Yuna rather than GitHub's 404.
			copyFileSync(resolve(outDir, 'home.html'), resolve(outDir, '404.html'));
			writeFileSync(resolve(outDir, '.nojekyll'), '');
		},
	};
}
