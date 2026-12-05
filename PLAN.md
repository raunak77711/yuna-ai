# Yuna AI: plan and decisions

Target: Windows 11 desktop, one user, local-first. Production means the Docker Compose stack on this machine, redeployed with `scripts/deploy.ps1` after every change. Since 2026-12-05 Yuna is **local-first**: a local model in Ollama (on the Windows GPU) is the default reasoning engine, and Gemini is optional, off by default and never a silent fallback. The design is in [docs/superpowers/specs/2026-12-05-local-models-and-startup-design.md](docs/superpowers/specs/2026-12-05-local-models-and-startup-design.md).

## What I found in the reference code

| Reference | What it is | What Yuna takes from it |
|---|---|---|
| `clicky/` (farzaa/clicky @ e71105c, MIT) | macOS Swift app plus a Cloudflare Worker proxy. Hotkey → screenshot → model → spoken answer with an on-screen pointer. | **Concepts only, no code.** Its code is Swift/AppKit for macOS, and Yuna targets Windows. Ported ideas: an always-available hotkey, an assistant that appears over your work without taking it over, pointing at the real thing on screen instead of describing it, and a key that never reaches the client (Clicky uses a Worker proxy; Yuna keeps the key in the agent container). |
| `browser-use/` (browser-use 1.0.11 @ f109c38, MIT) | Python LLM browser agent: a CDP session, DOM serialisation, an autonomous agent loop. | Installed in the agent image. Yuna reuses `browser_use.domains.DomainRules` for allow/deny domain matching in the permission gate. **Its autonomous agent loop is deliberately not used**: the brief requires a single authoritative task controller with revisions, generations, bound approvals and no blind resubmission. A model-driven loop can't guarantee those, so Yuna's controller drives the browser through a small CDP client of its own (about 300 lines), and models only advise it. |
| `logo/yuna ia.jpeg` | The Yuna logo. | Cut into a transparent mark, sized icons and an `.ico` (see `assets/brand`). The two wing halves become the loading animation. |

## Smallest coherent architecture

1. **Desktop shell (Electron).** Holds the only copy of the local token. Owns the microphone through a single `AudioManager`. Draws the capsule and the click-through overlay. Never runs model code or holds the Gemini key.
2. **Agent (Python, Docker).** One `Controller` is the only thing that can change a page. Each action is checked by a `PermissionGate` that sits outside any model, then executed through CDP in the managed browser. The Gemini Live session (`LiveBridge`) is a separate conversation layer: it can only call the controller's tools, so it never touches the browser itself.
3. **STT (Docker).** faster-whisper for the local fallback and the wake phrase. Internal to the compose network.
4. **Fixtures (Docker).** Fictional sites for the demo and the e2e tests, with a test-only verifier.

Why not run everything in Electron? Separating a trusted agent from an untrusted UI keeps the key and the controller out of anything that renders. The browser runs on the host so you can watch it, and the agent reaches it over CDP on loopback.

## Decisions worth knowing

