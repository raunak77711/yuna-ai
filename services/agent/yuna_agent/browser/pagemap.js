// A read-only semantic map of the page: what can be operated, the content cards in reading order, videos, dialogs,
// sign-in walls and upload controls. Installed after extract.js (it reuses its element ids and shadow-root walk).
// It never reads cookies or storage, and password values are never reported.
(() => {
	if (window.__yunaMapVersion === 1) return;
	window.__yunaMapVersion = 1;

	const id = window.__yunaId;
	const collect = window.__yunaCollect;
	const clean = (text) => (text || '').replace(/[\s ]+/g, ' ').trim();
	const cut = (text, size) => (text.length > size ? text.slice(0, size - 1).trimEnd() + '…' : text);

	const visible = (element) => {
		if (!element || !element.getClientRects().length) return false;
		const rect = element.getBoundingClientRect();
		if (rect.width < 1 || rect.height < 1) return false;
		const style = getComputedStyle(element);
		return style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity) !== 0;
	};
	const inViewport = (rect) => rect.bottom > 0 && rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth;
	const rectOf = (element) => {
		const r = element.getBoundingClientRect();
		return { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) };
	};
	const parentOf = (node) => node.parentElement || (node.getRootNode && node.getRootNode().host) || null;
	const inside = (element, selector) => {
		for (let node = element; node; node = parentOf(node)) if (node.matches && node.matches(selector)) return node;
		return null;
	};
	const byIds = (element, attribute) => {
		const root = element.getRootNode();
		return clean((element.getAttribute(attribute) || '').split(/\s+/).filter(Boolean)
			.map((ref) => (root.getElementById ? root.getElementById(ref) : document.getElementById(ref))?.textContent || '').join(' '));
	};

	const roleOf = (element) => {
		const explicit = element.getAttribute('role');
		if (explicit) return explicit.split(' ')[0];
		const tag = element.tagName.toLowerCase();
		if (tag === 'a') return 'link';
		if (tag === 'button' || tag === 'summary') return 'button';
		if (tag === 'textarea' || element.isContentEditable) return 'textbox';
		if (tag === 'select') return 'combobox';
		if (tag === 'video') return 'video';
		if (/^h[1-6]$/.test(tag)) return 'heading';
		if (tag === 'input') {
			const type = (element.getAttribute('type') || 'text').toLowerCase();
			if (['button', 'submit', 'reset', 'image'].includes(type)) return 'button';
			if (type === 'search') return 'searchbox';
			if (type === 'checkbox' || type === 'radio') return type;
			if (type === 'file') return 'file';
			return 'textbox';
		}
		return 'generic';
	};

	const labelText = (element) => {
		if (element.labels && element.labels.length) return clean(element.labels[0].textContent.replace(/\*/g, ''));
		return '';
	};
	const nameOf = (element) => {
		const labelled = byIds(element, 'aria-labelledby');
		if (labelled) return labelled;
		const aria = clean(element.getAttribute('aria-label'));
		if (aria) return aria;
		const tag = element.tagName;
		if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
			const type = (element.getAttribute('type') || '').toLowerCase();
			if (['button', 'submit', 'reset'].includes(type)) return clean(element.value) || type;
			return labelText(element) || clean(element.getAttribute('placeholder')) || clean(element.title) || clean(element.getAttribute('name'));
		}
		if (element.isContentEditable) return clean(element.getAttribute('data-placeholder') || element.getAttribute('aria-placeholder') || element.title);
		const text = clean(element.innerText || element.textContent);
		if (text) return text;
		const image = element.querySelector('img[alt],svg[aria-label],[title]');
		return clean((image && (image.getAttribute('alt') || image.getAttribute('aria-label') || image.getAttribute('title'))) || element.title || element.getAttribute('alt'));
	};

	const INTERACTIVE = 'a[href],button,input:not([type=hidden]),textarea,select,summary,[role=button],[role=link],[role=tab],' +
		'[role=menuitem],[role=checkbox],[role=radio],[role=switch],[role=combobox],[role=textbox],[role=searchbox],[role=option],' +
		'[contenteditable=""],[contenteditable=true]';
	const SEARCHISH = /search|find|खोज/i;

	const formFacts = (element) => {
		const form = element.form || inside(element, 'form');
		const scope = form || inside(element, 'dialog,[role=dialog]');
		if (!scope) return null;
		const fields = [...scope.querySelectorAll('input:not([type=hidden]),textarea,select,[contenteditable=true],[contenteditable=""]')];
		const search = scope.getAttribute('role') === 'search' || SEARCHISH.test(scope.getAttribute('action') || '') ||
			(fields.length === 1 && (fields[0].type === 'search' || fields[0].getAttribute('role') === 'searchbox' || SEARCHISH.test(nameOf(fields[0]))));
		return { search: !!search, fields: fields.length };
	};

	const describe = (element) => {
		const rect = element.getBoundingClientRect();
		const role = roleOf(element);
		const item = { id: id(element), role, name: cut(nameOf(element), 120), tag: element.tagName.toLowerCase(), in_viewport: inViewport(rect), rect: rectOf(element) };
		if (element.disabled || element.getAttribute('aria-disabled') === 'true') item.disabled = true;
		if (element.tagName === 'INPUT') item.type = (element.getAttribute('type') || 'text').toLowerCase();
		if (element.tagName === 'A') item.url = element.href;
		if (role === 'button' || role === 'textbox' || role === 'searchbox') {
			const form = formFacts(element);
			if (form) item.form = form;
			if (role === 'button') item.submits = !!element.form && (element.type === 'submit' || element.tagName === 'INPUT');
		}
		if (role === 'textbox' || role === 'searchbox') {
			if (item.type !== 'password') item.value = cut(clean(element.isContentEditable ? element.innerText : element.value), 2000);
			item.search = item.type === 'search' || role === 'searchbox' || SEARCHISH.test(item.name) || !!(item.form && item.form.search);
		}
		if (inside(element, 'nav,[role=navigation],header,[role=banner]')) item.landmark = 'navigation';
		if (inside(element, 'dialog,[role=dialog],[role=alertdialog]')) item.dialog = true;
		return item;
	};

	const elements = () => {
		const seen = new Set();
		const out = [];
		for (const element of collect(INTERACTIVE)) {
			if (seen.has(element) || !visible(element)) continue;
			seen.add(element);
			const item = describe(element);
			if (!item.name && !['textbox', 'searchbox'].includes(item.role)) continue;
			out.push(item);
			if (out.length >= 400) break;
		}
		return out;
	};

	// ---- content cards: the things a person would call "the videos", "the results", "the posts" ----

	const CARD = 'article,li,[role=article],[role=listitem],ytd-rich-item-renderer,ytd-video-renderer,ytd-grid-video-renderer,' +
		'ytd-compact-video-renderer,yt-lockup-view-model,ytm-shorts-lockup-view-model,[data-card],.card,.post,.result';
	const CHROME = 'nav,footer,aside,[role=navigation],[role=banner],[role=contentinfo],[role=menu],#guide,ytd-guide-renderer,ytd-mini-guide-renderer,tp-yt-app-drawer';
	const DURATION = /^\d{1,2}:\d{2}(:\d{2})?$/;

	const signature = (element) => element.tagName + '.' + (typeof element.className === 'string' ? element.className.split(/\s+/)[0] : '');
	const cardOf = (anchor) => {
		const known = inside(anchor, CARD);
		if (known) return known;
		let node = anchor;
		for (let depth = 0; node && depth < 7; depth++, node = parentOf(node)) {
			const parent = parentOf(node);
			if (!parent || parent === document.body || parent === document.documentElement) return null;
			const twins = [...parent.children].filter((child) => signature(child) === signature(node) && child.querySelector('a[href]'));
			if (twins.length >= 3) return node;
		}
		return null;
	};

	const items = () => {
		const cards = new Map();
		for (const anchor of collect('a[href]')) {
			if (!visible(anchor) || inside(anchor, CHROME)) continue;
			const href = anchor.href;
			if (!href || href.startsWith('javascript:') || href === location.href + '#') continue;
			const card = cardOf(anchor) || anchor;
			if (inside(card, CHROME)) continue;
			if (!cards.has(card)) cards.set(card, []);
			cards.get(card).push(anchor);
		}
		const out = [];
		const seenUrls = new Set();
		for (const [card, anchors] of cards) {
			const usable = (text) => text && text.length >= 6 && !DURATION.test(text);
			const headingNode = card.querySelector('h1,h2,h3,h4,#video-title,[id*=video-title],[class*=title i]');
			const heading = headingNode && visible(headingNode) ? clean(headingNode.innerText || headingNode.getAttribute('title')) : '';
			const named = anchors.map((a) => ({ a, text: clean(a.getAttribute('title') || a.innerText || a.getAttribute('aria-label')) }))
				.filter((entry) => usable(entry.text));
			const main = (headingNode && anchors.find((a) => a.contains(headingNode) || headingNode.contains(a))) ||
				[...named].sort((x, y) => y.text.length - x.text.length)[0]?.a;
			if (!main) continue;
			const title = usable(heading) ? heading : clean(main.getAttribute('title') || main.innerText || main.getAttribute('aria-label'));
			if (!usable(title)) continue;
			// A bare link with a short label is a menu entry, not a piece of content.
			const media = card.querySelector('img,video,picture,ytd-thumbnail,yt-thumbnail-view-model');
			if (!headingNode && !media && title.length < 25) continue;
			const url = main.href;
			if (seenUrls.has(url)) continue;
			seenUrls.add(url);
			const authorNode = card.querySelector('a[href^="/@"],a[href*="/@"],a[href*="/channel/"],[class*=channel i],[class*=author i],[class*=byline i],[rel=author],ytd-channel-name,[data-author]');
			let author = authorNode ? clean(authorNode.innerText || authorNode.getAttribute('aria-label')).split('\n')[0] : '';
			if (author === title) author = '';
			const lines = [...new Set((card.innerText || '').split('\n').map(clean).filter(Boolean))];
			if (!author) {
				const other = anchors.find((a) => a !== main && usable(clean(a.innerText)) && clean(a.innerText) !== title && clean(a.innerText).length < 60);
				if (other) author = clean(other.innerText);
			}
			const duration = lines.find((line) => DURATION.test(line)) || '';
			const meta = lines.filter((line) => line !== title && line !== author && !DURATION.test(line) && line.length > 1 && !title.includes(line) && line !== '•').slice(0, 4);
			const rect = main.getBoundingClientRect();
			const box = card.getBoundingClientRect();
			out.push({
				id: id(main), title: cut(title, 200), author: cut(author, 80), meta: cut(meta.join(' · '), 300), duration,
				url, in_viewport: inViewport(box.width ? box : rect), top: Math.round((box.width ? box.top : rect.top) + scrollY), left: Math.round(box.left || rect.left),
			});
		}
		// Page order as a person reads it: rows from the top, left to right.
		out.sort((a, b) => (Math.abs(a.top - b.top) > 40 ? a.top - b.top : a.left - b.left));
		return out.slice(0, 80);
	};

	// ---- sign-in, verification challenges, dialogs, media, uploads ----

	const SIGN_IN = /^(sign ?in|log ?in|login|sign in to continue|log in to continue)$/i;
	const AUTH_URL = /(\/|\.)(login|log-in|signin|sign-in|authwall|uas\/login|checkpoint|accounts\.)|accounts\.google\.com/i;

	const loginState = (found) => {
		const password = collect('input[type=password]').some(visible);
		const prompt = found.some((item) => (item.role === 'button' || item.role === 'link') && SIGN_IN.test(item.name));
		const authUrl = AUTH_URL.test(location.hostname + location.pathname);
		const emailStep = authUrl && collect('input[type=email],input[autocomplete=username]').some(visible);
		const body = clean(document.body ? document.body.innerText : '').slice(0, 3000);
		const captcha = collect('iframe').some((frame) => visible(frame) && /recaptcha|hcaptcha|turnstile|captcha/i.test(frame.src + ' ' + frame.title));
		const code = collect('input[autocomplete=one-time-code]').some(visible) ||
			/\b(verification code|two[- ]step verification|enter the code|security check|verify (it'?s|that it'?s) you|i'?m not a robot)\b/i.test(body);
		return { wall: password || emailStep || (authUrl && prompt), prompt, challenge: captcha || (code && (password || authUrl)) };
	};

	const videos = () => collect('video').filter(visible).map((video) => {
		const r = video.getBoundingClientRect();
		const area = Math.max(0, Math.min(r.right, innerWidth) - Math.max(r.left, 0)) * Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
		return { id: id(video), playing: !video.paused && !video.ended, position: Math.round(video.currentTime || 0), duration: Number.isFinite(video.duration) ? Math.round(video.duration) : 0, visible_area: Math.round(area) };
	});

	const uploads = () => collect('input[type=file]').map((input) => {
		let label = nameOf(input);
		if (!label || label === input.getAttribute('name')) {
			const box = inside(input, 'label,[role=group],fieldset,form,section,div');
			label = clean(box ? box.innerText : '').split('\n')[0] || label;
		}
		return { id: id(input), label: cut(label || 'file upload', 100), accept: input.getAttribute('accept') || '', multiple: input.multiple, files: [...input.files].map((f) => f.name) };
	});

	const focused = () => {
		let element = document.activeElement;
		while (element && element.shadowRoot && element.shadowRoot.activeElement) element = element.shadowRoot.activeElement;
		if (!element || element === document.body || element === document.documentElement) return null;
		return describe(element);
	};

	const texts = (selector, max, size) => [...new Set(collect(selector).filter(visible).map((n) => cut(clean(n.innerText || n.getAttribute('aria-label')), size)).filter(Boolean))].slice(0, max);

	window.__yunaMap = () => {
		const found = elements();
		return {
			url: location.href,
			title: document.title,
			headings: texts('h1,h2,h3,[role=heading]', 20, 120),
			elements: found,
			items: items(),
			login: loginState(found),
			videos: videos(),
			uploads: uploads(),
			dialogs: collect('dialog[open],[role=dialog],[role=alertdialog]').filter(visible).slice(0, 5)
				.map((d) => cut(clean(d.getAttribute('aria-label') || byIds(d, 'aria-labelledby') || d.querySelector('h1,h2,h3')?.innerText || d.innerText), 160)),
			alerts: texts('[role=alert],.error,.error-summary,.form-error,[aria-live=assertive]', 5, 250),
      statuses: texts('[role=status],[aria-live=polite],output', 5, 250),
			focused: focused(),
			description: cut(clean(document.querySelector('#description-inline-expander,ytd-text-inline-expander')?.innerText ||
				document.querySelector('meta[name=description],meta[property="og:description"]')?.content || ''), 800),
			author: cut(clean(document.querySelector('ytd-watch-metadata ytd-channel-name a,[itemprop=author] [itemprop=name]')?.textContent ||
				document.querySelector('meta[name=author]')?.content || ''), 80),
			scroll: { y: Math.round(scrollY), height: document.documentElement.scrollHeight, viewport: innerHeight },
		};
	};

	// Is this text on the page, outside anything the user could still be editing? (checks that a post really appeared)
	window.__yunaShows = (wanted) => {
		const needle = clean(wanted).toLowerCase();
		if (!needle || !document.body) return false;
		const copy = document.body.cloneNode(true);
		copy.querySelectorAll('textarea,input,script,style,noscript,[contenteditable=""],[contenteditable=true],[hidden],dialog:not([open])').forEach((n) => n.remove());
		return clean(copy.textContent).toLowerCase().includes(needle);
	};

	// ---- short-video feeds (Shorts, TikTok and the like): which video is in view, and how the site moves to the next ----

	const NEXT = /^(next( video| short)?|go to next( video)?|scroll down)$|next video/i;
	const PREVIOUS = /^(previous( video| short)?|go to previous( video)?|scroll up)$|previous video/i;

	window.__yunaFeed = () => {
		const candidates = collect('video').filter(visible).map((video) => {
			const r = video.getBoundingClientRect();
			const overlap = Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
			return { video, overlap, distance: Math.abs(r.top + r.height / 2 - innerHeight / 2) };
		}).filter((c) => c.overlap > 0).sort((a, b) => b.overlap - a.overlap || a.distance - b.distance);
		const video = candidates[0]?.video || null;
		let box = null;
		let scroller = null;
		for (let node = video; node; node = parentOf(node)) {
			if (!box && node !== video && node.matches && node.matches('article,[data-video],[data-e2e*=item],ytd-reel-video-renderer,li')) box = node;
			const style = getComputedStyle(node);
			if (/(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight + 20) { scroller = node; break; }
		}
		if (!box && video) box = video.parentElement;
		const pick = (selector) => {
			const node = (box && box.querySelector(selector)) || null;
			return node ? clean(node.innerText || node.getAttribute('aria-label')) : '';
		};
		const buttons = collect('button,[role=button]').filter(visible);
		const named = (pattern) => buttons.find((b) => pattern.test(clean(b.getAttribute('aria-label') || b.innerText)));
		const next = named(NEXT);
		const previous = named(PREVIOUS);
		const title = pick('h1,h2,h3,[class*=title i],[data-e2e*=desc]') || document.title;
		const author = pick('a[href^="/@"],a[href*="/@"],[class*=author i],[class*=channel i],[data-author]');
		return {
			url: location.href,
			current: video ? {
				key: [video.currentSrc || video.src || video.getAttribute('data-video-id') || '', box?.getAttribute('data-video-id') || box?.id || '', title].join('|'),
				title: cut(title, 200), author: cut(author.split('\n')[0] || '', 80),
				description: cut(pick('[class*=desc i],p,[data-e2e*=desc]'), 500),
				playing: !video.paused, position: Math.round(video.currentTime || 0), id: id(video),
			} : null,
			scroller_id: scroller && scroller !== document.body && scroller !== document.documentElement ? id(scroller) : null,
			next_id: next ? id(next) : null,
			previous_id: previous ? id(previous) : null,
		};
	};
})();
