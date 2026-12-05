# Progress log

## 2026-12-05

**Built.**
- Docker production stack (agent, stt, fixtures), with `deploy.ps1`, `doctor.ps1`, `setup.ps1` and `start-browser.ps1`.
- Agent: controller, permission gate, CDP browser, matcher, local intents, encrypted store, Gemini and Live bridge (untested).
- Electron shell: capsule, overlay, settings, preview/screenshots, audio manager, wake and Whisper paths.
- Fixtures: college, volunteer and shop.
- Brand assets from the supplied logo.

**Fixed after live testing today.**
- **A hidden browser tab hung the task.** A trusted click on a page Chrome isn't drawing never completes, and the controller retried "Next" until the step limit. Now Yuna checks visibility first, says so, waits (still stoppable) and resumes. The mouse is always released, even after a failed press. The browser is launched with `--disable-backgrounding-occluded-windows`. Two tests were added.
- **STT latency.** A separate tiny.en wake model, a 10 s encoder window, and transcription moved off the event loop. Wake checks went from 3–5 s to about 0.6 s; commands from 2.4–2.7 s to 1.1–1.9 s.
- **Wake pattern** now accepts Whisper merges ("Hey Yayuna", "Ayayuna"). Test added.
- **E2E driver** missed back-to-back questions and waited 10 s. Fixed; volunteer now runs in 3.55 s.
- **Shell diagnostics.** Added `%APPDATA%\Yuna\yuna.log` (lifecycle and geometry only) and logging of rejected events.
- **Capture toggle.** New setting "Hide Yuna from screenshots and recordings" (default on), so a demo can be recorded.

**Docs.** README, PLAN, architecture, design (with the research notes), validation, troubleshooting, demo script and third-party notices.

## 2026-12-05 (later): Gemini integrated

- Read `GEMINI_API_KEY` and `GEMINI_API_KEY_1.._9` (you added `_1` and `_2`), with rotation on 429/401/403.
- Measured model choice: reasoning `gemini-3.5-flash-lite` with MINIMAL thinking, Live `gemini-3.8-live`, vision = reasoning. Every call is bounded.
- Live: relays Yuna's questions, approvals and results to the voice; cleans transcript markup; releases the barge-in hold when Live acts. Fixed the tool-schema bug that stopped Live from starting at all.
- Tests: 30 agent tests. New e2e: `drive.py gemini` and `tests/e2e/live_voice.py`, both pass against the real API.
- Approvals and stops are now logged with their source (agent and shell).
- Added a `ui-preview` Docker service: http://localhost:8089.

## Still open

- [ ] Gemini Live with a real microphone: barge-in while Yuna speaks, session resumption, `go_away`.
- [ ] Decide whether the spoken approval must read every value (Live currently summarises; the card shows all).
- [ ] Try a real microphone in local mode too: wake phrase, VAD calibration.
- [ ] Walk through the demo script live (Ctrl+Space now); record the labelled fallback video.
- [ ] Multi-monitor and mixed-DPI overlay check.
- [ ] `npm run package` (unsigned) and a fresh-machine install test.
- [ ] Optional: a "listening" variant of the tray icon.
- [ ] Nepali/Hindi would need multilingual Whisper models (`base`/`small` rather than `.en`).

## 2026-12-05 — Assistant layer, multilingual voice, night UI

Done (details and measurements in docs/validation.md#assistant-layer-2026-12-05):
- [x] `yuna-winhost` (.NET 10): apps, windows, volume, media sessions, files, typing/paste, selection, UI Automation; typed commands only.
- [x] Agent assistant: local router (EN/NE/romanized/mixed), Gemini planner, desktop bridge with allowlist + timeouts, lanes, Stop/रोक cancels everything.
- [x] YouTube music in the Yuna browser (Spotify dropped at the user's request), verified playback, "not that one", "that song", Nepali name respelling.
- [x] Nexus APIs: Open-Meteo, Currency-api, Frankfurter, Wikipedia (docs in services/agent/yuna_agent/nexus.py).
- [x] Ctrl+Space tap/hold, push-to-talk dictation, hybrid transcription, opt-in memory, tray Hide/Cancel/Mute, voice-only mode.
- [x] Night UI from the references; new character logo (old assets in assets/brand/previous).
- [x] Fixed: microphone pipeline blocked by CSP since phase 1.

Next:
- [ ] Re-test Gemini Live conversation, barge-in and "Hey Yuna" with a real voice now that the mic works.
- [ ] Real-person Ctrl+Space use; dictation into VS Code, Teams/WhatsApp, a terminal.
- [ ] Proper Nepali ASR evaluation set (real speakers, WER/CER).
- [ ] Package with the helper and test on a fresh machine.

## 2026-12-05 — Home window and unified settings (frontend redesign)

Done:
- [x] New home window (`renderer/home`, React + Motion + Lucide) replaces the old settings window and is what `npm start` opens: hero with a real-state voice field, Preview/Live demo, capabilities with honest status tags, shortcut keyboard (real Ctrl+Space activation, separate Stop/Mute/Hide/Quit), conversation, privacy (accurate local vs Gemini split), and live activity sharing state with the capsule.
- [x] Settings as a searchable sheet with 11 tabs; every control is wired to a real setting or endpoint, or disabled with the reason.
- [x] Shell: the capsule reports its state (and voice levels, only while the home window is visible) to main, which mirrors them to the home window; new IPC for talk/hide/cancel/mute/quit, log tail (key-shaped text redacted) and app info.
- [x] New enforced permission switches: desktop automation, file access, screen access (refused in the shell, with a spoken reason). Launch at login, start minimized, capsule size, speaker output device.
- [x] Capsule: smaller footprint, champagne/silver thinking colours, a collapse button on the voice stage, hidden behind the palette card.
- [x] Tested in the real Electron app over CDP (every section and settings tab, no console errors); typecheck, 12 desktop tests, 85 agent tests, deploy.ps1.

Not done / not verified:
- [ ] Light theme, high contrast and a narrow window: built but only spot-checked.
- [ ] Voice levels in the home window with a real voice over a long session (state mirroring was seen working during real use).
- [ ] In-app API key entry, usage, other AI providers, per-app permissions, workflow rename, changing the wake phrase: shown disabled.

## 2026-12-05 — Local-first models and automatic startup (Phase 1)

Done (details in docs/validation.md#local-models-and-automatic-startup-2026-12-05):
- [x] Ollama provider and a `Brain` that routes each job to the local model or (Hybrid, per job) Gemini, with no cloud fallback.
- [x] Per-transfer consent before any screenshot or page text goes to Gemini (card or spoken yes/no, 60 s, Stop denies).
- [x] Screen finding: DOM, then Windows OCR, then the local vision model.
- [x] Startup supervisor in the desktop app: Docker Desktop, the agent and speech containers, Ollama, the model, with visible stages; stops only what it started.
- [x] Settings → AI: mode, Ollama and GPU status, model choice per job, downloads you start, unload and remove.
- [x] Fixed: quitting Yuna took ~27 s.

Next:
- [ ] Download a model (Settings → AI) and measure load time, VRAM, planning latency and JSON compliance; then set defaults.
- [ ] Try the consent card and *Launch on startup* by hand.
- [ ] Phases 2–9 of the local-first brief, each with its own design.
