# Yuna AI

**Your intention is the interface.** Yuna is a voice-first, multilingual (English, नेपाली and both mixed) assistant for Windows 11. She opens and switches apps, plays music on YouTube, changes the volume, finds and opens your files, types or tidies text into whatever app you're in, answers weather, currency and encyclopedia questions, and fills web forms. You say what you want ("fill this form using my profile"), Yuna does it in a browser you can watch, asks only what it can't know, takes spoken corrections mid-task ("Computer Science. Actually, choose the spring intake."), shows you exactly what will be sent, submits only after you approve, and confirms the result from the page itself.

> **Status (2026-12-05, assistant layer):** Ctrl+Space (tap: show/hide, hold: push-to-talk), the native Windows helper, YouTube music, Nepali and mixed commands, dictation and the new night UI are working and were tested end to end on this machine, including a real speaker-to-microphone loop. What is and isn't verified: [docs/validation.md](docs/validation.md#assistant-layer-2026-12-05).
>
> **Earlier status (2026-12-05): Gemini connected.** Gemini Live (`gemini-3.8-live`) is the voice, and `gemini-3.5-flash-lite` handles corrections, open questions and screen location. Both were verified end to end against the real API, using synthesized speech; **a real microphone hasn't been tried yet.** See [docs/validation.md](docs/validation.md). Without a key, Yuna falls back to local mode (Whisper plus a local router and form matcher). In local mode it can still fill, correct, approve, submit, stop and verify, and it says plainly what needs Gemini.

## What's in here

