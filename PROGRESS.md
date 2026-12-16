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
- [x] Workflow rename and per-app permissions (2026-12-16, last entry).
- [x] In-app Gemini key entry (2026-12-16, last entry).
- [ ] Usage, other AI providers, changing the wake phrase: not built.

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

## 2026-12-06 — Roadmap phases 2–9 and final verification

Done (details in docs/validation.md, section "Roadmap phases 2–9 and final verification"):
- [x] Phase 2: mute, unmute, Stop and silence settings for the voice.
- [x] Phase 3: a tiny floating logo with Arise/Hide.
- [x] Phase 4: reading the browser page and documents (PDF, EPUB with size limits).
- [x] Phase 5: writing into other apps.
- [x] Phase 6: reminders.
- [x] Phase 7: Daraz shopping. Yuna clicks only the product you approved.
- [x] Phase 8: file and system guard rails.
  - Move, create folder and recycle, each confirmed and then verified.
  - Protected places are refused.
  - Folders move only within one drive.
  - Recycling never deletes for good without saying so.
  - Reading the clipboard asks first.
  - An "Actions Yuna took" audit view.
- [x] Phase 9: one-click Windows installer (NSIS).
  - First run without scripts: the token and key are generated into %APPDATA%\Yuna.
  - The services are built from the bundled stack and rebuilt after an update.
  - A startup stage for the managed browser.
  - Quit is bounded by a watchdog.
  - The uninstaller keeps your data unless you say otherwise.
- [x] Final checks:
  - 339 agent tests in Docker.
  - 63 desktop tests; typecheck and build are clean.
  - The installer was built, installed silently, ran, quit and uninstalled.
  - Local only showed no Google traffic.
  - Hybrid consent: declining and Stop both checked live.

Needs you:
- [ ] Download a model in Settings → AI. None was downloaded for you.
- [ ] Sign in to Daraz, Gmail and other sites in the managed browser before using them.
- [ ] Try the installer on a fresh machine, and click through the uninstall questions.

## 2026-12-12 — Operating websites, screen, camera and files by voice

Details and what was measured: docs/validation.md, section "Operating pages, screen, camera and files".

Done:
- [x] Websites open in the Yuna browser only (`open youtube` used to hand the address to the default browser).
- [x] Page operation: read the items in page order, follow-ups ("the second one"), open, go back, scroll, click and type by name, press keys, where am I, list buttons/links/headings. A generic DOM reader (`browser/pagemap.js`) with an accessibility-tree fallback; no per-site selectors.
- [x] Per-website permission: looking is free; click and type are asked once per site; upload is its own permission; send, post, buy, delete and upload ask every time. Listed and revocable in Settings → Permissions.
- [x] Sign-in hand-over: Yuna notices a sign-in wall, waits while you sign in yourself, then carries on. It never types a password.
- [x] Publishing: the text is read back, posted once after your yes, then checked. Changed text or page means no post.
- [x] Short-video feeds: keep scrolling, pause, resume, faster, slower, next, previous, stop.
- [x] Attaching a file: finds it, confirms the name, never submits. Key, password and `.env` files are refused.
- [x] Screen: describe, watch a window with an on-screen indicator, screenshots (screen, window, page, full page, crop) with a preview.
- [x] Camera: asks first, shows the picture, saves only when told.
- [x] Reading aloud now includes Word, PowerPoint and Excel.
- [x] Page and screen words are not sent to Gemini's voice; this PC reads them out.
- [x] `deploy.ps1` works from a terminal that reports the folder as `c:\...` (Docker refused to build there).

Not verified:
- [ ] Real websites (YouTube, Shorts, TikTok, LinkedIn). Everything browser-side ran on local test pages.
- [ ] A real microphone, a real webcam, and a person using Yuna without sight or hands.
- [ ] Gemini Live with the new tools and the local reading of private text.
- [ ] Any vision model (none is downloaded): "what does this picture show", clicking by sight.
- [ ] Screen description and watching on a real window through the running app (tested with a fake desktop).
- [ ] `npm run package`: the installer was not rebuilt.

Open limits:
- Local speech recognition is English only (`base.en`). Nepali and mixed commands are understood as text; by voice they need Gemini (Hybrid) or a multilingual Whisper model.
- Without a model, "what does this button do" and open questions about a page are not answered.
- Focus changes are reported when asked ("where am I"), not announced continuously.

## 2026-12-16: universal control, Spotify, offline voice, workflows

