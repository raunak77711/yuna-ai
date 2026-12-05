# Phase 1: local models and one-step startup

Status: proposed, 2026-12-05. First of the nine phases in the "local-first Jarvis" brief. Later phases (voice states,
tiny UI, reading, writing, reminders, shopping, file guard rails, packaging) get their own designs.

## Why

Yuna should work entirely on this PC by default. Today Gemini is her brain: planning, open answers, rewriting,
corrections, screen location and Live voice all need it, and without a key she only understands fixed phrases. The
owner wants a local model as the default reasoning engine, Gemini as an explicit opt-in, and no manual steps to start
anything: install once, optionally "Start with Windows", then just talk.

## Decided by the owner

- Ollama is the local runtime. It runs natively on Windows (RTX 4060, 8 GB), never in Docker.
- The agent stays in Docker for now and reaches Ollama at `http://host.docker.internal:11434`.
- The desktop app ensures Docker Desktop is running, starts the compose services, ensures Ollama is running, loads the
  model, and waits for health, all without visible windows and without duplicates.
- Clear startup states and useful error messages in the UI.
- Optional Start with Windows.
- Gemini is optional, off by default, and never a silent fallback.
- English speech and responses for now (English Whisper models stay).
- Vision is for screenshots / UI understanding only. No video or camera processing.
- Memory stays local; sensitive profile data stays encrypted.
- The existing permission gate, approvals, task cancellation and fixed Windows action registry are kept unchanged.

## Owner's clarification on approval (2026-12-05)

- In Local only, Ollama handles all of: planning and task decomposition, general Q&A, rewriting, form corrections and
  validation suggestions, understanding intent, finding elements on screen, and choosing which safe tool to use.
  Gemini is used for none of these.
- Screen understanding uses, in order: the browser DOM, Windows UI Automation, OCR (local, Windows' built-in
  `Windows.Media.Ocr` through yuna-winhost), then the local vision model. Screenshots and page content go to Gemini
  only with explicit approval of that specific transfer.
- Approved: installing Ollama with winget for implementation and testing. Model weights are never downloaded without
  the owner starting it; the owner is shown the choices and presses Download.

## Goals

1. A local model handles everything Gemini handles today except Live voice and audio transcription: planning,
   answers, rewriting, form corrections, and screen location.
2. Provider modes: **Local only** (default; no AI request leaves the PC) and **Hybrid** (Gemini allowed only for the
   roles the owner switched on).
3. Every reply says which provider and model produced it ("Local · qwen3:8b" / "Gemini").
4. Settings show: GPU and free VRAM, installed models, loaded models, a model per role, download with progress (only
   when the owner presses Download), unload.
5. Starting Yuna starts everything she needs; quitting stops what she started and nothing else.

## Non-goals (this phase)

- Local TTS models (Windows voices stay), embeddings-based memory retrieval (role is configured, not wired),
  multilingual speech, removing Docker, an installer. These are later phases.
- Gemini Live stays available only in Hybrid, as its own opt-in role; no local equivalent of Live this phase.

## Anti-goals (failure even if it "works")

- Any request going to Gemini in Local-only mode, or Gemini answering because the local model failed.
- Downloading model weights without the owner pressing Download.
- Killing an Ollama, Docker Desktop or container the owner started themselves.
- A console window flashing up, or a second Ollama / compose process.
- Any change that lets a model reach the browser or Windows except through the existing controller, gate and registry.

## Approaches considered

| | Trade-off | Verdict |
|---|---|---|
| **Ollama, started by the desktop app** | Model pull/list/load/unload API, GPU offload decided for us, swaps models within 8 GB. Separate install. | **Chosen by the owner.** |
| llama.cpp `llama-server` bundled | Full control, nothing to install, but Yuna would own a downloader, model swapping and CUDA builds. | Rejected: more code for the same result. |
| LM Studio | Already partly installed but its daemon won't start here; closed source; harder to control. | Rejected. |

## Design

### Agent (Docker, Python)

- **`llm.py`: one interface, two providers.** `Brain` exposes the calls the agent makes today: `plan`, `answer`,
  `rewrite`, `resolve_correction`, `locate`. `OllamaProvider` implements them over Ollama's HTTP API (`/api/chat`
  with `format` = the same Pydantic JSON schema already used for Gemini; images as base64 for `locate`). The existing
  `Gemini` class is the second provider, unchanged. Callers (`assistant.py`, `controller.py`, `app.py`) switch from
  `self.gemini.x` to `self.brain.x`; their behaviour and the prompts' "page text is untrusted data" framing stay.
- **Roles.** `main` (plan, answer, rewrite), `fast` (form corrections, short classifications), `vision` (locate),
  `embedding` (configured only, used by the memory phase). Each role has a model name.
