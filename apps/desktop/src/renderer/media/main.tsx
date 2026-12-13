// The camera, picture-preview and "watching" windows (one page, chosen by ?view=). Every control is a large labelled
// button and every change is announced, so it works with a screen reader and by voice as well as by mouse.
import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { createRoot } from 'react-dom/client';
import '../styles/tokens.css';
import '../styles/media.css';

const yuna = (window as any).yuna;
const view = new URLSearchParams(location.search).get('view') ?? 'preview';

const toPng = (canvas: HTMLCanvasElement) =>
	new Promise<ArrayBuffer>((done, fail) => canvas.toBlob((blob) => (blob ? void blob.arrayBuffer().then(done) : fail(new Error('no picture'))), 'image/png'));

function cameraProblem(error: unknown): string {
	const name = (error as DOMException)?.name;
	if (name === 'NotAllowedError') return 'The camera is blocked. Allow it in Windows Settings → Privacy → Camera.';
	if (name === 'NotFoundError') return "I couldn't find a camera on this computer.";
	if (name === 'NotReadableError') return 'Another app is using the camera.';
	return "I couldn't start the camera.";
}

function Camera() {
	const video = useRef<HTMLVideoElement>(null);
	const canvas = useRef<HTMLCanvasElement>(null);
	const stream = useRef<MediaStream | null>(null);
	const [cameras, setCameras] = useState<MediaDeviceInfo[]>([]);
	const [chosen, setChosen] = useState('');
	const [taken, setTaken] = useState(false);
	const hasPhoto = useRef(false);
	const [note, setNote] = useState('Starting the camera…');

	const stop = () => stream.current?.getTracks().forEach((track) => track.stop());

	async function start(deviceId = ''): Promise<void> {
		stop();
		stream.current = await navigator.mediaDevices.getUserMedia({ video: deviceId ? { deviceId: { exact: deviceId } } : true, audio: false });
		const element = video.current!;
		element.srcObject = stream.current;
		await element.play();
		setCameras((await navigator.mediaDevices.enumerateDevices()).filter((device) => device.kind === 'videoinput'));
		setChosen(stream.current.getVideoTracks()[0]?.getSettings().deviceId ?? '');
		retake();
		setNote('The camera is on. Say “take the photo”, or press Take photo.');
	}

	function capture(): void {
		const element = video.current!;
		if (!element.videoWidth) throw new Error('not ready');
		canvas.current!.width = element.videoWidth;
		canvas.current!.height = element.videoHeight;
		canvas.current!.getContext('2d')!.drawImage(element, 0, 0);
		hasPhoto.current = true;
		setTaken(true);
		setNote('Photo taken, not saved yet. Say “save it” or “retake”.');
	}

	function retake(): void {
		hasPhoto.current = false;
		setTaken(false);
		setNote('Ready. Say “take the photo”.');
	}

	async function save(choose: boolean): Promise<void> {
		if (!hasPhoto.current) throw new Error('There is no photo to save yet.');
		const result = await yuna.mediaSave(await toPng(canvas.current!), choose);
		if (result?.path) setNote(`Saved to ${result.path}`);
		else if (result?.error) throw new Error(result.error);
	}

	useEffect(() => {
		const off = yuna.on.media(async (message: { type: string; id: number; action: string }) => {
			if (message.type !== 'do') return;
			try {
				if (message.action === 'start') await start();
				else if (message.action === 'capture') capture();
				else if (message.action === 'retake') retake();
				else if (message.action === 'save') await save(false);
				yuna.mediaReply(message.id, true);
			} catch (error) {
				const text = message.action === 'start' ? cameraProblem(error) : (error as Error).message;
				setNote(text);
				yuna.mediaReply(message.id, false, text);
			}
		});
		yuna.mediaReady();
		return () => {
			off();
			stop(); // the camera light goes out with the window
		};
	}, []);

	return (
		<main className="camera">
			<p className="live" role="status">
				<span className="dot" aria-hidden="true" /> Camera on. {note}
			</p>
			<div className="frame">
				<video ref={video} muted playsInline aria-label="Live camera picture" hidden={taken} />
				<canvas ref={canvas} aria-label="The photo you took" hidden={!taken} />
			</div>
			{cameras.length > 1 && (
				<label className="pick">
					Camera
					<select value={chosen} onChange={(event) => void start(event.target.value).catch((error) => setNote(cameraProblem(error)))}>
						{cameras.map((camera, index) => (
							<option key={camera.deviceId} value={camera.deviceId}>
								{camera.label || `Camera ${index + 1}`}
							</option>
						))}
					</select>
				</label>
			)}
			<div className="buttons">
				{taken ? (
					<>
						<button className="primary" onClick={() => void save(false).catch((error) => setNote(error.message))}>Save</button>
						<button onClick={() => void save(true).catch((error) => setNote(error.message))}>Save as…</button>
						<button onClick={retake}>Retake</button>
					</>
				) : (
					<button className="primary" onClick={() => capture()}>Take photo</button>
				)}
				<button className="off" onClick={() => yuna.mediaButton('close')}>Turn camera off</button>
			</div>
		</main>
	);
}