Resume here if interrupted. Commits are on `origin/main`; `git log --oneline 21e16ca^..` lists this session's.

Done (tests in `services/agent/tests/`, `apps/desktop/src/**/*.test.ts`; live checks in `tests/e2e/desktop/`):
- [x] **Recognition expects the owner's vocabulary** (`vocabulary.py`): open-question choices, the last song, installed apps, recent files. The demo form prompt is gone.
- [x] **Yuna never obeys her own voice** (`echo.py`): transcripts that repeat what she just said are dropped; the shell reports how much of a recording overlapped her speech.
- [x] **Seeing a window with its geometry** (`winhost` 2.1: `screen.grab`, guarded `mouse`, `hover`): a pointer action is refused if the window moved, resized, lost the front or is covered.
- [x] **Operate any window** (`operate.py`, `grounding.py`): OCR first, then vision, grounded click, change check, one bounded retry, never repeats a click that went through. Live: `tests/e2e/desktop/ground.py` clicked two painted buttons UI Automation can't see.
- [x] **Spotify**: wakes Spotify's accessibility tree (IAccessible2), uses the Songs filter, ranks by title and credited artist (covers and remixes lose), verifies with the Windows media session, hovers and clicks once if the control does nothing, reports sign-in pages and ads. Live: `tests/e2e/desktop/spotify.py` PASS on this PC (media session: *Blinding Lights*, The Weeknd, playing; 14 s).
- [x] **Offline voice**: Kokoro-82M in the speech service, played by the shell with sentence pre-fetch and Windows-voice fallback; Settings has voice, preview, speed, volume. See docs/voice-models.md for measurements and what was not done.
- [x] **Workflows for tool tasks** (`workflows.py`): "remember how you did that", "run X workflow with Y"; no credentials, no sending or typing, stops at the first unverified step.
- [x] Continuous conversation already exists (follow-up listening window, Settings → Voice; `followUpSeconds`). Not changed.

Not done / not verified (do not mark complete):
- [ ] No human has listened to the offline voice; Nepali offline speech is Hindi-leaning and weak. A Nepali Piper voice behind an Apache runtime (sherpa-onnx) is the next candidate.
- [ ] Real microphone: wake word, barge-in, echo cancellation with speakers, Nepali-English dictation, Gemini Live conversation. Needs a person.
- [x] Hardware-aware Whisper choice exists (`WHISPER_MODEL=auto`, `services/stt/hardware.py`): `small` on this laptop, the Nepali large model only with a 6 GB+ GPU (that path has not been run). Benchmarks on synthetic speech are in docs/voice-models.md; no real-speaker Nepali evaluation set exists.
- [ ] Cross-application plans (document → summary → email draft) rely on the existing planner and tools; no new orchestration was written and none was run live this session.
- [ ] Screenshot-based recovery was exercised on a custom-painted window and on Spotify, not on browsers or other apps.
- [ ] Installer: see the last entry below.


## 2026-12-16 (later): hardening, offline coverage, the final build

`git log --oneline 21e16ca^..` lists everything. Since the entry above:

- [x] **Offline commands** (no model, no internet; `docs/offline-commands.md`, guarded by `tests/test_docs_commands.py`): files by voice ("find my resume", "open my resume" looks for the file when no app has that name), the volume in every phrasing ("volume 50", "max volume", "turn the sound off", "volume up by 10", "too loud"), switching windows by name ("switch to Chrome", "alt tab"), the time and date from this computer's clock in the owner's time zone, "put on / listen to <song>".
- [x] **Immediate stop and pause** understand how people interrupt: "please stop", "okay, stop", "that's enough", "ruka", "please wait", "okay, continue" (`intents.py`; before, only a bare word at the start counted, so the rest went to a model).
- [x] **Safety fixes found by testing**: rewriting a selection longer than she could read no longer deletes the rest of it; Spotify's uninstaller and other repair/reset apps are never opened by a spoken name; a model name can't use `..` to reach another agent route; the offline weather, currency and Wikipedia calls say "I can't reach it" instead of "something went wrong", and words from a person or a web page can't change the request path; `open.uri` accepts only the VS Code links Yuna builds; the speak endpoint answers a malformed body with 400; Settings values from the file or IPC are checked.
- [x] **Packaging**: `hardware.py` (and `tts.py`) are staged with the speech service; `tests/test_packaging.py` fails if any local import of the service isn't shipped. Found by opening the built installer.
- [x] **Accessibility and UI**: the voice preview can be stopped and ends when Settings is left; reduced motion also stops the capsule sliding, unfolding and blurring in (CSS only, **not looked at in a running window**); the waveform follows her offline voice; the Settings page no longer polls the speech service every 4 s.
- [x] **Tests added** for the places that decide whether she acts: approval binding, posting/sending/buying as one checked click, who may open the WebSocket, wake word and push-to-talk, sign-in waiting, saved sign-ins, closing windows, YouTube "playing", finding and switching, browser choice, the agent route allowlist, local-model examples, the magnifier, keep-scrolling.

