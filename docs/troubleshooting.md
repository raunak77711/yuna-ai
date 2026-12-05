# Troubleshooting

Start with `powershell -ExecutionPolicy Bypass -File scripts/doctor.ps1`. The shell's log is `%APPDATA%\Yuna\yuna.log`; it records lifecycle facts only, never values or audio.

| Symptom | Cause and fix |
|---|---|
| Capsule says **Offline** | The stack isn't running. Run `scripts/deploy.ps1`; `docker compose ps` should show agent, stt and fixtures as healthy. |
| **Unauthorized** in the capsule | `.env` is missing `YUNA_LOCAL_TOKEN`, or the shell started before setup. Run `scripts/setup.ps1`, then `scripts/deploy.ps1`, and restart the shell. |
| doctor: `browser: not running` | Run `scripts/start-browser.ps1` (Yuna's own profile at `%APPDATA%\Yuna\Yuna Managed Browser`, CDP on 127.0.0.1:9333). Yuna never attaches to your personal Chrome. |
| Yuna says **"The form's tab isn't showing"** | The window is minimised, or another tab is in front. Chrome draws nothing for hidden pages, so clicks can't land. Bring it back and Yuna carries on by itself, or say "stop". If it also happens when the window is merely *covered*, the browser was started without `--disable-backgrounding-occluded-windows`: close the Yuna browser and start it again with the script or the tray. |
| **Ctrl+Space does nothing** | Another app owns it. Settings → General shows the active fallback (Ctrl+Alt+Space or Ctrl+Shift+Space), and the log shows `shortcut … registered`. You can also click the tray icon. The log shows `shortcut tap` or `shortcut held: push-to-talk` for each press. |
| **Ctrl+Space no longer triggers code completion / input-method switching** | Yuna owns the shortcut while running. Choose another in Settings → General. |
| **Push-to-talk heard nothing** | `yuna.log` shows `capsule: ptt: …`. `microphone failed to open (AbortError)` before 2026-12-05 was the worklet/CSP bug (fixed); now check the tray isn't set to **Mute microphone** and Windows privacy allows desktop apps to use the mic. |
| **Yuna can't control apps, volume or typing** | `yuna.log` should show `winhost 1.0.0 ready`. Build it once: `cd apps/desktop/native/winhost; dotnet build -c Release`. Doctor shows the desktop layer in diagnostics. |
| **Typed text looks wrong in an app** | Devanagari and long text are pasted (your clipboard is put back after 0.4 s); short Latin text is typed as keys. Ctrl+Z undoes Yuna's insertion in one step. If an app ignores Ctrl+V, report the app name. |
| **Wrong song played** | Say “त्यो होइन” / “not that one” for another result, or say the artist and title in English. Spoken names are respelled for YouTube, but ASR can still mishear them. |
| "I'm not allowed to fill forms on this site" | The domain isn't in `YUNA_ALLOWED_DOMAINS` (default `localhost,127.0.0.1`). Add it to `YUNA_ALLOWED_DOMAINS` in `.env` (Settings → Permissions shows the current list), then redeploy. |
| Voice is slow | Local Whisper on CPU. Check that nothing else is busy (Task Manager); `WHISPER_THREADS` (default 4) can go up to your core count. Set `WHISPER_MODEL=tiny.en` for speed at some accuracy cost. Redeploy after changing `.env`. |
| "Hey Yuna" isn't recognised | Run Settings → Voice & audio → Test the microphone. It shows exactly what Whisper heard for your voice. Wake is opt-in; check that it's on. |
| Fixtures port clash | 8080 belongs to the Oracle listener on this machine, so fixtures use **8088** (`YUNA_FIXTURES_PORT`). |
| `npm start`: Electron binary missing | npm 11 blocks install scripts. Run `npx install-electron` in `apps/desktop`. |
| Gemini added but doctor says `not configured` | Use `GEMINI_API_KEY=` or `GEMINI_API_KEY_1=`, `_2=` and so on in `.env`; other names aren't read. Redeploy, since `.env` is read only when the container starts. Doctor then shows `key=GEMINI_API_KEY_1 (of 2)` with the chosen models, or the exact error per key. |
| Gemini answers slowly or says "taking too long" | Calls are capped at `GEMINI_TIMEOUT_SECONDS` (10). Doctor shows the reasoning model. `gemini-3.5-flash-lite` with `GEMINI_THINKING_LEVEL=MINIMAL` measured 1.1–1.5 s here; larger models measured 6–25 s. |
| A model "is no longer available to new users" (404) | Google retires models for new keys. Yuna skips models that fail at startup; if you pinned one in `GEMINI_*_MODEL`, clear it or pick another from doctor's list. |
| Cards or Stop/Submit appear for a task you didn't start | The capsule shows whatever the agent is doing, including e2e test runs. A click there acts on that task. Every approval and stop is logged with its source in `docker compose logs agent` and `yuna.log`. |
| The Yuna browser keeps closing | It's a normal Chrome window, so closing it ends it. Reopen it from the tray ("Open the Yuna browser") or with `scripts/start-browser.ps1`. Doctor shows `browser: not running` when it's gone. |
| Overlay ring is off target | Report the `highlight …` lines from `yuna.log` along with the display scale. The mapping was verified at 125 % on one display; other setups are unverified. |
| Leftover `find.exe` using CPU (seen 12-05) | A Git Bash `find / … playwright/index.mjs` from an earlier tooling session was still running. It's unrelated to Yuna; end it in Task Manager. |
