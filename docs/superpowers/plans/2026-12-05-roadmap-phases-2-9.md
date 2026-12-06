# Roadmap phases 2–9: implementation checklist

Source: the owner's "Local-First Jarvis Assistant" brief (§16 priority list), phase 1 done on `feat/local-models`.
The owner asked (2026-12-05) for every remaining phase in one run, on this branch, without stopping between phases.
Each phase ends with: agent tests (host venv), desktop `npm test` + typecheck, and a commit. Docker tests, build,
packaging and live startup/shutdown checks run at the end.

Constraints carried from the brief and phase 1: no generic command tool; every action typed, validated, permissioned
and audited; web/document content is data, never instructions; nothing is reported done without verification; no
cloud call in Local only; no model weights downloaded without the owner; the existing gate, approvals, cancellation
and winhost allowlist stay.

Shared building block (phase 2, used by 7 and 8): **Confirmations** — a generic yes/no for non-form actions
(recycle a file, add to cart, read the clipboard), with the exact details on a card, a spoken yes/no, a 120 s TTL,
and Stop answering no. Same shape as phase 1's cloud consent.

## Phase 2 — voice: mute, stop, silence, unmute
- [x] Local intents: speech mute ("mute yourself", "be quiet", "stop talking", "shut up", "quiet"), speech unmute
      ("unmute", "speak again", "you can talk"), hide ("hide", "invisible"), shadow ("go into the shadows"), arise
      ("arise", "show yourself", "come back"). System-volume "mute the sound" stays the volume tool.
- [x] Four separate states: speech output muted (new, persisted), microphone muted (tray, existing), speech
      cancelled (one utterance), task cancelled (Stop). Stop also cuts speech at once (`ui` event `stop_speech`).
- [x] Shell: `speechMuted` in Status; Speaker drops speech while muted (captions stay); tray item; home indicator.
- [x] Silence settings: end-of-speech pause (VAD hangover), follow-up listening window, "stop talking after N s
      without a reply" (long answers stop at a sentence boundary). Silence never approves or runs anything.
- [x] Confirmations module (agent) + card (capsule) + `confirm` command.
- [x] Tests: intents, controller routing, confirmations, speech budget (pure TS).

## Phase 3 — tiny floating logo, Arise/Hide
- [x] Orb window: ~56 px, draggable, transparent, never takes focus, position remembered, click = activate.
- [x] Visual states on the orb: hidden, idle, listening, thinking/working, speaking, asking, waiting for approval;
      microphone state always visible (listening / muted / off).
- [x] Resting state setting: tiny logo (default) or fully hidden; auto-return after configurable inactivity.
- [x] "Arise"/"Show yourself" (emerge-from-shadow animation), "Hide"/"Invisible" (fully hidden),
      "Go into the shadows" (to the tiny logo); reduced motion respected. Shortcut stays as backup.

## Phase 4 — browser reading and page understanding
- [x] Browser tools on the Yuna browser (managed profile): open URL, list/switch/close tabs, scroll, find in page,
      read visible content, page structure (buttons, links, inputs, forms), summarise, answer about the page.
- [x] Article extraction (main content, headings/paragraphs kept, nav/ads/boilerplate removed).
- [x] Reading mode: read aloud paragraph by paragraph with local TTS; pause, resume, stop, skip, back; position
      saved locally per document; "continue reading".
- [x] Wikipedia: open a page, extract the body, summary or full reading, follow-up questions.
- [x] Books: local TXT/MD, EPUB (chapters), PDF (pages → chapters) read by the shell under File access, parsed in
      the agent; chapter by chapter; questions about the current chapter; never uploaded.
- [x] Untrusted-content framing in every prompt that carries page/document text.

## Phase 5 — writing into applications
- [x] Email: draft (local model), recipient/subject only when known, open compose (Gmail in the Yuna browser or the
      default mail app via mailto), show the draft, never send.
- [x] X and LinkedIn: draft, open the composer prefilled in the Yuna browser, never publish.
- [x] VS Code + Claude: open VS Code (workspace when named), hand the prompt to the Claude extension through its URI
      handler if installed, else type into the focused editor field; show what was entered; never accept or run.
- [x] A guard: no tool in these flows clicks send/post/publish.

## Phase 6 — reminders
- [x] Local store (SQLite), timezone-aware; parser for "in 30 minutes", "tomorrow at 10 AM", "at 5 pm",
      "on Friday at 3 pm", "every Monday (at 9)", "every day at 8"; ambiguous times are asked, not guessed.
- [x] Scheduler in the agent; Windows notification from the shell + spoken; missed reminders delivered on start.
- [x] Voice: create (read back from the database), list, delete; Settings → Reminders to edit and delete.

## Phase 7 — Daraz shopping
- [x] Search Daraz in the Yuna browser, read listings (name, price, rating, reviews), filter by budget, compare,
      show the top picks, open the chosen product.
- [x] Add to cart only after a Confirmation; never checkout or pay (no tool can click those).
- [x] "Never mind, I don't want to shop now": cancel the shopping lane and close the shopping tab.

## Phase 8 — file and system guard rails
- [x] Typed actions: move file, create folder, recycle (never permanent), read clipboard — each with a Confirmation
      showing the exact path; recursive folder recycle needs a second, separate confirmation.
- [x] Protected paths enforced in winhost and checked in the agent (Windows, Program Files, ProgramData, boot and
      recovery, AppData system config, drive roots, the user profile root).
- [x] Results verified on the filesystem before Yuna says done.
- [x] Every tool: permission level (read / change / destructive) and an audit entry (Settings → Activity).
- [x] Window management: minimise, maximise, restore.

## Phase 9 — one-click Windows packaging
- [ ] First run without scripts: token and key generated into %APPDATA%\Yuna, compose project shipped in resources,
      images built on first start with visible progress, managed browser started by the supervisor.
- [ ] Startup stage for the managed browser; shutdown closes it if Yuna started it.
- [ ] NSIS installer (electron-builder) with winhost, uninstaller (optionally removes containers), logs, diagnostics.
- [ ] Safe update path documented (install over, data in %APPDATA% kept, additive DB migrations).
- [ ] Build the installer and start the packaged app.

## Final verification
- [ ] Agent tests on Windows and in Docker; desktop tests, typecheck, build, package.
- [ ] Startup and shutdown live; Local only contacts no Google host; Hybrid consent and cancellation.
- [ ] Review: no unrestricted control path; security, privacy, reliability, unfinished features listed.