Final checks on this commit (details in docs/validation.md): agent 1142 passed, desktop 110 passed, `tsc --noEmit` clean, `npm audit --omit=dev` 0 vulnerabilities, no secrets or binaries in the session's diff.

Still not done (do not mark complete):
- [ ] A person has not listened to the offline voice, spoken to the wake word, barged in, or tried Nepali-English dictation on this build.
- [ ] Gemini Live, browser automation and cross-application plans were not run live in this stretch.
- [ ] Spotify with Premium, an ad, a signed-out client or an unavailable song: unit tests only.
- [ ] The installer is unsigned (Windows SmartScreen will warn) and was built, not installed and launched on a clean machine.
- [ ] `npm audit` (dev) reports 12 build-time issues (electron-builder's tooling); none ship in the app.

## 2026-12-16 (last): blocked apps, workflow names, the Docker test image

- [x] **Blocked apps** (Settings → Permissions): Yuna won't open, switch to, type or click in, or read an app on the list, and sees only its name, never its window title. Enforced in `yuna-winhost` 2.3 (`Blocked.cs`) on the real target of each request; the list travels outside the agent's arguments. Pictures of the whole screen are refused while a blocked app's window isn't minimised. A helper too old to enforce it does nothing.
- [x] **Gemini key in Settings → AI**: encrypted in the service, used without a restart, tried before `.env` keys, never returned, exported or logged. Checked at once in Hybrid; in Local only it waits, because that mode never contacts Google. Not tried with a real key.
- [x] **Workflow rename** in Settings. A name that would be misunderstood when spoken is refused with the reason.
- [x] **Fixed:** Settings → Workflows crashed once a "remember how you did that" workflow was saved. Asking for a workflow that doesn't exist ran the most recent one; now nothing runs and she lists what there is.
- [x] **Fixed:** `docker compose --profile test run --rm --build agent-tests` stopped at collection (four test files need repository files or numpy that the image lacked).

Not verified:
- [ ] Blocked apps through the running desktop app: checked against the helper on real windows and in the Settings page with a stand-in bridge, not end to end by voice.
- [ ] Blocking covers Windows actions. The spare Yuna browser and music played through it follow the website permissions instead.
- [ ] The installer was rebuilt with all of this (`npm run package`) and has the new helper and agent inside; it was not installed. It is unsigned.

## 2026-12-16 (evening): home page and README catch up with the product

- [x] **What's new on the home page** (`sections/WhatsNew.tsx`, nav link *What's new*): her own cursor, glass zoom, drawing board and 3D models as labelled CSS illustrations (paused off-screen, resting on their last frame with reduced motion), plus research, Word/PDF, camera countdown, publishing, asking for permissions, everyday tools, one voice at a time and Ctrl+Alt+X.
- [x] **Phones and narrow windows** (≤ 600 px): the connection pill shrinks to its dot (the words stay for screen readers), grids stack to one column, the floating assistant inside the demo no longer spills past its frame. Checked at 390 px wide in headless Chrome.
- [x] **Wording that had fallen behind:** Activity no longer lists Local mode (the default) as a problem or says planning needs Gemini; the web demo no longer says "the Windows helper isn't built"; the privacy section now describes Local only and Hybrid's per-job switches.
- [x] Light theme gained a readable Stop colour (`--h-stop`, 4.9:1). The example conversation starts with four lines instead of two.
- [x] README: current status note, a *Known limits* section, the empty *Screen extras* commands row (left behind when captions by the mouse were removed) now lists real screen commands.

Checked: `tsc --noEmit` clean, desktop tests 121 passed, `npm run build` and `npm run build:pages` clean, the web build scrolled through at 1440 px (dark, light, reduced motion) and 390 px with no console errors. Not run: the agent suite (Docker was not running; no agent code changed) and the Electron window itself.
