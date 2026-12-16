# Validation results

Only things that actually ran are listed as passing. Last run: 2026-12-05.

**Machine.**
- Windows 11 Pro 10.0.26300; Intel Core i5-1135G7 (4 cores / 8 threads, 2.4 GHz); 19.8 GB RAM.
- One display, 1536×864 DIP at 125 % scale.
- Docker 29.9.2 (8 CPUs, about 10 GB available to Docker); Chrome 158.0.8127.89; Node 26.13.0; Electron 45.6.1.
- During the latency runs, an unrelated, leftover `find` process was using a full CPU core (see troubleshooting), so the latency numbers here are pessimistic.

## Production stack

`scripts/deploy.ps1` → `Stack healthy in 24.1s`, and doctor reports the following (before the key was added; the current Gemini lines are in the Gemini section below):

```
agent    : ok
stt      : ok command=base.en (3001ms load) wake=tiny.en (2999ms load) window=10s
browser  : connected (Chrome/158.0.8127.89)
gemini   : not configured (local mode)
mode     : local; profile encryption: True; allowed: localhost, 127.0.0.1
fixtures : ok (http://localhost:8088)
```

## Automated tests

| Suite | Result |
|---|---|
| Agent integrity tests (`agent-tests` container) | **30 passed** (22 before Gemini; see the Gemini section) |
| Desktop geometry (`npm test`) | **7 passed** |
| `npm run typecheck` | exit 0 |
| `vite build` | ok |

The integrity tests cover:
- superseded generations;
- stop with no further mutation, including stop during a click (outcome unknown);
- duplicate command ids;
- reconnect replay;
- approvals bound to revision and values, and details changed after approval;
- page text can't grant approval;
- one submit plus receipt verification, and uncertain submits that are checked, never retried;
- hold/release;
- bounded retries for fields that refuse values;
- corrections resuming from observed state;
- workflows without values, encryption at rest, segmenting answers from corrections;
- matcher safety (other-person fields), the cross-origin profile gate;
- wake-phrase matching;
- the hidden-tab wait, and stop during that wait.

Earlier, each safeguard was disabled one at a time to confirm the matching test fails (mutation check).

## Live end-to-end (real agent, real managed Chrome, fixture sites)

`Get-Content tests/e2e/drive.py -Raw | docker compose exec -T agent python - <scenario>` drives the same WebSocket protocol the shell uses. The fixture's test-only verifier then reports what the site actually received.

