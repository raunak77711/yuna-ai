# Local models and one-step startup — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ollama on Windows becomes Yuna's default brain for every reasoning job; Gemini is opt-in per job; the desktop app brings up Docker, the compose stack, Ollama and the model by itself.

**Architecture:** A `Brain` in the agent routes each job (role) to `OllamaProvider` or the existing `Gemini` class by mode; it has the same method names Gemini has today, so `Assistant` and `Controller` swap `self.gemini` for `self.brain`. In the shell, a `Supervisor` runs one single-flight startup sequence with injected process/HTTP functions so it is unit-testable; the home window's existing *AI & providers* tab becomes the model manager.

**Tech Stack:** Python 3.12, FastAPI, httpx, Pydantic (agent); Electron 45, TypeScript, React, zod, `node --test` (shell); .NET 10 `Windows.Media.Ocr` (winhost); Ollama HTTP API.

**Spec:** `docs/superpowers/specs/2026-12-05-local-models-and-startup-design.md`

## Global Constraints

- `YUNA_AI_MODE` default `local`; values `local | hybrid`.
- `OLLAMA_URL` default `http://host.docker.internal:11434` in the agent; the shell talks to `http://127.0.0.1:11434`.
- Roles: `main`, `fast`, `vision`, `embedding`. Gemini-capable roles in Hybrid: `main`, `fast`, `vision`.
- No cross-provider fallback, anywhere. A failed provider call returns the "failed" result of that method.
- Screenshots and page text go to Gemini only after a per-transfer consent (`cloud_consent` event, default deny, 60 s TTL).
- No model weights are downloaded except from `POST /v1/ai/models/pull`, which only the Download button calls.
- Every spawned process uses `windowsHide: true`. Shell stops only processes/services it started.
- Existing gate, approvals, cancellation and both desktop command allowlists are untouched (except adding `ocr.read` to both, typed).

## Review Focus

1. Ollama reachable but the configured model not installed → status `model_missing`, Yuna says "the local model isn't downloaded" (never Gemini). Test: `test_brain_missing_model_no_cloud`.
2. Mode switched local→hybrid→local while running → next call uses the new routing without restart. Test: `test_brain_config_change_applies_live`.
3. Two Supervisor.start() calls at once (login start + second instance) → one Ollama spawn. Test: `start twice spawns once`.
4. Owner already runs Ollama / the stack → reused and not stopped on quit. Test: `does not stop what it did not start`.
5. Local model returns malformed JSON for a plan → treated as no plan, honest reply, no tool runs. Test: `test_ollama_plan_malformed_json`.

---

### Task 1: OllamaProvider

**Files:** Create `services/agent/yuna_agent/ollama.py`; Test `services/agent/tests/test_ollama.py`

**Interfaces — Produces:**
- `class OllamaProvider(base_url: str, timeout_s: float, client: httpx.AsyncClient | None = None)`
- `async status() -> dict` → `{"ok": bool, "version": str, "installed": list[str], "loaded": list[dict], "detail": str}`
- `async structured(model: str, prompt: str, schema: type[BaseModel], images: list[bytes] | None = None) -> BaseModel | None` — `/api/chat`, `stream=false`, `format=schema.model_json_schema()`, `options.temperature=0`; invalid JSON/validation error → `None`.
- `async text(model: str, prompt: str, max_tokens: int, temperature: float) -> str` — raises `ProviderError` on HTTP/timeout.
- `async pull(model: str) -> AsyncIterator[dict]` (proxies `/api/pull` stream), `async unload(model: str)` (`keep_alive: 0`), `async delete(model: str)`, `async warm(model: str)`.
- `class ProviderError(RuntimeError)`.

- [ ] Tests with `httpx.MockTransport`: `test_ollama_structured_parses_schema`, `test_ollama_plan_malformed_json` (returns `None`), `test_ollama_timeout_raises_provider_error`, `test_ollama_status_lists_installed_and_loaded` (`/api/tags` + `/api/ps` + `/api/version`), `test_ollama_locate_sends_base64_image` (request body `messages[0].images[0]` is base64 of the PNG bytes).
- [ ] Run `docker compose --profile test run --rm --build agent-tests` → new tests fail (module missing).
- [ ] Implement. Run tests → pass. Commit `feat(agent): Ollama provider`.

### Task 2: Brain (routing, roles, provenance, cloud consent)

**Files:** Create `services/agent/yuna_agent/brain.py`; modify `config.py` (add `ai_mode`, `ollama_url`, `ollama_timeout_s` default 60, `model_main/fast/vision/embedding` defaults empty); modify `store.py` (`ai_config() -> dict`, `set_ai_config(dict)` stored in the existing preferences table under key `ai_config`, JSON); move `Plan`, `Correction`, `ScreenBox`, `SYSTEM_INSTRUCTION`, prompt-building out of `gemini.py` into `prompts.py` so both providers use the same prompts. Test `tests/test_brain.py`.

