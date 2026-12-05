(() => {
	const form = document.getElementById('application');
	const sections = [...form.querySelectorAll('section[data-step]')];
	const stepper = [...document.querySelectorAll('.stepper li')];
	const back = document.getElementById('back');
	const next = document.getElementById('next');
	const submit = document.getElementById('submit');
	const summary = document.getElementById('error-summary');
	document.getElementById('submission_token').value = crypto.randomUUID();
	let step = 1;

	const show = (n) => {
		step = n;
		sections.forEach((s) => (s.hidden = Number(s.dataset.step) !== n));
		stepper.forEach((li) => (Number(li.dataset.step) === n ? li.setAttribute('aria-current', 'step') : li.removeAttribute('aria-current')));
		back.hidden = n === 1;
		next.hidden = n === 3;
		submit.hidden = n !== 3;
		summary.hidden = true;
		if (n === 3) renderReview();
		window.scrollTo(0, 0);
	};

	const valueOf = (el) => {
		if (el.tagName === 'SELECT') return el.value ? el.selectedOptions[0].textContent : '';
		return el.value.trim();
	};

	const fieldError = (el, message) => {
		const wrap = el.closest('.field, fieldset');
		let note = wrap.querySelector('.error');
		if (!note) {
			note = document.createElement('small');
			note.className = 'error';
			note.id = (el.id || el.name) + '-error';
			wrap.appendChild(note);
		}
		note.textContent = message;
		el.setAttribute('aria-invalid', 'true');
		const hint = el.getAttribute('aria-describedby') || '';
		if (!hint.includes(note.id)) el.setAttribute('aria-describedby', (hint + ' ' + note.id).trim());
	};
	const clearError = (el) => {
		el.removeAttribute('aria-invalid');
		const note = el.closest('.field, fieldset')?.querySelector('.error');
		if (note) {
			note.remove();
			el.setAttribute('aria-describedby', (el.getAttribute('aria-describedby') || '').replace(note.id, '').trim());
		}
	};

	const validate = (n) => {
		const problems = [];
		const section = sections[n - 1];
		section.querySelectorAll('input, select').forEach((el) => {
			if (el.type === 'radio') return;
			clearError(el);
			const v = el.type === 'checkbox' ? el.checked : valueOf(el);
			if (el.required && !v) return problems.push([el, 'This is required.']);
			if (el.id === 'email' && v && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v)) problems.push([el, 'Enter a valid email address.']);
			if (el.id === 'phone' && v && !/^\+?[\d\s()-]{7,}$/.test(v)) problems.push([el, 'Enter a phone number with digits only.']);
			if (el.id === 'gpa' && v && (Number(v) < 0 || Number(v) > 4)) problems.push([el, 'GPA must be between 0 and 4.']);
		});
		const levels = section.querySelectorAll('input[name=level]');
		if (levels.length) {
			const first = levels[0];
			clearError(first);
			if (![...levels].some((r) => r.checked)) problems.push([first, 'Choose a program level.']);
		}
		problems.forEach(([el, msg]) => fieldError(el, msg));
		if (problems.length) {
			summary.hidden = false;
			summary.textContent = `Please fix ${problems.length} ${problems.length === 1 ? 'field' : 'fields'} before continuing.`;
		}
		return problems.length === 0;
	};

	const renderReview = () => {
		const data = new FormData(form);
		const rows = [
			['Name', `${data.get('first_name')} ${data.get('last_name')}`],
			['Email', data.get('email')],
			['Phone', data.get('phone')],
			['Country of residence', valueOf(document.getElementById('country'))],
			['High school', data.get('school')],
			['Graduation year', data.get('grad_year')],
			['Intended major', valueOf(document.getElementById('major'))],
			['Intake', valueOf(document.getElementById('intake'))],
		];
		document.getElementById('review').innerHTML = rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${(v || '—').replace(/</g, '&lt;')}</dd></div>`).join('');
	};

	// Simulate a slow, delayed render of step content, like many real sites.
	next.addEventListener('click', () => {
		if (!validate(step)) return;
		next.disabled = true;
		setTimeout(() => {
			next.disabled = false;
			show(step + 1);
		}, 350);
	});
	back.addEventListener('click', () => show(step - 1));

	form.addEventListener('submit', async (event) => {
		event.preventDefault();
		if (!validate(3)) return;
		submit.disabled = true;
		submit.textContent = 'Submitting…';
		const data = Object.fromEntries(new FormData(form));
		data.major = valueOf(document.getElementById('major'));
		data.intake = valueOf(document.getElementById('intake'));
		data.country = valueOf(document.getElementById('country'));
		data.declaration = document.getElementById('declaration').checked;
		try {
			const response = await fetch('/api/college/applications', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(data) });
			const body = await response.json();
			if (!response.ok) throw new Error((body.fields || []).join(', ') || 'Submission failed');
			form.hidden = true;
			document.querySelector('.stepper').hidden = true;
			document.getElementById('reference').textContent = body.reference;
			document.getElementById('receipt').hidden = false;
			document.title = 'Application received · Halden College (demo)';
		} catch (error) {
			summary.hidden = false;
			summary.textContent = `We couldn't submit your application: ${error.message}`;
			submit.disabled = false;
			submit.textContent = 'Submit application';
		}
	});
	show(1);
})();