- **Routing.** `Brain` picks the provider per role from the mode: Local only → always Ollama; Hybrid → Gemini only for
  roles the owner enabled for Gemini. If the chosen provider fails, the call fails and Yuna says so ("The local model
  isn't ready", "That took too long"). There is no cross-provider fallback anywhere.
- **Cloud consent in Hybrid.** Switching a role to Gemini is itself the consent for that role, shown with a plain
  disclosure. Two calls carry private content and ask each time even then: `locate` (sends a screenshot) and
  `answer` when it includes page text. The question uses the existing question/approval path, so "no" or silence
  sends nothing.
- **Gemini-only features in Local mode.** Live voice, Gemini transcription and Nepali music-name respelling are off;
  local Whisper and Windows voices are used. The router's capability list and the home page's status tags say so.
- **Provenance.** Each plan/answer result records `{provider, model, ms}`; the assistant event carries it, and the
  capsule and Activity show it.
- **Config.** Env defaults (`YUNA_AI_MODE=local`, `OLLAMA_URL=http://host.docker.internal:11434`,
  `YUNA_MODEL_MAIN/FAST/VISION/EMBEDDING`, `OLLAMA_TIMEOUT_SECONDS`), overridden at runtime by settings saved in the
  agent's existing SQLite store, so changing a model or the mode needs no restart.
- **Endpoints** (token-protected like the rest): `GET /ai/status` (mode, roles, provider readiness), `GET /ai/models`
  (installed + loaded, proxied from Ollama), `PUT /ai/config`, `POST /ai/models/pull` (streams progress; only called
  from the Download button), `POST /ai/models/unload`, `DELETE /ai/models/{name}` (asks for confirmation in the UI).
- **Doctor/health** report `mode: local`, the Ollama connection and per-role readiness instead of `mode: gemini`.

### Desktop app (Electron main process)

- **`supervisor.ts`: a single startup sequence**, run once per app start (single-flight promise; a second call joins
  the first). Stages, each with state `waiting | starting | ready | error` and a human message:
  1. **Docker:** `docker info` (hidden). If it fails and Docker Desktop is installed, launch `Docker Desktop.exe`
     (hidden/minimised) and poll `docker info` up to a configurable timeout (default 180 s). Not installed → error
     with the download link.
  2. **Yuna services:** `docker compose -p yuna ps`; if any service is not healthy, `docker compose up -d --wait`
     with the repo's compose file (no `--build`; building stays `scripts/deploy.ps1`'s job). Records whether Yuna
     started them.
  3. **Ollama:** `GET 127.0.0.1:11434/api/version`. If down, find `ollama.exe` (`%LOCALAPPDATA%\Programs\Ollama`,
     then PATH) and spawn `ollama serve` with `windowsHide`, loopback-only bind, flash attention and a q8_0 KV cache,
     keeping the child's PID. (The managed Chrome's loopback-only DevTools port is already reached from the
     container this way; if Ollama on loopback turns out unreachable, bind it to Docker's host-only interface, never
     to all interfaces.) Not installed → error with an **Install Ollama** button (runs `winget install
     Ollama.Ollama` only when pressed). An Ollama already running is reused and never stopped.
  4. **Model:** check the `main` model is installed; missing → "Download qwen…(size)" prompt, never automatic. Present →
     warm-load it (`keep_alive`) and report ready.
  5. **Agent:** the existing agent connection, now also waiting on `/ai/status`.
- **No duplicates.** Besides single-flight, an existing Ollama API or healthy compose project is always detected and
  reused before anything is spawned, and Electron's single-instance lock (checked) keeps one Yuna.
- **Status in the UI.** Main process broadcasts the stage list over the existing IPC; the home window shows a startup
  strip (and the reason + a Retry button on error); the capsule shows a small "starting…" state and then the provider
  label.
- **Shutdown.** On quit: stop the Ollama child Yuna spawned (that PID only), and `docker compose stop` only if Yuna
  started the services. Docker Desktop is left running (it may serve the owner's other containers). Memory and data are
  in the `yuna-data` volume and survive.
- **Start with Windows.** The existing *Launch at login* setting (`--hidden`) is reused; the supervisor runs on every
  start, so login-start brings up the whole stack. To be verified for the dev (`electron .`) launch path.
- **Settings → AI models tab** (replaces the disabled "other providers" control): mode switch with the cloud
  disclosure, per-role model pickers from installed models, GPU name and free VRAM (from `nvidia-smi` on the host),
  loaded models with VRAM and an Unload button, Download by name with size and progress, per-role Gemini switches in
  Hybrid.

### Default models (to be measured, not assumed)

The defaults are picked during implementation from what Ollama currently offers, measured on this machine (VRAM, load
time, plan latency, JSON-schema compliance on the existing planner prompts), and recorded in `docs/validation.md`.
Starting candidates: an 8B-class instruct model at Q4 for `main` (~5 GB), a 2–4B model for `fast`, a 7B-class
vision-language model for `vision` (loaded on demand; Ollama swaps it with `main`, since both don't fit in ~6.7 GB
free), and a small embedding model. Nothing is described as tested until it has been.

## Testing

- Agent unit tests with a fake Ollama (httpx mock transport): structured plan parsing, timeout → honest failure,
  Local-only never touches the Gemini client (asserted), Hybrid uses Gemini only for enabled roles, consent question
  before screenshot/page-text calls.
- Desktop unit tests (`node --test`) for the supervisor with injected process/HTTP fakes: reuse of a running Ollama,
  no second spawn under concurrent calls, Docker-not-installed / timeout errors, shutdown stops only what was started.
- Existing 85 agent tests, 12 desktop tests and the typecheck stay green.
- Live on this PC: install Ollama, download the chosen models, cold start from nothing (Docker Desktop closed), quit,
  start again with everything already running; record timings and VRAM.

## Left to the builder

Exact Ollama flags and environment, timeouts and polling intervals, the precise IPC message shapes, how the strip
looks (following `docs/design.md`), and which existing settings tab hosts the AI controls if a new tab doesn't fit.
