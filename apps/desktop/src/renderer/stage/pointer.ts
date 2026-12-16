// Flies Yuna's cursor to the thing she means and boxes it.
export {};
const yuna = (window as any).yuna;
const me = document.getElementById('me')!;
const box = document.getElementById('box')!;
const tag = document.getElementById('tag')!;

yuna.on.stage((aim: { x: number; y: number; w: number; h: number; label: string; caption?: string; from: { x: number; y: number } }) => {
	const words = document.getElementById('words')!;
	words.textContent = aim.caption ?? '';
	me.style.display = aim.caption ? 'none' : '';
	if (aim.caption) {
		box.style.opacity = '0';
		words.style.left = `${Math.min(aim.x, innerWidth - 350)}px`;
		words.style.top = `${Math.min(aim.y, innerHeight - words.offsetHeight - 8)}px`;
		return;
	}
	me.style.transition = 'none';
	me.style.transform = `translate(${aim.from.x}px, ${aim.from.y}px)`;
	box.style.transition = 'none';
	box.style.opacity = '0';
	Object.assign(box.style, { left: `${aim.x - 5}px`, top: `${aim.y - 5}px`, width: `${aim.w + 4}px`, height: `${aim.h + 4}px` });
	tag.textContent = aim.label ? `Yuna · ${aim.label}` : 'Yuna';
	void me.offsetWidth; // start from there before flying
	me.style.transition = box.style.transition = '';
	me.style.transform = `translate(${aim.x + aim.w / 2}px, ${aim.y + aim.h / 2}px)`;
	box.style.opacity = '1';
});
yuna.stageReady();
