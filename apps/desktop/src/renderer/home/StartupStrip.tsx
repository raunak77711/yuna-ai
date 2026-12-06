// Startup progress for the whole stack: Docker -> Yuna's services -> Ollama -> agent -> local model, and the Yuna browser. Shown at the top of
// the home window until everything is ready; a stage that needs the owner says why and offers the one useful action.
import { AlertTriangle, Check, Loader2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { type StartupStage, yuna } from './service';

export function StartupStrip({ openSettings }: { openSettings: (tab: string) => void }) {
	const [stages, setStages] = useState<StartupStage[]>([]);
	const [busy, setBusy] = useState(false);
	useEffect(() => {
		void yuna.startup().then(setStages);
		return yuna.on.startup(setStages);
	}, []);
	if (!stages.length || stages.every((stage) => stage.state === 'ready')) return null;
	const blocking = stages.find((stage) => stage.state === 'error' || stage.state === 'action');
	const current = blocking ?? stages.find((stage) => stage.state === 'starting') ?? stages.find((stage) => stage.state !== 'ready');
	const act = async () => {
		if (!blocking) return;
		setBusy(true);
		if (blocking.action === 'install_ollama') await yuna.install('ollama');
		else if (blocking.action === 'install_docker') await yuna.install('docker');
		else if (blocking.action === 'build_services') await yuna.install('services'); // progress arrives as stage updates
		else if (blocking.action === 'install_browser') await yuna.install('browser');
		else if (blocking.action === 'download_model' || blocking.action === 'choose_model') openSettings('ai');
		else await yuna.retryStartup();
		setBusy(false);
	};
	const actionLabel = {
		install_ollama: 'Install Ollama',
		install_docker: 'Get Docker Desktop',
		download_model: 'Choose & download',
		choose_model: 'Choose a model',
		retry: 'Retry',
		build_services: 'Set up',
		install_browser: 'Get Chrome',
	} as const;
	return (
		<div className={`startup-strip ${blocking ? 'is-blocked' : ''}`} role="status" aria-live="polite">
			<ol className="startup-steps" aria-label="Starting Yuna">
				{stages.map((stage) => (
					<li key={stage.id} className={`startup-step is-${stage.state}`} title={stage.message}>
						{stage.state === 'ready' ? <Check size={13} aria-hidden="true" /> : stage.state === 'starting' ? <Loader2 size={13} className="h-spin" aria-hidden="true" /> : stage.state === 'error' || stage.state === 'action' ? <AlertTriangle size={13} aria-hidden="true" /> : <span className="startup-dot" aria-hidden="true" />}
						{stage.label}
					</li>
				))}
			</ol>
			{current && <p className="startup-message">{current.message || `Waiting for ${current.label}…`}</p>}
			{blocking?.action && (
				<button className="h-btn is-small" onClick={act} disabled={busy}>
					{busy ? <Loader2 size={13} className="h-spin" aria-hidden="true" /> : null} {actionLabel[blocking.action]}
				</button>
			)}
		</div>
	);
}