**Interfaces — Consumes:** Task 1. **Produces:**
- `class Brain(settings, store, ollama: OllamaProvider, gemini: Gemini, consent: Callable[[str, str], Awaitable[bool]])`
- `available: bool` (main role's provider ready), `status: dict` (`mode`, `roles: {role: {provider, model, ready, detail}}`), `last_provenance: dict` (`provider`, `model`, `ms`).
- Same signatures as today's `Gemini`: `plan(utterance, context, catalogue, push_to_talk=False) -> dict | None`, `answer(question, page_context, task_status) -> str`, `rewrite(text, instruction) -> str`, `resolve_correction(utterance, fields) -> tuple[str, str] | None`, `locate(image_png, query) -> dict | None`, `music_search(query) -> str | None` (Gemini-only role `main`; local → `None`), `transcribe(...)` (local → `None`).
- `config() -> dict`, `async set_config(patch: dict)`, `async refresh()` (re-reads Ollama status; called at startup, every 30 s and after config change).
- Routing: provider = `"gemini"` iff mode == `hybrid` and role in `config["gemini_roles"]` and Gemini configured; else `"ollama"`. `answer` with non-empty page context and `locate` call `consent(kind, summary)` first when provider is Gemini; `False` → the method's refusal result ("I didn't send that.").

- [ ] Tests: `test_brain_local_never_touches_gemini` (FakeGemini raising on any call; every method in local mode), `test_brain_hybrid_uses_only_enabled_roles`, `test_brain_ollama_failure_no_cloud_fallback`, `test_brain_missing_model_no_cloud` (status `model_missing`, `available` false, answer text mentions downloading), `test_brain_cloud_consent_denied_sends_nothing`, `test_brain_config_change_applies_live`, `test_brain_records_provenance`.
- [ ] Run → fail. Implement. Run full agent suite → all pass (existing `test_gemini_config` adapted to `prompts` import). Commit `feat(agent): Brain routes jobs between Ollama and opt-in Gemini`.

### Task 3: Wire Brain into the agent

**Files:** Modify `app.py`, `assistant.py`, `controller.py`, `contracts.py`, `gemini.py`; `docker-compose.yml` (`OLLAMA_URL`); `.env.example`; `scripts/doctor.ps1`. Test `tests/test_ai_routes.py`, update `tests/test_assistant.py`.

**Interfaces — Consumes:** Task 2. **Produces:**
- `Assistant(..., brain, ...)` and `Controller(..., brain)` replace the `gemini` parameter/attribute; every `self.gemini.x` call site uses `self.brain.x`. Gemini Live (`LiveBridge`) and `/v1/voice` transcription keep using the `Gemini` instance, and are refused unless `brain.allows_cloud("live")` / mode is hybrid with that role on.
- New `EventType.cloud_consent` (`{consent_id, kind, summary}`) and `ClientCommand` type `cloud_consent` (`{consent_id, approve}`); `CloudConsent` helper in `brain.py`: pending futures, 60 s TTL → deny; a spoken APPROVE/DENY while a consent is pending resolves it.
- Assistant/controller `say` results carry `provenance` from `brain.last_provenance` in the event payload.
- Routes (token-protected): `GET /v1/ai/status`, `GET /v1/ai/models`, `PUT /v1/ai/config`, `POST /v1/ai/models/pull` (NDJSON stream), `POST /v1/ai/models/unload`, `DELETE /v1/ai/models/{name}`. `/health` and diagnostics report `mode` from Brain.
- Controller `where_is`: after DOM search, if no match, emit `need_screen` whenever the vision role is ready (local or consented Gemini), not only when Gemini is.

- [ ] Tests: `test_ai_status_route_requires_token`, `test_ai_config_roundtrip`, `test_pull_route_streams_progress`, `test_open_request_local_mode_uses_brain` (assistant with FakeBrain answers without Gemini), `test_cloud_consent_spoken_yes_resolves`.
- [ ] Run → fail. Implement. Full agent suite → pass. `docker compose up -d --build agent` and `scripts/doctor.ps1` shows `mode: local`. Commit `feat(agent): local-first routing for planner, answers, rewriting, corrections and vision`.

### Task 4: Local OCR step for screen finding

**Files:** Modify `apps/desktop/native/winhost/Program.cs` (command `ocr.read` → `{lines: [{text, x, y, w, h}]}` of the foreground window or a screen rect via `Windows.Media.Ocr.OcrEngine.TryCreateFromUserProfileLanguages`), `apps/desktop/src/main/desktop.ts` (`'ocr.read': z.object({ hwnd: hwnd.optional() })`), `services/agent/yuna_agent/desktop.py` allowlist, controller/assistant locate path: UIA `uia.find` → `ocr.read` fuzzy text match → vision model. Test: extend `src/main/desktop.test.ts` (`ocr.read` accepted, extra keys refused); agent test `test_locate_prefers_ocr_match_before_vision`.

- [ ] Write tests → fail. Implement; `dotnet build native/winhost -c Release`. Tests → pass. Commit `feat: local OCR before the vision model when finding things on screen`.

### Task 5: Shell Supervisor

**Files:** Create `apps/desktop/src/main/supervisor.ts`, `apps/desktop/src/main/supervisor.test.ts`; modify `package.json` test script; `src/shared/contracts.ts` (`StartupStage`, `StartupState`).

**Interfaces — Produces:**
- `type StageId = 'docker' | 'services' | 'ollama' | 'model' | 'agent'`; `interface StartupStage { id: StageId; state: 'waiting' | 'starting' | 'ready' | 'error' | 'action'; message: string; action?: 'install_docker' | 'install_ollama' | 'download_model' | 'retry' }`.
- `interface SupervisorDeps { run(cmd, args, opts?): Promise<{code, stdout, stderr}>; spawn(cmd, args, env): { pid: number; kill(): void; onExit(cb): void }; fetchJson(url, init?): Promise<any>; exists(path): boolean; sleep(ms): Promise<void>; now(): number }`
- `class Supervisor extends EventEmitter` (`'stages'` event) with `constructor(deps, opts: { repoRoot; mainModel; dockerTimeoutMs = 180_000; ollamaTimeoutMs = 30_000; composeTimeoutMs = 240_000 })`, `start(): Promise<void>` (single-flight), `retry()`, `stop(): Promise<void>`, `stages: StartupStage[]`, `startedOllama: boolean`, `startedServices: boolean`.
- Docker: `docker info --format {{.ServerVersion}}`; launch `%ProgramFiles%\Docker\Docker\Docker Desktop.exe` detached hidden; poll every 2 s. Services: `docker compose -p yuna -f <repoRoot>/docker-compose.yml ps --format json`; any not running/healthy → `up -d --wait --wait-timeout 180 agent stt` (fixtures/ui-preview untouched). Ollama: `GET /api/version`; else spawn `%LOCALAPPDATA%\Programs\Ollama\ollama.exe serve` (or `ollama` on PATH) with env `OLLAMA_HOST=127.0.0.1:11434`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_MAX_LOADED_MODELS=1`; poll. Model: `/api/tags` contains `mainModel` → `POST /api/generate {model, keep_alive: '30m'}` → ready; absent or `mainModel` empty → `action: download_model`.
- Stop: kill own Ollama child; `docker compose -p yuna stop agent stt` only if `startedServices`.

- [ ] Tests (fake deps): `reuses running ollama`, `start twice spawns once`, `launches docker desktop when daemon down`, `docker not installed → error with install action`, `ollama not installed → install_ollama action`, `missing model → download_model, never pulls`, `does not stop what it did not start`, `stops own ollama and services on stop`.
- [ ] `npm test` → fail. Implement. `npm test` + `npm run typecheck` → pass. Commit `feat(desktop): startup supervisor for Docker, Yuna services and Ollama`.

### Task 6: Wire Supervisor + AI settings UI

**Files:** Modify `src/main/main.ts` (create Supervisor on ready before `connectAgent`; `will-quit` awaits `supervisor.stop()` via `event.preventDefault()` then `app.exit()`; IPC `yuna:startup:get`, `yuna:startup:retry`, `yuna:startup:install` (`winget install --id Ollama.Ollama -e --silent` / opens Docker download page), broadcast `yuna:startup` to home + capsule; `nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv,noheader,nounits` for `yuna:gpu`; add `/v1/ai/*` to `AGENT_ROUTES`); `src/preload/preload.ts`; `src/renderer/home/service.ts`; new `src/renderer/home/StartupStrip.tsx` mounted in `home/main.tsx`; capsule "starting" state and provenance label in `components/Capsule.tsx`; cloud-consent card reusing the capsule's question card; rewrite `Ai()` in `settings/panels.tsx`: Mode (Local only / Hybrid + disclosure), Status (Ollama, GPU, loaded models + Unload), Models per role (select from installed), Download (curated choices with sizes + free-text name, progress bar, Cancel), Gemini per-role switches (Hybrid only; existing Gemini connection/keys rows kept below), remove the "falls back to local" row.
- Curated download choices shown with sizes (verified against Ollama's library at implementation time; nothing pre-selected for download).

- [ ] `npm run typecheck`, `npm test`, `npm run build` → pass.
- [ ] Live: quit Docker Desktop and Ollama, `npm start` → strip shows docker → services → ollama → model(download needed) → agent; no console window appears; second launch reuses everything; quit stops only Yuna's children. Record in `docs/validation.md`.
- [ ] Commit `feat(desktop): automatic startup, AI model settings and cloud consent`.

### Task 7: Docs and verification

- [ ] Update `README.md` (Run it), `PLAN.md` decisions/status, `PROGRESS.md`, `docs/troubleshooting.md` (Ollama, host.docker.internal), `THIRD_PARTY_NOTICES.md` (Ollama, MIT).
- [ ] After the owner downloads models: measure VRAM, load time, plan latency, JSON compliance on the planner prompts; record; set defaults in config. Until then, say plainly that models are not yet measured.
- [ ] Commit `docs: local-first models and automatic startup`.