| Scenario | Result |
|---|---|
| **college**: fill from profile → asks only "Intended major" → "Computer Science. Actually, choose the spring intake." → approval → submit → receipt | `completed`, about 5.4 s. Verifier: major Computer Science, intake **Spring 2028**, DOB 2007-03-14, emergency phone **left empty** (another person's field). Reference e.g. HC-2026-94036. The correction raised the task to rev 2 / gen 2, and Yuna said "Done. Intake is now Spring 2028." |
| **volunteer**: DD/MM/YYYY date field, radio shift, emergency phone asked, "Sign me up" button | `completed` in 3.55 s. DOB sent as 14/03/2007, shift morning, emergency phone +1 555 0199 (taken from the answer, not the profile). |
| **stop**: "Stop." while filling | `cancelled` about 10–20 ms after the utterance, and no new submission at the verifier. |
| **hidden tab** (found live: browser covered by other windows, Chrome reports it hidden) | Before the fix, the run hung on "Next". After it, Yuna says "The form's tab isn't showing, so I can't click in it. Bring the browser window back and I'll carry on." and waits (stop still works). With `--disable-backgrounding-occluded-windows`, all three scenarios pass with the browser behind other windows. |

## Voice (local Whisper)

Real speech was **synthesized with Windows SAPI** (16 kHz mono PCM16) and posted to the agent. This proves the pipeline and its latency; **it isn't a real microphone in a real room.**

| Clip | Result | STT time |
|---|---|---|
| "Hey Yuna." → `/v1/voice/wake` | wake ✔ | 566–632 ms (tiny.en) |
| "The weather is nice today." → wake | no wake ✔ | 601–822 ms |
| "Eh Yuna, what are you doing?" → wake | wake ✔; the command is re-read with base.en: "What are you doing" | 2.1–2.6 s total |
| "What are you doing?" → `/v1/voice/utterance` | accepted, exact text | 1.1–1.9 s (base.en) |

Before the 12-05 change, every clip went through base.en with a 30 s window and took **2.3–5.0 s**, and the wake check took 3–5 s. Without a prompt, Whisper heard "Hey Yuna" as "Hey Yayuna" or "Ayayuna", so the wake pattern now accepts those merges, and a test covers them.

## Desktop shell (live)

`npx electron .` with the stack running. Log (`%APPDATA%\Yuna\yuna.log`):

```
start v0.1.0 electron 45.6.1; displays: 3197423232 1536x864@0,0 scale 1.25
shortcut Control+Y registered
managed browser running
agent connected
highlight focus "High school" screen=140,423 806x40 display=3197423232@1.25x
```

**Overlay placement was checked independently.** The Chrome window was captured with Win32 `PrintWindow` while covered, and its true position was read with `GetWindowRect` and the DWM frame. The logged ring for "High school" lands on the input's own border, within about 1 px.

**The live capsule was seen on screen.** "Hide Yuna from screenshots" was turned off for the test only. A second launch triggered activation through the tray path. A full-screen capture then showed the capsule (dark theme, following Windows) and the palette at bottom-centre over the browser, with the text box focused. The temporary settings file was removed afterwards.

`npm run screenshots` captured all 12 capsule states in light and dark from the real components (24 PNGs); I reviewed them visually.

## Gemini (key added 2026-12-05)

`.env` has `GEMINI_API_KEY_1` and `GEMINI_API_KEY_2`, two different keys. Both list 67 models. Doctor reports:

```
gemini   : ok key=GEMINI_API_KEY_1 (of 2) reasoning=gemini-3.5-flash-lite thinking=MINIMAL live=gemini-3.8-live vision=gemini-3.5-flash-lite
mode     : gemini
```

**How the models were chosen.** I measured them on Yuna's real job: a structured correction, "actually make it the spring one" → Intake = Spring 2028.

| Model | Thinking | Median latency | Correct |
|---|---|---|---|
| gemini-3.5-flash-lite | MINIMAL | 1.1–1.5 s | ✔ |
| gemini-flash-lite-latest | MINIMAL | 1.3–2.5 s | ✔ |
| gemini-3.5-flash-lite | default | 2.3 s | ✔ |
| gemini-3.8-flash | LOW (MINIMAL rejected) | 6.0 s (one 22.8 s) | ✔ |
| gemini-3.5-flash | LOW | did not answer within 25 s | — |
| gemini-2.5-flash | — | 404: "no longer available to new users" | — |

| Live model | Connect | First audio after a text turn | Output format |
|---|---|---|---|
| **gemini-3.8-live** | 1.1 s | 0.41 s | audio/pcm;rate=24000 |
| gemini-4-live | 1.5 s | 0.73 s | audio/pcm;rate=24000 |
| gemini-3.1-flash-live-preview | 1.2 s | 0.84 s | audio/pcm;rate=24000 |
| gemini-2.5-flash-native-audio-latest | 0.9 s | 1.24 s | audio/pcm;rate=24000 |

**Live voice, end to end.** `tests/e2e/live_voice.py` streams SAPI-synthesized speech over the agent WebSocket exactly as the shell's live route does: 16 kHz mono PCM16, 20 ms chunks, real time.

| You (spoken) | Live heard | What happened | Live said |
|---|---|---|---|
| "Please fill this form using my profile." | exact | `start_browser_task` → Yuna fills step 1 → asks for major | "I'm starting on this now. What should I choose for intended major: Computer Science, …" |
| "Computer Science." | "computer science" | `answer_clarification` → approval ready 0.9 s later | "Ready to submit. Mira Okafor, Computer Science, Fall 2027, and undergraduate. Should I submit?" |
| "Yes, submit it." | exact | `respond_to_approval`, checked against the transcribed words, then submit and receipt | "Submitted and confirmed. Your reference is HC 2026 60060." |

The verifier recorded Computer Science and Fall 2027, with the emergency phone left empty, reference HC-2026-60060. The agent log shows `approval granted via gemini live (user's words checked)`.

Note: Live **shortens** the spoken approval. Email and date of birth were not read out, but the approval card shows every value.

**Reasoning, end to end** (`drive.py gemini`):
- "What is this website for?" → "This page is for applying to Halden College. You are on the review and submit screen."
- "Actually, I'd rather begin in the second semester instead." The local router can't place this, so Gemini resolves it to Intake → Spring 2028. Yuna asks for approval again and submits. Verifier: Spring 2028.

**Vision.** On a real 1352×1095 screenshot of the form:
- "the GPA field" → box at x 680–1171, y 612–662, exactly the field (1.8 s).
- "the Intended major dropdown" → correct (1.7 s).
- "the shopping cart button" → not found, correctly (1.4 s).

**Bugs found by running it,** all fixed and covered by tests:
- Live could never start: the `run_workflow` tool's `name` parameter collided with the helper's own `name` argument.
- The smoke test used 8 output tokens, which thinking models spend before saying anything.
- The old auto-picker would have chosen an unknown `gemini-omni-…` model, or a retired one.
- In Live mode, Yuna's own questions and approvals were captioned but never spoken. They're now relayed to the Live voice, marked as app messages, never counted as the user's words.
- `gemini-3.8-live` transcripts contain `🧠[wait]<partial>` markup; it's stripped from captions.
- The barge-in hold lasted its full 4 s even after Live had understood you. It's now released when Live calls a tool, about 1 s faster per answer.
- A trailing "…instead." became a second, empty correction.
- Gemini offered things Yuna can't do ("contact admissions"). The instructions now list exactly what Yuna can do.

Tests: **30 agent tests pass.** They now also cover key rotation on 429, retrying without a thinking level, bounded calls, no key in error text, the Live tool schema, transcript cleanup, and "Live can't approve without the user's own yes".

**Interference during testing.** The desktop app shares the agent with the test driver, so cards from a test run appear in the capsule. Twice, a Stop and an approval arrived that the driver didn't send. Every approval and stop is now logged with its source (agent log and `yuna.log`). One was confirmed as "stop from the capsule", a click in the app. Runs without clicks were clean.

## Not verified (be precise about these)

- **Gemini Live with a real microphone and room:** verified only with synthesized speech streamed at real-time pace. Barge-in while Yuna is talking, session resumption and `go_away` reconnects haven't been exercised. Key rotation was tested with a fake client, not a real exhausted quota.
- **A real microphone:** VAD thresholds, wake phrase and barge-in with real speech, noise and accents.
- **Pressing Ctrl+Y by hand** (registration is logged, but the keypress itself wasn't simulated), the tray menu, settings flows by a person, and a full voice-driven run through the live capsule.
- **Multiple monitors, mixed DPI,** scales other than 125 %.
- **Nepali/Hindi** speech (the STT runs `.en` models).
- **Packaging** (`npm run package`, unsigned) and a fresh-machine install.
- **Real third-party sites:** only the local fixtures were used.

## Assistant layer (2026-12-05)

Run on this laptop (Windows 11, one 1536×864 display at 125 %, Intel Smart Sound microphone array, Realtek speakers), against the deployed stack, through the same WebSocket and HTTP paths the shell uses, and through the real shell → `yuna-winhost` chain.

**Tests:** 85 agent tests pass (`agent-tests`), 12 desktop tests pass (`npm test`: geometry + the shell's desktop allowlist), typecheck clean.

**End to end, verified on the machine:**
| What | Result |
|---|---|
| Agent → shell → helper round trip | volume read in 34 ms; local commands answer in 2–150 ms |
| "Volume 30 percent मा गर", "volume badhau", "volume अलि कम गर न", "Set the volume to 100" | 30 → 40 → 20/30 → 100, each read back from Windows; volume restored to 100 after tests |
| "आज Kathmandu को weather कस्तो छ?" / "…in Pokhara today?" | Open-Meteo, 1.5 s |
| "100 dollar लाई rupees मा convert गर" | planner → Currency-api, 3.7 s (14,895.57 NPR, rate of 2026-12-04) |
| "Pearls Sade बजाऊ" with the Yuna browser closed | browser reopened by the shell, "Sade - Pearls (Audio)" verified playing (video element advancing) in 7.8 s |
| "Pause the music." / "music फेरि चलाऊ" | verified paused / playing from the video element, ~0.6 s each |
| "त्यो होइन, अर्को गीत" | another upload of the same song ("SADE - PEARLS \| LYRICS"), ~15 s |
| "Open Notepad" | launched and window verified, 3.9 s |
| Typing "नमस्ते सर, म भोलि class मा आउन सक्दिन।" + an English line | exact in Notepad (Windows 11), a WinForms RichTextBox and TextBox; the user's clipboard restored byte-for-byte (hash compared) |
| Typing over 500 selected characters | refused, text untouched |
| Ctrl+Space tap / tap | capsule shows / hides |
| **Acoustic push-to-talk** (Windows SAPI voice through the laptop speakers into the real microphone, Ctrl+Space held by injected key events) | "Set the volume to forty percent" → volume 40, 2.9 s from release; dictation "Hello professor, um, I will be a little late…" → typed without "um", 2.9 s from release |
| Acoustic Nepali (Gemini TTS clips through the speakers) | "Volume अलि कम गर न।" → 90; "भोल्युम अलि कम गर न।" → 80 (both needed the hybrid second opinion, below) |
| The user's own voice during the session | "युना, मेरो ल्यापटपको भोल्युमलाई १००% गर्दे न।" → volume 100 ✓. "हुन्छ हुन्छ त्यो गीत बजाउन एकचोटि।" and "Open browser ani browser ma Seed by Pearls geet bajau na." were **mishandled** at first (wrong song, a jewellery video, and an extra YouTube tab in the user's browser); fixed and re-run: Sade - Pearls (Audio) played, nothing opened in the user's browser |

**Bugs found by running it, all fixed:**
- **The microphone never worked in the built app** (since phase 1): Vite inlined the audio worklet as a `data:` URL, which the pages' CSP blocks, so `addModule` failed with AbortError. Wake word, listening and push-to-talk were all affected. Assets are no longer inlined.
- Windows 11 Notepad garbles fast injected Devanagari keystrokes and once replaced a whole restored document. Complex scripts and long text are now pasted (clipboard saved and restored, excluded from clipboard history); a large selection is never typed over. The two affected Notepad tabs were restored with Ctrl+Z to their saved state; the file on disk was never written.
- A short push-to-talk release could arrive before the microphone opened; the mic now warms on key-down and release waits for start.
- The transcription model was sent a thinking level on its first call (a 400 and ~1.5 s lost per restart).
- Gemini "high demand" 503s failed the planner outright; one quick retry now. If planning still fails in a text field, the words are typed rather than lost.
- "Pause the music" was swallowed as a task control; "not that one" bypassed the runner (not announced, not cancellable); generic tool failures weren't spoken; a closed Yuna browser broke music.
- "that song" / "त्यो गीत" now means the last song; "हुन्छ", "once", "again" are not part of a title; a play request never also opens YouTube in the user's browser; a video with one matching word and no sign of being music is not played.

**Speech recognition, measured** (four Gemini-TTS clips, one run each: a small sample, synthetic voice; see [voice-models.md](voice-models.md)): `gemini-3.5-transcribe` is fastest (0.6–2.4 s) and was exact on Nepali dictation, but returned **Bengali script** for "Volume अलि कम गर न" and heard "भोल्युम" as "भोलि". `gemini-3.5-flash-lite` got both commands (romanized) but garbled the dictation. Hence the hybrid: the fast model first; short Nepali commands the router can't place, or any transcript in another script, get a second opinion from flash-lite. Song and artist names spoken by a Nepali speaker are respelled for YouTube ("साडेको परोस" / "Seed by Pearls" → "Sade Pearls", ~2.5 s).

**Not verified yet:**
- Gemini Live voice conversation with the real microphone (push-to-talk and the local router were tested acoustically; the Live session itself was not re-tested today). Barge-in over Yuna's own voice and the new echo guard with real speakers.
- "Hey Yuna" wake word with a real voice (it was broken by the worklet bug until today, and hasn't been re-tested).
- A real person holding Ctrl+Space (keys were injected), VS Code/terminal/chat apps as dictation targets, Spotify/WhatsApp/Word control by voice, files.find on a large profile (it caps at 4 s).
- The new night UI was checked in headless Chrome screenshots and the live dashboard; not on other DPIs, high contrast or with a screen reader.
- Packaging with the helper (`extraResources`), multiple monitors.

## Local models and automatic startup (2026-12-05)

Same laptop: Windows 11, RTX 4060 Laptop 8 GB, 32 GB RAM, Docker Desktop, Ollama 0.40.21 installed with winget.

**Tests:** 125 agent tests, both in a host venv (Python 3.13) and in the Docker `agent-tests` image (Python 3.12); 28 desktop tests (`npm test`: geometry, the desktop allowlist and Screen permission, the startup supervisor, the agent connection); typecheck and build clean.

| What | Result |
|---|---|
| Agent container → Ollama on Windows (`host.docker.internal:11434`) | reachable, with Ollama bound to loopback only |
| Startup with everything already running | all stages reused, nothing spawned, ~1.1 s to the model stage |
| Startup with Ollama stopped | Yuna started a hidden `ollama serve` (no window) and it answered in ~4 s; on quit, its process tree was gone |
| Quit | ≤3 s (was ~27 s before: the WebSocket close handshake waited on the agent) |
| No model chosen | the model stage stops at "Choose a local model in Settings → AI"; nothing downloaded |
| Settings → AI | shows Ollama v0.40.21, RTX 4060 with 1.3 / 8.0 GB used, the model list with sizes |
| Windows OCR (`ocr.read`) on the real screen | 10 lines with positions; refused when Screen access is off |
| doctor.ps1 | `mode: local`, Gemini "not used (Local only: nothing is sent to Google)" |

**Not measured yet:** no model has been downloaded, so load time, VRAM use, planning latency and JSON compliance of the local models are open. The consent card and *Launch on startup* with the new startup flow were not exercised by a person.

## Roadmap phases 2–9 and final verification (2026-12-06)

Same laptop. Branch `feat/local-models`.

**Tests:** 339 agent tests pass in a host venv (Python 3.13) and in the Docker `agent-tests` image (Python 3.12). 63 desktop tests pass (`npm test`: geometry, desktop allowlist and file-command refusals, paths, supervisor including the setup, update and browser stages, first-run settings file, agent connection, VS Code detection, speech plan, orb, reminders). Typecheck, `npm run build` and `npm run package` are clean. There is no lint script in the project.

| What | Result |
|---|---|
| Daraz search (Phase 7, live, signed out) | 40 of 40 listings parsed from the site's own JSON. The add-to-cart marker found the exact "Add to Cart" button while "Buy Now" was on the page. Signed out, the login prompt was detected (a visible password field). Adding to a signed-in cart was **not** tried. |
| `yuna-winhost` guarded file commands (Phase 8, real disk, test folder `~/yuna-guard-test`) | 21 of 21 checks: move and verify, never replace, folder names, create, a non-empty folder needs `recursive`, recycle to the Recycle Bin (`in_recycle_bin: true`), and refusals for Windows, Program Files, ProgramData, AppData, `.ssh`, drive root, the home folder itself, `..` escape, relative paths, UNC paths, device names and a junction into AppData. Refusals were probed with read-only `files.info`. Each run sends two small test items (`note.txt`, folder `full`) from `~/yuna-guard-test` to the Recycle Bin. |
| Local only: what the agent talks to (live, sampled `/proc/net/tcp` while exercising 5 routes and 3 utterances, 20 s) | stt, the Yuna browser's DevTools port, Ollama. Nothing else. The startup log shows only Ollama requests. |
| Hybrid, page text declined (live: Gemini on for main reasoning, `ask_page` on a fixture page) | The card asked "Send what's on this page to Gemini…?". Declined: "OK, I didn't send the page to Gemini." The agent log has no Gemini request after the question. The only Google traffic was Hybrid's key check when switching modes: listing models, and the fixed smoke-test prompt "Reply with the single word: ready". Settings were put back to Local only. |
| Hybrid, Stop while the question is open (live) | Task `cancelled`, consent logged `denied`, nothing sent. |
| Installer (Phase 9) | `Yuna-Setup-0.1.0.exe`, 172 MB, unsigned, per-user. A silent install put the app, the self-contained `yuna-winhost`, the staged services (`STACK_VERSION` c55aab66be33edc7) and the shortcuts in place. The installed app started, connected to the agent, reached "Choose a local model" and quit cleanly. A silent uninstall removed the app and shortcuts and kept the settings, log, containers and the `yuna_yuna-data` volume (both questions default to No). The interactive uninstall questions were not clicked through. |
| Set up of the services (the same `compose build` the button runs, from the staged sources) | Both images built and labelled `ai.yuna.stack=c55aab66be33edc7`. The progress parser matched every step of the real output (`[stt 5/7]`, `[agent base 3/7]`). With the labels in place the services stage was ready. With older labels it asked to rebuild. |
| Yuna browser stage | Chrome with `--no-startup-window`: DevTools answered, no window opened. On quit, Yuna closed only a browser she started (graceful `Browser.close` over loopback CDP). One started by hand was left open. |
| Quit | Bisecting the startup steps tied an intermittent, pre-existing shutdown stall to the agent connection. It was present in the earlier commit too. The stall left a windowless Yuna holding the single-instance lock. The socket now closes before Electron's teardown, and a watchdog (same PID and start time) ends a stalled process 6 s after Quit. Measured over 13 start/quit cycles: no Yuna process was ever left behind. Clean exits took about 1 s; stalled ones were ended at about 6.7 s and logged. |

**Not verified:**
- No local model has been downloaded, so local planning, answering and drafting were exercised only by tests.
- Signed-in Daraz cart, Gmail/X/LinkedIn composers and the Claude Code hand-off in VS Code need the owner's accounts.
- The installer was not tried on a fresh machine.
- The interactive uninstall answers were not clicked through.
- Reminders firing as Windows notifications were not watched live over hours.

## Operating pages, screen, camera and files (2026-12-12)

Same laptop, Docker 29.9.2, local only (no model downloaded).

**Automated tests**

| Where | Result |
|---|---|
| Agent, on the host | 423 passed, including 21 that drive a real headless Chrome against the local test pages (`test_live_browser.py`) |
| Agent, in the Docker `agent-tests` image | the browser tests are skipped there (no Chrome) |
| Desktop (`npm test`) | 69 passed; typecheck and build are clean |

The real-browser tests found four faults that the earlier tests did not: a post containing "do this" was read as form filling; a spoken post lost its closing period and would have been split at sentences; a success message in a status line was reported as "unconfirmed"; a stop landing just before a click was described as "not allowed".

**Live, against the deployed stack** (agent in Docker, managed Chrome on this PC, a script in the desktop app's place): 12 of 12. Read titles in page order; opened the third; went back; clicked by name; kept scrolling a short-video feed, then stayed put after Stop, with no likes or follows; asked before "Delete account" and pressed it once after yes; attached a PDF after a yes without submitting; captured a full page.

**Desktop app**
- The camera, preview and indicator windows, driven with Chromium's fake camera: photo, retake, save only on request, crop, close; another window was refused the camera; Stop on the indicator removes it.
- The real app with the deployed agent: a full-page picture was opened in the browser, saved and confirmed. Camera, screen capture and watching were not run through the full app.

The test pages are `/videos`, `/videos/shorts`, `/social/login`, `/social/feed` and `/upload` on http://localhost:8088.

## Universal control, Spotify, offline voice, workflows (2026-12-16)

Same laptop (i5-1135G7, 19.8 GB, GeForce MX450 2 GB), Windows 11, native runtime (no Docker), Spotify 1.2.79 on a Free account. Local only except where stated.

**Automated tests**

| Where | Result |
|---|---|
| Agent (`services/agent/tests`, native, without the live-browser file) | 597 passed |
| Desktop (`npm test`) | 89 passed; `tsc --noEmit` clean |
| New this session | echo guard 9, vocabulary 3, operate 14, Spotify 12, local voice 10, workflows 9 (agent); Speaker 5, helper-version and grab schema (desktop) |

**Live, on this PC, real programs (no simulation)**

| Check | Result |
|---|---|
| Grounded click in a custom-painted window UI Automation cannot see (`tests/e2e/desktop/ground.py`) | PASS: OCR found and clicked "Open Garden" (1.2 s) and "ring bell" (0.8 s); the window's own log confirmed both |
| `screen.grab` on a 1920x1080 window at 125% DPI | 583 ms with picture, 46 ms geometry only; a click with a stale window rectangle was refused |
| Spotify tree (`ui.snapshot`) after the IAccessible2 wake-up | 726 elements, search results, Songs filter, row buttons named `Play <title> by <artist>` (before: 1 element) |
| **Spotify playback** (`tests/e2e/desktop/spotify.py "Blinding Lights by The Weeknd"`) | **PASS** in 14.1 s: Windows' media session reported Spotify playing *Blinding Lights* by *The Weeknd*. A first run before the fix found the row `Blinding Lights (Made Famous by the Weeknd)` by *Hits Selection* and correctly did **not** claim success; it also showed the title was split at the first "by", which is fixed and covered by a test |
| Speech service `/tts/speak` (Kokoro) | 503 while loading, 200 with a WAV after (load 6.5 s); wrong key and any `Origin` header refused (403) |

**Measured, not claimed**

- Offline voice speed: real-time factor **0.41-0.58 on an idle laptop** (a sentence takes about half as long to make as to say), 1.2-1.5 while the machine was busy with other work. Round-trip English word error 0.06-0.07. Nepali is intelligible but not good. See docs/voice-models.md. Reproduce with `tests/bench/tts_bench.py` and `tests/bench/asr_bench.py`.
- Speech recognition on synthetic speech (Kokoro voices read three English sentences and two Nepali ones; Whisper reads them back; `chunk_length=10`, beam 5):

| Whisper model (int8, 4 threads, CPU) | English word error | Nepali word error | Seconds per clip (en / ne) | Load | Memory |
|---|---|---|---|---|---|
| `base.en` | 0.08 | not Nepali | 2.9 / - | 1.6 s | 0.29 GB |
| `small` (default) | 0.06 | 0.97 | 2.6 / 3.1 | 3.0 s | 0.48 GB |
| `large-v3-turbo` | 0.06 | 1.10 | 11.3 / 12.2 | 9 s | 1.1 GB |
| NepTrans v4 (`DontHash/neptrans-v4-ct2`) | 0.06 | **0.70** | 19.2 / 17.7 | 6 s (cached; 74 s first load) | 1.9 GB |

  Three English and two Nepali sentences, spoken by Kokoro and read back (so the Nepali is a Hindi voice reading Nepali, and a score of 1.0 means about as many errors as words: this is a weak test, not a Nepali evaluation). Measured on an idle laptop; the same `small` run took 6.1 s per clip while the machine was busy, so timings here are the best case. **NepTrans v4 is clearly the best at Nepali and 7 times slower than `small`: unusable for commands on this CPU, worth trying on a GPU.** `large-v3-turbo` is not better than `small` on these clips and costs 4 times the time. NepTrans and `large-v3-turbo` were each downloaded once (1.6 GB) for this. The "Kathmandu University code-mixed" model was not found under a name I could verify, so it was not run. `WHISPER_MODEL=auto` (new) picks `small` on this laptop and the Nepali large model only with a 6 GB+ GPU, which has not been run.

**Not verified**

- Anything needing a person: the wake phrase, Ctrl+Space by hand, barge-in, echo cancellation through real speakers, Nepali-English dictation, whether the offline voice sounds warm.
- Gemini Live in this session; browser automation and cross-application plans through the running app (their unit and live-browser suites passed earlier and were not rerun live today).
- Spotify with a Premium account, an ad actually playing, a signed-out client, or an unavailable track: handled in code and unit tests only.


## Final checks on this build (2026-12-16, end of session)

Same laptop and native runtime as above. Everything here was run, not assumed.

| Check | Result |
|---|---|
| Agent tests (`services/agent/tests`, without the live-browser file) | **1142 passed**, 0 failed (the session started at 597) |
| Desktop tests (`npm test`) | **110 passed**, 0 failed; `tsc --noEmit` clean |
| Live Spotify playback (`tests/e2e/desktop/spotify.py "Blinding Lights by The Weeknd"`) after the link-opening fix | PASS in **6.2 s** (14.1 s before): Windows' media session reported the song and artist |
| `npm audit --omit=dev` | 0 vulnerabilities |
| `npm audit` (including dev) | 12 (11 moderate, 1 high), all in electron-builder's build tooling; none is in the shipped app; not force-fixed |
| `pip-audit` on `services/native.lock` | No known vulnerabilities found |
| Session diff scanned for keys, tokens, private keys, `.env`, audio, model weights, binaries | none |
| Installer (`npm run package`, exit 0) | `Yuna-Setup-0.1.0.exe`, about 181 MB, NSIS, per-user, **unsigned**. Opened `resources/`: `app.asar`, `stack/`, `winhost/` (reports 2.2.0); the speech service includes `hardware.py` and `tts.py`; no `.env`, model weights, recordings or keys |

**What the new tests prove, and how:** each guard added or tested this session was checked by breaking it on purpose (removing the check) and watching a test fail, then restoring it. They run without Windows, a network or a model, over scripted desktops, browsers and transports.

**Not verified (unchanged, and not claimed):** anything that needs a person at the microphone (wake phrase, barge-in, echo through real speakers, Nepali-English dictation, whether the offline voice sounds warm); Gemini Live; browser automation and cross-application plans through the running app in this stretch; Spotify with Premium, an ad, or a signed-out client; the reduced-motion CSS change in a running window; the installer installed and launched on a clean machine.