- **Local only by default; Hybrid is per job** (12-05). A `Brain` routes each job (main reasoning, fast corrections, vision, embedding, and the cloud-only voice) to Ollama or Gemini. In **Local only** nothing goes to Google, including the key check at startup. In **Hybrid**, Gemini does only the jobs you switched on. If the local model fails, Yuna says so; it never quietly retries in the cloud.
- **Every screenshot or page text sent to Gemini needs your yes, once.** Even in Hybrid, Yuna asks "Send this … to Gemini?" (a card with *Keep it local* / *Send once*, or a spoken yes/no). The question expires after 60 s; no answer, any other reply or Stop means no.
- **Screen understanding is local first:** the browser DOM, then Windows OCR (`ocr.read` in the helper, gated by Screen access), then the local vision model if one is set.
- **Ollama runs on Windows, the agent stays in Docker** and reaches it at `http://host.docker.internal:11434`. Yuna's desktop app starts everything in order (Docker Desktop, the agent and speech containers, Ollama, the model), reuses whatever is already running, opens no windows, and on quit stops only what it started. Model weights are never downloaded without you pressing Download.
- **One model on the GPU at a time.** An Ollama started by Yuna gets `OLLAMA_MAX_LOADED_MODELS=1`, flash attention and a q8 KV cache, so the reasoning and vision models swap instead of overflowing the 8 GB card.
- **Models are configured, never hardcoded.** `GEMINI_*_MODEL` in `.env` wins. Otherwise Yuna takes the first model from a preference list (`GEMINI_*_PREFERENCES`, measured on 12-05) that the key can see; the reasoning model must also pass a smoke test. All calls are bounded (`GEMINI_TIMEOUT_SECONDS`), use minimal thinking where the model accepts it, and rotate across `GEMINI_API_KEY_1.._9` on quota or auth errors.
- **In Live mode Gemini is Yuna's voice, not its hands.** Live calls the controller's tools, and the controller's own questions, approvals and results are relayed to Live to be spoken. They're marked as app messages, and an approval relayed by Live only counts if your own transcribed words say yes.
- **Partial transcripts never cause side effects.** Only finalized utterances reach the controller. One exception is safe by design: an input transcript that matches "stop" cancels immediately, because stopping only removes actions.
- **Everything is versioned.** Each task and event carries an id, a `revision` that rises whenever the plan changes, a timestamp, and an `execution_generation` that rises on each correction, stop or replacement. Before every action the gate refuses stale generations or revisions, terminal or paused tasks, duplicate action ids, the wrong tab and disallowed domains.
- **Approvals are bound to what you saw.** Each approval is tied to the task revision, page origin, target element and a hash of the values. It expires after `YUNA_APPROVAL_TTL_SECONDS` (default 120). If anything changes after you approve, Yuna asks again.
- **No blind resubmission.** If a submit isn't confirmed, the task ends as `outcome_unknown` and Yuna checks the page; it never clicks again on its own. A receipt counts only if this task clicked submit.
- **Clicks need a visible tab** (added 12-05 after a live failure). Chrome draws nothing for a hidden page, so a trusted click would hang. Yuna now says "the form's tab isn't showing", waits (stop still works), and carries on once the tab is visible. It launches the browser with `--disable-backgrounding-occluded-windows` so that a merely covered window keeps working.
- **Two Whisper models** (12-05, for latency). The CPU is a laptop i5, where base.en took 2–5 s per clip. The wake check now uses tiny.en (about 0.6 s), and commands use base.en with a 10 s encoder window (about 1.1–1.9 s). A command spoken in the same breath as "Hey Yuna" is re-read by base.en before Yuna acts on it.
- **Wake words are opt-in and local.** "Hey Yuna" or "Eh Yuna" is checked by local Whisper; bare "Yuna" is a separate opt-in. Audio never leaves the machine for wake detection.
- **Loading feedback appears only when it helps.** The looping wings animation appears only if something takes longer than 450 ms, so quick actions don't flicker. With reduced motion it becomes a soft pulse.

## Status

| Area | State |
|---|---|
| Controller, gate, approvals, corrections, stop/pause, receipts | Verified: 30 unit tests plus 4 live e2e scenarios and a Live voice run |
| Local STT, wake phrase | Verified with synthesized speech; **not yet with a real microphone** |
| Desktop shell | Verified: starts, connects, registers Ctrl+Y, maps highlights correctly at 125 % scale on one display. **Capsule interaction with real voice not yet tried by a person.** |
| Gemini Live / reasoning / vision | Verified 12-05 with the real API: Live voice end to end (synthesized speech), corrections, open answers, screen location. **Not yet with a real microphone.** |
| Local models (Ollama), automatic startup, cloud consent | Verified 12-05: 125 agent tests, 28 desktop tests; live: startup reuse path ~1.1 s, cold start of a hidden Ollama ~4 s, quit ≤3 s with Yuna's own Ollama gone, Windows OCR read the screen. **No model downloaded yet, so model speed, VRAM and JSON quality are not measured.** |
| Packaging (`npm run package`) | Not run; would be unsigned |
| Multi-monitor and mixed DPI, Nepali/Hindi | Not tested |

What remains is in [PROGRESS.md](PROGRESS.md).