| Part | Where | Runs as |
|---|---|---|
| Desktop shell: home window (introduction, live activity, all settings), floating capsule, overlay ring, tray, Ctrl+Space | [apps/desktop](apps/desktop) | Electron app on the host |
| Windows helper: apps, windows, volume, media keys, files, typing, UI Automation (typed commands only, no shell) | [apps/desktop/native/winhost](apps/desktop/native/winhost) | `yuna-winhost.exe`, started by the shell |
| Agent: assistant router (local fast path + Gemini planner), task controller, permission gate, browser control, YouTube, Nexus APIs, profile and memory store, Gemini bridge | [services/agent](services/agent) | Docker (`agent`, 127.0.0.1:8765) |
| Local speech recognition: faster-whisper, command + wake models | [services/stt](services/stt) | Docker (`stt`, internal only) |
| Demo sites (fictional college, volunteer form, test shop) | [services/fixtures](services/fixtures) | Docker (`fixtures`, 127.0.0.1:8088) |
| UI preview: the home page (offline) and every capsule state with mock data, viewable in any browser | [apps/desktop/Dockerfile.preview](apps/desktop/Dockerfile.preview) | Docker (`ui-preview`, http://localhost:8089) |
| Managed browser (separate Chrome profile) | [scripts/start-browser.ps1](scripts/start-browser.ps1) | Chrome on the host, CDP on 127.0.0.1:9333 |

Design and decisions: [PLAN.md](PLAN.md), [docs/architecture.md](docs/architecture.md), [docs/design.md](docs/design.md). If something breaks, see [docs/troubleshooting.md](docs/troubleshooting.md).

## Run it

Needs Windows 11, Docker Desktop, Node 22+ and Google Chrome (or Edge).

```powershell
# once: generate the local token and the profile encryption key into .env (never committed)
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1

# production: build and (re)start the stack; waits until healthy, then runs diagnostics
powershell -ExecutionPolicy Bypass -File scripts/deploy.ps1

# the browser Yuna works in (its own profile, never your personal one)
powershell -ExecutionPolicy Bypass -File scripts/start-browser.ps1

# the desktop shell
cd apps/desktop/native/winhost; dotnet build -c Release; cd ../..   # the Windows helper (.NET 10 SDK)
npm install
npx install-electron        # npm 11 blocks install scripts, so fetch Electron's binary explicitly
npm start
```

**Tap Ctrl+Space** to show or hide Yuna. **Hold Ctrl+Space**, speak, and let go for push-to-talk: with a text box focused, your words are typed there (fillers removed, never sent); otherwise they're a command. If another app owns Ctrl+Space, Yuna falls back to Ctrl+Alt+Space, then Ctrl+Shift+Space, and Settings shows which one is active. Note that while Yuna runs, Ctrl+Space no longer reaches other apps (for example code completion in VS Code); pick another shortcut in Settings → General if you need it. Ctrl+Y (Redo everywhere) is no longer used.

Try: "Play Pearls by Sade", "Volume अलि कम गर न", "Spotify खोल", "त्यो होइन, अर्को गीत", "Find my latest presentation", "आज Kathmandu को weather कस्तो छ?", or "Fill this form using my profile" on http://localhost:8088/college/apply. Say "Stop" or "रोक" to cancel anything. The tray has separate Hide, Cancel, Mute microphone and Quit.

### The home window

`npm start` opens Yuna's home: one page that introduces her, shows what she can do, and is also the control centre. Its sections are the hero (with a **Talk to Yuna** button that summons the real assistant), *From words to actions* (a scroll-driven **Preview**, clearly labelled as an illustration, and a **Live** mode that sends a real command to the agent), capabilities, the shortcut keyboard with separate Stop, Mute, Hide and Quit, the conversation and privacy sections, and **Activity** (*Yuna, right now*: the same live state, voice levels and pending questions as the floating capsule).

Settings are a sheet inside the home window (the gear in the top bar, or Ctrl+F once it's open to search every setting): General, Voice & audio, AI & providers, Permissions, Profile, Memory, Workflows, Activity, Appearance & access, Diagnostics, About. Controls that aren't implemented yet are shown disabled, with the reason. API keys never reach this window: the AI tab shows only which key *variable* is in use.

- Closing the home window doesn't quit Yuna; she stays in the tray and Ctrl+Space keeps working. The tray's **Open Yuna**, **Settings…** and **Activity…** reopen it.
- Start without the home window: turn on *Start minimized* in Settings → General, or launch with `--hidden` (what *Launch on startup* uses). `--settings=memory` (or any tab) opens straight to that tab.
- Build only: `npm run build` (main + preload with esbuild, renderers with Vite into `dist/`), then `npx electron .`. `npm run package` makes an unsigned Windows build.
- The previous UI (old settings window, dev component page) is kept in `.backup-ui-2026-12-05/` and isn't built.

**Deploy after every change:** `scripts/deploy.ps1` rebuilds only what changed. A redeploy takes about 6–25 s. `scripts/doctor.ps1` re-runs diagnostics on its own.

### The website (web demo)

<https://raunak77711.github.io/yuna-ai/> is the home window built as a static site (`npm run build:pages` in `apps/desktop`, output `dist/pages`). `.github/workflows/deploy.yml` builds and deploys it on every push to `main` that touches the renderer or brand assets. It has no backend: no agent, Gemini, microphone, memory or computer control. The page says so in a "Web demo" banner, and every live control is disabled. The component gallery is at `/yuna-ai/preview.html`. The desktop build (`npm run build`) is unchanged and still uses relative paths for `file://`.

### Gemini

Put a key in `.env` as `GEMINI_API_KEY=…`, or several as `GEMINI_API_KEY_1`, `_2` and so on; the next key takes over on quota or auth errors. Then run `scripts/deploy.ps1`. At startup the agent lists the models each key can use, picks from a measured preference list (or the models you set in `.env`), and smoke-tests the reasoning model. Doctor shows which key variable and which models are in use. The key stays in the agent container: the desktop shell and renderers never see it.

## Tests

```powershell
docker compose --profile test run --rm --build agent-tests                          # 85 tests: assistant routing (EN/NE/mixed), desktop contract, stop/supersede, controller, Gemini
Get-Content tests/e2e/drive.py -Raw | docker compose exec -T agent python - college  # also: volunteer, stop, gemini
# Live voice: see docs/validation.md (tests/e2e/live_voice.py streams synthesized speech through Gemini Live)
cd apps/desktop; npm test; npm run typecheck                                        # geometry + desktop allowlist tests, types (12)
npm run screenshots                                                                 # every capsule state, light + dark
```

The end-to-end runs drive the real agent, the real managed Chrome and the demo sites over the same WebSocket protocol the shell uses. A fixture-side verifier then confirms what was actually received.

## Safety, briefly

- Yuna only acts on allowed sites (default: `localhost`, `127.0.0.1`), in its own browser profile. It never copies your personal Chrome profile or its cookies.
- Submitting, paying and consent checkboxes always need your approval. An approval covers exactly the values you were shown, on that page, and expires after 120 s. Page text can't approve anything.
- "Stop" cancels immediately, and nothing more is sent to the page after it.
- Profile values are encrypted at rest (AES-GCM). Saved workflows contain steps, never values or credentials.
- All ports bind to 127.0.0.1. The agent refuses any request that carries a web `Origin` and needs a local token, which only the shell holds.
- The demo sites are fictional. Nothing here submits a real application or order.
- Windows actions go through a typed allowlist twice (agent and shell, with per-command argument schemas). There is no "run a command" tool. Yuna never presses Enter after typing, never types into password fields, refuses to type over a large selection, and keeps her own pastes out of clipboard history (your clipboard is restored afterwards).
- Memory is opt-in: Yuna remembers only what you ask her to ("remember my favourite song…"), encrypted, listed and deletable in Settings → Memory.