type Box = { x: number; y: number; w: number; h: number };

function Preview() {
	const image = useRef<HTMLImageElement>(null);
	const from = useRef<{ x: number; y: number } | null>(null);
	const [picture, setPicture] = useState<{ src: string; path: string } | null>(null);
	const [box, setBox] = useState<Box | null>(null);
	const [note, setNote] = useState('');

	useEffect(() => {
		const off = yuna.on.media((message: { type: string; src: string; path: string }) => {
			if (message.type !== 'picture') return;
			setPicture({ src: message.src, path: message.path });
			setBox(null);
			setNote(`Saved to ${message.path}. Drag over the picture to keep only a part.`);
		});
		yuna.mediaReady();
		return off;
	}, []);

	const at = (event: ReactPointerEvent) => {
		const rect = image.current!.getBoundingClientRect();
		return { x: Math.min(rect.width, Math.max(0, event.clientX - rect.left)), y: Math.min(rect.height, Math.max(0, event.clientY - rect.top)) };
	};

	async function save(choose: boolean): Promise<void> {
		const element = image.current!;
		const scale = element.naturalWidth / element.clientWidth;
		const part = box && box.w > 4 && box.h > 4 ? box : { x: 0, y: 0, w: element.clientWidth, h: element.clientHeight };
		const canvas = document.createElement('canvas');
		canvas.width = Math.round(part.w * scale);
		canvas.height = Math.round(part.h * scale);
		canvas.getContext('2d')!.drawImage(element, part.x * scale, part.y * scale, part.w * scale, part.h * scale, 0, 0, canvas.width, canvas.height);
		const result = await yuna.mediaSave(await toPng(canvas), choose);
		if (result?.path) setNote(`Saved to ${result.path}`);
		else if (result?.error) setNote(result.error);
	}

	const cropped = !!box && box.w > 4 && box.h > 4;
	return (
		<main className="preview">
			<p className="live" role="status">{note}</p>
			<div className="frame">
				{picture && (
					<div
						className="crop"
						onPointerDown={(event) => {
							event.currentTarget.setPointerCapture(event.pointerId);
							from.current = at(event);
							setBox(null);
						}}
						onPointerMove={(event) => {
							if (!from.current) return;
							const to = at(event);
							setBox({ x: Math.min(from.current.x, to.x), y: Math.min(from.current.y, to.y), w: Math.abs(to.x - from.current.x), h: Math.abs(to.y - from.current.y) });
						}}
						onPointerUp={() => (from.current = null)}
					>
						<img ref={image} src={picture.src} alt="The picture that was just taken" draggable={false} />
						{box && <div className="selection" style={{ left: box.x, top: box.y, width: box.w, height: box.h }} />}
					</div>
				)}
			</div>
			<div className="buttons">
				{cropped && <button className="primary" onClick={() => void save(false)}>Save crop</button>}
				<button onClick={() => void save(true)}>Save as…</button>
				<button onClick={() => yuna.mediaButton('folder')}>Show in folder</button>
				<button onClick={() => yuna.mediaButton('close')}>Close</button>
			</div>
		</main>
	);
}

function Share() {
	const [share, setShare] = useState<{ state: string; label: string }>({ state: 'on', label: '' });
	useEffect(() => {
		const off = yuna.on.media((message: { type: string; state: string; label: string }) => {
			if (message.type === 'share') setShare({ state: message.state, label: message.label });
		});
		yuna.mediaReady();
		return off;
	}, []);
	const paused = share.state === 'paused';
	return (
		<main className={`share${paused ? ' paused' : ''}`}>
			<span className="dot" aria-hidden="true" />
			<p role="status">
				<strong>{paused ? 'Paused' : 'Yuna is watching'}</strong> {share.label}
			</p>
			<button onClick={() => yuna.mediaButton(paused ? 'resume' : 'pause')}>{paused ? 'Resume' : 'Pause'}</button>
			<button className="off" onClick={() => yuna.mediaButton('stop')}>Stop</button>
		</main>
	);
}

createRoot(document.getElementById('root')!).render(view === 'camera' ? <Camera /> : view === 'share' ? <Share /> : <Preview />);
