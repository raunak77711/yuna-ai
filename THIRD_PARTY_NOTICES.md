# Third-party notices

Yuna's own code is in `apps/`, `services/`, `scripts/` and `tests/`. The components below are used under their own licences. The versions listed are the ones installed in the images and `node_modules` on 2026-12-05.

## Reference projects

| Project | Version | Licence | How it's used |
|---|---|---|---|
| Clicky, farzaa/clicky | commit e71105c | MIT, © 2026 Farza | Conceptual reference only (hotkey companion, pointing on screen, key kept off the client). No code copied. |
| Browser Use, browser-use/browser-use | 1.0.11, commit f109c38 | MIT, © 2024 Gregor Zunic | Installed in the agent image; `browser_use.domains.DomainRules` is used for domain allow/deny matching. |
| browser-harness | 0.1.14 | MIT | Dependency of Browser Use. |

## Speech

| Component | Version | Licence |
|---|---|---|
| faster-whisper | 1.2.1 | MIT |
| CTranslate2 | 4.9.2 | MIT |
| Whisper model weights `base.en`, `tiny.en` (OpenAI; CTranslate2 conversions via faster-whisper, downloaded at image build) | — | MIT |
| Silero VAD (bundled with faster-whisper) | — | MIT |
| ONNX Runtime | 1.32.0 | MIT |
| PyAV | 19.0.2 | BSD-3-Clause |
| tokenizers / huggingface-hub | 0.23.3 / 2.6.0 | Apache-2.0 |
| NumPy | 2.5.5 | BSD-3-Clause (with bundled MIT, 0BSD, Zlib, CC0 parts) |

## Agent

| Component | Version | Licence |
|---|---|---|
| google-genai (Gemini SDK) | 2.34.0 | Apache-2.0 |
| FastAPI | 0.165.1 | MIT |
| Uvicorn | 0.55.0 | BSD-3-Clause |
| HTTPX | 0.29.0 | BSD-3-Clause |
| websockets | 15.0.1 | BSD-3-Clause |
| Pydantic | 2.14.x | MIT |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| pypdf (reading PDF books and documents) | 7.2.0 | BSD-3-Clause |
| tzdata (time zones for reminders) | 2026.6 | Apache-2.0 |
| Python (python:3.12-slim image) | 3.12 | PSF |

## Desktop

| Component | Version | Licence |
|---|---|---|
| Electron (includes Chromium and Node.js, which carry their own notices in the Electron distribution) | 45.6.1 | MIT |
| React, React DOM | 19.3.1 | MIT |
| Vite, @vitejs/plugin-react | 8.4.1, 6.3.1 | MIT |
| zod | 4.6.7 | MIT |
| ws | 8.23.1 | MIT |
| esbuild | 0.28.2 | MIT |
| TypeScript | 7.0.2 | Apache-2.0 |
| electron-builder | 26.18.0 | MIT |
| Motion (motion/react), animation in the home window | 15.0.1 | MIT |
| lucide-react, icons in the home window | 1.88.0 | ISC |
| .NET 10 runtime and Windows Desktop runtime (bundled with `yuna-winhost` in the installer; self-contained publish) | 10.0 | MIT (dotnet/runtime, dotnet/wpf) |
| NSIS (installer and uninstaller, via electron-builder) | 3.0.4 | zlib/libpng |

## Local models

| Component | Version | Licence | How it's used |
|---|---|---|---|
| Ollama | 0.40.21 (installed with winget, not bundled) | MIT | Runs local models on Windows; Yuna talks to its HTTP API on 127.0.0.1:11434. |
| Qwen3, Qwen3-VL (suggested in Settings → AI) | — | Apache-2.0 | Downloaded only when you press Download; not shipped with Yuna. |
| nomic-embed-text (suggested) | — | Apache-2.0 | Same. |
| Windows.Media.Ocr | Windows 11 | Windows component | On-device text recognition in `yuna-winhost`. |

## Services and fonts

- **Google Chrome** is launched, not bundled, under Google's terms.
- **Gemini API** use, once configured, falls under Google's API terms.
- **Segoe UI Variable** is a Windows system font. It's referenced by name, not shipped.

The full licence texts are in each package (`node_modules/<pkg>/LICENSE`, or `pip show -f <pkg>` in the containers) and in `clicky/LICENSE` and `browser-use/LICENSE`.
