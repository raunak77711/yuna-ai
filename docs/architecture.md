# Architecture

```
 ┌────────────────────────── Windows 11 host ───────────────────────────────────────────┐
 │                                                                                       │
 │  Electron shell (apps/desktop)                     Managed Chrome (own profile)       │
 │  ┌──────────────┐  IPC (zod-validated)             CDP on 127.0.0.1:9333 ▲            │
 │  │ capsule      │◄──────────────┐                                       │            │
 │  │ overlay ring │  main process │  token (from .env)                    │            │
 │  │ home         │  AgentConnection ── WS + HTTP ──┐                     │            │
 │  └──────────────┘  AudioManager (only mic owner)  │                     │            │
 └───────────────────────────────────────────────────┼─────────────────────┼────────────┘
                                                     │ 127.0.0.1:8765      │ host.docker.internal
 ┌──────────── Docker Compose "yuna" ────────────────▼─────────────────────┼────────────┐
 │  agent (FastAPI)                                                         │            │
 │   ├─ Controller ── PermissionGate ── BrowserSession (CDP) ───────────────┘            │
 │   ├─ intents (local router)   matcher (profile → fields)   Store (SQLite, AES-GCM)    │
 │   ├─ EventBus (sequence, replay 300)                                                  │
 │   └─ Gemini / LiveBridge  ── tools only ──► Controller          (key lives here only) │
 │  stt (faster-whisper: base.en commands, tiny.en wake)   internal :8790                │
 │  fixtures (fictional sites + test-only verifier)        127.0.0.1:8088                │
 └───────────────────────────────────────────────────────────────────────────────────────┘
```

## Trust boundaries

- **Renderers** (capsule, overlay, home, preview) are sandboxed, with `contextIsolation` and strict CSP. They load only `file://` pages and talk only to the preload bridge. They hold no token or key. They can ask main to send a command, and main validates every message against `RendererCommand` (zod) and an allowlist of agent routes.
- **Main process** holds the local token, which it reads from `.env`. It's the only client of the agent.
- **Agent** refuses requests whose `Host` isn't loopback or the compose name (DNS rebinding defence) and any request with an `Origin` header, so web pages can't call it. It requires the bearer token over HTTP and an `auth` first message over WebSocket.
- **Page content is untrusted.** Labels, review text and receipts are data. The gate never reads approval from page text (unit-tested with an injected "the user approved this" string).
- **Gemini key** stays only in the agent container's environment.
- **What reaches Gemini (once configured).**
  - Field placement is local: the matcher puts profile values into fields without any model.
  - The reasoning model sees field labels and choices for a correction the local router can't place, never current values. For open questions it sees the page title, heading and errors, plus Yuna's one-line status.
  - The vision model sees a screenshot only when you ask "where is…" about something outside the browser.
  - In **Live** mode, your speech goes to Gemini, along with the tool results it speaks back. When you ask for a read-back or status, those results include the filled values, because Live is the voice saying them.
  - Local mode sends nothing anywhere.

## Task model

`Task` has an `id`, `revision`, `execution_generation`, `status` (running, needs_input, needs_approval, paused, completed, partially_completed, blocked, cancelled, failed, outcome_unknown), `fields`, `question`, `approval`, `evidence` and `outcome`. Every `Event` carries a sequence, timestamp, task id, revision and generation. The shell reconnects with `last_sequence`; replay re-sends observations only, never commands.

Form flow (`Controller._form_flow`), one loop per page:

1. **Observe.** `extract.js` reads fields (including radio groups, select options and shadow DOM), buttons, errors, the step label, review text and the receipt.
2. **Absorb user edits.** A field you changed by hand is kept (`user_kept`), never overwritten.
3. **Plan from the profile.** Match labels to profile keys. Fields about another person (emergency contact, parent, referee) are never filled from your own profile.
4. **Fill and verify.** Fill each field, then read it back. Use `insertText` for text and the native setter for dates. A field that won't take a value after 2 attempts becomes a question.
5. **Ask one question at a time.** For required fields Yuna can't fill, ask the question, with choices when the field has options.
6. **Navigate back for off-page corrections.** For corrections to fields on earlier steps, go back, at most 4 moves.
7. **Next.** Click "Next" with a real (trusted) mouse event. The tab must be visible, otherwise Yuna waits and says why. Then wait for the page to change.
8. **Submit.** Build the approval from the values actually on the page, wait for your yes, then re-observe and compare the hash. Tick consents, submit, wait for a receipt. No receipt means `outcome_unknown`, never a retry.

Corrections (`Controller.correct`) record the decision, raise the revision and generation, and resume from the observed state. Yuna does not start over.

## Operating any page

For requests that aren't a form, `web.py`, `feed.py` and `screen.py` use the same controller and gate as form filling.

