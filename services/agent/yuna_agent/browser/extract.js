// Installed into the page by the Yuna executor. Reads the visible form semantically: labels, roles, allowed choices,
// required state, validation errors, receipts and element bounds. It never reads cookies, storage or hidden inputs,
// and password fields are reported without their value.
(() => {
	if (window.__yunaVersion === 4) return;
	window.__yunaVersion = 4;
	const ATTR = 'data-yuna-id';
	let sequence = 0;
	window.__yunaActing = false;
	window.__yunaUserEdits = [];
	window.__yunaLastMouse = null;

	const elementId = (element) => {
		let id = element.getAttribute(ATTR);
		if (!id) {
			id = 'y' + ++sequence + Math.random().toString(36).slice(2, 5);
			element.setAttribute(ATTR, id);
		}
		return id;
	};
	const recordUserEdit = (event) => {
		// CDP input is trusted too, so Yuna flags its own actions with __yunaActing while they run.
		if (window.__yunaActing || !event.isTrusted) return;
		const target = event.target;
		if (target && target.getAttribute) window.__yunaUserEdits.push({ element_id: target.getAttribute(ATTR), at: Date.now() });
	};
	document.addEventListener('input', recordUserEdit, true);
	document.addEventListener('change', recordUserEdit, true);
	window.addEventListener(
		'mousemove',
		(event) => {
			if (event.isTrusted) window.__yunaLastMouse = [event.screenX, event.screenY, event.clientX, event.clientY];
		},
		{ passive: true, capture: true },
	);

	const clean = (text) => (text || '').replace(/[\s ]+/g, ' ').trim();
	const isVisible = (element) => {
		if (!element || !element.getClientRects().length) return false;
		const style = getComputedStyle(element);
		return style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity) !== 0;
	};
	const rectOf = (element) => {
		const rect = element.getBoundingClientRect();
		return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
	};
	const rootOf = (element) => element.getRootNode() || document;
	const textOfIds = (element, attribute) => {
		const ids = (element.getAttribute(attribute) || '').split(/\s+/).filter(Boolean);
		const root = rootOf(element);
		return clean(ids.map((id) => (root.getElementById ? root.getElementById(id) : document.getElementById(id))?.textContent || '').join(' '));
	};
	const labelOf = (element) => {
		const labelledBy = textOfIds(element, 'aria-labelledby');
		if (labelledBy) return labelledBy;
		const aria = clean(element.getAttribute('aria-label'));
		if (aria) return aria;
		if (element.id) {
			const root = rootOf(element);
			const label = root.querySelector && root.querySelector(`label[for="${CSS.escape(element.id)}"]`);
			if (label) return clean(label.textContent.replace(/\*/g, ''));
		}
		const wrapping = element.closest('label');
		if (wrapping) {
			const copy = wrapping.cloneNode(true);
			copy.querySelectorAll('input,select,textarea').forEach((node) => node.remove());
			const text = clean(copy.textContent.replace(/\*/g, ''));
			if (text) return text;
		}
		return clean(element.getAttribute('placeholder')) || clean(element.getAttribute('name')) || '';
	};
	const groupLabelOf = (element) => {
		const group = element.closest('fieldset,[role=radiogroup],[role=group]');
		if (!group) return '';
		const legend = group.querySelector('legend');
		if (legend) return clean(legend.textContent.replace(/\*/g, ''));
		return textOfIds(group, 'aria-labelledby') || clean(group.getAttribute('aria-label'));
	};
	const errorTextOf = (element) => {
		const described = textOfIds(element, 'aria-describedby');
		const invalid = element.getAttribute('aria-invalid') === 'true';
		return { hint: described, error: invalid ? described || element.validationMessage || 'invalid' : '' };
	};

	// Walk the document and open shadow roots. Cross-origin iframes are out of reach by design.
	const collect = (selector) => {
		const found = [];
		const walk = (root) => {
			root.querySelectorAll(selector).forEach((node) => found.push(node));
			root.querySelectorAll('*').forEach((node) => node.shadowRoot && walk(node.shadowRoot));
		};
		walk(document);
		return found;
	};

	const kindOf = (element) => {
		const tag = element.tagName.toLowerCase();
		if (tag === 'select') return 'select';
		if (tag === 'textarea') return 'textarea';
		const type = (element.getAttribute('type') || 'text').toLowerCase();
		if (['text', 'search', 'url'].includes(type)) return 'text';
		if (['email', 'tel', 'number', 'date', 'radio', 'checkbox', 'file'].includes(type)) return type;
		if (type === 'password') return 'other';
		return 'other';
	};

	window.__yunaExtract = () => {
		const fields = [];
		const radioGroups = new Map();
		for (const element of collect('input,select,textarea')) {
			const type = (element.getAttribute('type') || '').toLowerCase();
			if (type === 'hidden' || type === 'submit' || type === 'button' || type === 'reset' || type === 'image') continue;
			if (!isVisible(element)) continue;
			const kind = kindOf(element);
			const required = element.required || element.getAttribute('aria-required') === 'true';
			const { hint, error } = errorTextOf(element);
			if (kind === 'radio') {
				const key = element.name || elementId(element);
				if (!radioGroups.has(key)) {
					const field = {
						field_id: elementId(element),
						label: groupLabelOf(element) || element.name,
						name: element.name || '',
						kind: 'radio',
						required,
						options: [],
						value: '',
						hint,
						validation_message: error,
						bounds: rectOf(element.closest('fieldset,[role=radiogroup]') || element),
						disabled: element.disabled,
					};
					radioGroups.set(key, field);
					fields.push(field);
				}
				const field = radioGroups.get(key);
				field.required = field.required || required;
				field.options.push({ value: elementId(element), label: labelOf(element) || element.value });
				if (element.checked) field.value = labelOf(element) || element.value;
				continue;
			}
			const field = {
				field_id: elementId(element),
				label: labelOf(element),
				name: element.name || '',
				kind,
				required,
				options: [],
				value: type === 'password' ? '' : kind === 'checkbox' ? '' : kind === 'file' ? (element.files && element.files[0] ? element.files[0].name : '') : element.value || '',
				checked: kind === 'checkbox' ? element.checked : null,
				placeholder: clean(element.getAttribute('placeholder')),
				hint,
				validation_message: error,
				bounds: rectOf(element),
				disabled: element.disabled,
			};
			if (kind === 'select') {
				field.options = Array.from(element.options)
					.filter((option) => option.value !== '' && !option.disabled)
					.map((option) => ({ value: option.value, label: clean(option.textContent) }));
				const selected = element.selectedOptions[0];
				field.value = selected && selected.value !== '' ? clean(selected.textContent) : '';
			}
			fields.push(field);
		}

		const buttons = [];
		for (const element of collect('button,input[type=submit],input[type=button],[role=button]')) {
			if (!isVisible(element)) continue;
			const text = clean(element.textContent || element.value || element.getAttribute('aria-label'));
			if (!text) continue;
			let kind = 'other';
			if (/^(next|continue|proceed|save and continue)\b/i.test(text)) kind = 'next';
			else if (/^(back|previous)\b/i.test(text)) kind = 'back';
			else if (/\b(submit|send|apply|place .*order|confirm|finish|register|sign (me )?up|join|book|pay)\b/i.test(text)) kind = 'submit';
			// A form's submit button submits whatever its label says ("Sign me up", "Let's go").
			else if (element.form && element.type === 'submit') kind = 'submit';
			buttons.push({ button_id: elementId(element), text, kind, bounds: rectOf(element), disabled: !!element.disabled });
		}

		const errors = [];
		for (const element of collect('[role=alert],.error-summary,.form-error')) {
			if (isVisible(element) && clean(element.textContent)) errors.push(clean(element.textContent).slice(0, 300));
		}

		let receiptText = '';
		let receiptReference = '';
		const receipt = collect('[data-receipt],[role=status]').find((node) => isVisible(node) && clean(node.textContent));
		const bodyText = clean(document.body ? document.body.innerText : '').slice(0, 4000);
		// Keywords in any case, the code itself in capitals (JS has no inline case-insensitive group).
		const referenceMatch = bodyText.match(/\b(?:[Rr]eference|[Cc]onfirmation|[Aa]pplication|[Oo]rder)\s*(?:[Nn]umber|[Nn]o\.?|ID|[Ii]d|#)?\s*[:#]?\s*([A-Z]{1,4}-?[A-Z0-9]{4,}(?:-[A-Z0-9]+)*)\b/);
		if (receipt) receiptText = clean(receipt.textContent).slice(0, 400);
		if (referenceMatch) receiptReference = referenceMatch[1];

		const review = collect('[data-review],.review-summary,[data-total]').filter(isVisible).map((node) => clean(node.textContent)).join(' | ').slice(0, 1500);
		const stepNode = collect('[aria-current=step],.step-label').find(isVisible);
		const stepMatch = bodyText.match(/step\s+\d+\s+of\s+\d+/i);
		const heading = collect('h1,h2').find(isVisible);
		return {
			url: location.href,
			title: document.title,
			heading: heading ? clean(heading.textContent) : '',
			step_label: stepNode ? clean(stepNode.textContent) : stepMatch ? stepMatch[0] : '',
			fields,
			buttons,
			errors,
			review_text: review,
			receipt_text: receiptText,
			receipt_reference: receiptReference,
			metrics: {
				screen_x: window.screenX,
				screen_y: window.screenY,
				outer_width: window.outerWidth,
				outer_height: window.outerHeight,
				inner_width: window.innerWidth,
				inner_height: window.innerHeight,
				device_pixel_ratio: window.devicePixelRatio,
				last_mouse: window.__yunaLastMouse,
			},
			user_edits: window.__yunaUserEdits.splice(0),
		};
	};

	// "Where is Export?": the best visible control or label whose text matches, with its bounds.
	window.__yunaFind = (query) => {
		const words = clean(query).toLowerCase().split(' ').filter((word) => word.length > 1);
		let best = null;
		for (const element of collect('button,a,[role=button],[role=menuitem],[role=tab],label,summary,input[type=submit],h1,h2,h3,legend')) {
			if (!isVisible(element)) continue;
			const text = clean(element.textContent || element.value || element.getAttribute('aria-label')).toLowerCase();
			if (!text || text.length > 120) continue;
			const hits = words.filter((word) => text.includes(word)).length;
			if (!hits) continue;
			const score = hits / words.length - text.length / 1000 + (element.matches('button,a,[role=button],input') ? 0.05 : 0);
			if (!best || score > best.score) best = { score, element, text };
		}
		if (!best) return null;
		best.element.scrollIntoView({ block: 'center', inline: 'nearest' });
		return { element_id: elementId(best.element), text: clean(best.element.textContent || best.element.value).slice(0, 80), bounds: rectOf(best.element), confidence: best.score };
	};

	window.__yunaBounds = (id) => {
		const element = collect(`[${ATTR}="${id}"]`)[0];
		if (!element) return null;
		element.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
		return rectOf(element.closest('fieldset,[role=radiogroup]') && element.type === 'radio' ? element.closest('fieldset,[role=radiogroup]') : element);
	};

	window.__yunaElement = (id) => collect(`[${ATTR}="${id}"]`)[0] || null;
	window.__yunaId = elementId;
	window.__yunaCollect = collect;
})();
