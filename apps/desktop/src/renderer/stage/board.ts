// Shows a drawing as stacked pictures, one layer per step, with its words underneath.
export {};
const yuna = (window as any).yuna;
const paper = document.getElementById('paper')!;
import { showModel, type Part } from './model';

const set = (id: string, text: string) => (document.getElementById(id)!.textContent = text);

// Loaded as an image, so scripts in it never run and it can't fetch anything.
function picture(fragment: string): string {
	const svg = fragment.trimStart().startsWith('<svg')
		? fragment
		: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 700" fill="none" stroke="#f5f3ee" stroke-width="4" stroke-linejoin="round" stroke-linecap="round" font-family="Segoe UI, sans-serif" font-size="30"><style>text{fill:#d9c7a3;stroke:none}</style>${fragment}</svg>`;
	return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

yuna.on.stage((drawing: { title?: string; caption?: string; layers?: string[]; parts?: Part[]; step?: number; of?: number }) => {
	set('title', drawing.title ?? '');
	set('caption', drawing.caption ?? '');
	set('count', (drawing.of ?? 1) > 1 ? `Step ${drawing.step} of ${drawing.of}` : '');
	paper.setAttribute('aria-label', drawing.caption || drawing.title || 'Drawing');
	showModel(paper, drawing.parts ?? [], (label) => label && set('caption', label));
	const layers = (drawing.layers ?? []).filter(Boolean);
	const images = () => paper.querySelectorAll('img');
	while (images().length > layers.length) images()[images().length - 1].remove();
	layers.forEach((layer, index) => {
		const source = picture(layer);
		let image = images()[index] as HTMLImageElement | undefined;
		if (!image) {
			image = document.createElement('img');
			image.alt = '';
			image.onerror = () => (image!.style.display = 'none'); // a layer the model got wrong is left out
			paper.append(image);
		}
		if (image.src !== source) {
			image.style.display = '';
			image.src = source;
		}
	});
});
yuna.stageReady();