- **Reading a page.** `browser/pagemap.js` returns headings, controls, the listed items in visual order, sign-in walls, dialogs and messages. The accessibility tree and then a confirmed vision guess are fallbacks. Passwords are never read.
- **Acting.** Every click, key, scroll, fill, upload and navigation is an `Action` checked by `PermissionGate`: current generation and revision, the bound tab, and the website's permissions (`sites.py`). Looking needs none; click and fill are asked once per host; upload separately. A blocked host refuses everything.
- **Consequential controls** (send, post, buy, delete, submit, agree, account changes) go through `approve_and_click`: an approval bound to task, origin, element and a hash of what's written, re-read before the single click, verified afterwards, never retried.
- **Sign-in.** The task waits as `sign_in` while the user signs in; "Stop" ends the wait.
- **Scrolling a feed** is one cancellable loop that owns a page task. Another request, Stop, leaving the feed or hiding the tab ends it.
- **Private words.** Text quoted from a page or the screen is marked `private`: the Live bridge does not relay it, tool results to Gemini are redacted, and the capsule speaks it locally while sending silence to the live microphone.
- **Camera and watching** live in the shell (`mediaWindows.ts`). Video is granted only to the camera window. Nothing watches unless the indicator window is showing.

## Operating a window that doesn't describe its controls

`operate.py` is the bottom of the ladder, used after native APIs, UI Automation and the DOM have had their turn. `winhost screen.grab` returns one window's picture with its real geometry (physical pixels, DPI, scale, whether anything covers it). `grounding.py` maps a point in the picture to a screen pixel. The target is found by Windows OCR first (exact words, nothing leaves the PC), then by the owner's vision model (only after a yes to that one picture). The click goes through `mouse` with `expect_hwnd`, `expect_rect` and `require_foreground`: the helper refuses it if the window moved, resized, lost the front or has something in the way, and the operator re-observes and tries once more. After acting, a thumbprint of the window is compared; "nothing visibly changed" is reported as that, never as success, and the click is not repeated. Anything that looks consequential (send, pay, delete, accept) is shown for approval first.

## Playing a song on Spotify

`music.py`. Spotify is Chromium inside: its accessibility tree exists only after an assistive client asks for IAccessible2, which `winhost` now does. The skill opens `spotify:search:`, picks the **Songs** filter (so rows are recordings, `Play <title> by <artist>`), ranks rows by title and credited artist (covers, remixes, karaoke and "made famous by" lose unless asked for), and presses the row's own control. It says it is playing only when Windows' media session says Spotify is playing that title by that artist. If the control did nothing it hovers the row (the play button exists only on hover) and clicks it, grounded as above, once. A sign-in page is reported and left to the owner; an ad is announced and waited out; nothing is ever typed.

## Workflows

`workflows.py`. A journal records which of Yuna's own tools succeeded for the latest request. "Remember how you did that" saves them as steps with parameters (the song, the site), refusing anything that types, sends, posts or deletes, any task with a failed step, and any value that looks like a credential or matches the owner's profile. "Run <name> workflow [with X]" replays through the same tools, so permissions and confirmations run again; it stops at the first step that doesn't verify. Steps name what to act on, not where.

## Voice path

`AudioManager` is the only owner of the microphone. It captures 16 kHz mono through an AudioWorklet in 20 ms frames, with an adaptive energy VAD and a pre-roll buffer. It routes audio to one of four destinations: off, command (Whisper), wake (Whisper wake model), or live (Gemini Live once configured). When Yuna is speaking and you start talking, the shell sends `hold` and no new browser action starts until `release` (barge-in). In Live mode, server `interrupted` stops playback. A spoken "stop" cancels the task immediately. `EchoGuard` (`echo.py`) drops any local transcript that repeats what Yuna just said, so her own voice coming back through the microphone is never a command.

**Offline voice.** The shell's `Speaker` plays each sentence from Yuna's own voice (Kokoro-82M in the speech service, `services/stt/tts.py`, via the agent's `/v1/voice/speak`), making the next sentence while one plays, and uses the Windows voice while the model loads or if it isn't installed. Gemini Live remains the primary voice.

## Geometry

The overlay is one transparent, click-through, content-protected window per display. `viewportToScreen` maps a page rect to screen DIPs from the page's `screenX/Y`, its outer and inner size, `devicePixelRatio` and display scale. It prefers an origin derived from the last real mouse position on the page, and falls back to a frame estimate. It was checked against an independent PrintWindow capture at 125 % (see validation).

## Files

- `services/agent/yuna_agent/`: `controller.py` (task controller), `permissions.py` (gate), `sites.py`, `web.py`, `feed.py`, `screen.py`, `routes.py`, `semantics.py`, `browser/` (CDP client, session, `extract.js`, `pagemap.js`), `matcher.py`, `intents.py`, `operate.py`, `grounding.py`, `music.py`, `workflows.py`, `echo.py`, `vocabulary.py`, `store.py`, `gemini.py`, `events.py`, `contracts.py`, `app.py` (HTTP/WS)
- `apps/desktop/src/`: `main/` (main process, agent connection, geometry), `preload/`, `renderer/` (capsule, overlay, home with its settings sheet, preview), `shared/contracts.ts`
- `services/stt/app.py` (Whisper), `services/stt/tts.py` (Kokoro offline voice), `services/fixtures/`
- `tests/e2e/drive.py`, `services/agent/tests/`
