<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/banner-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/media/banner-light.svg" />
  <img src="docs/media/banner-dark.svg" width="100%" alt="Yuna AI. Your computer. Just ask. A voice-first assistant for Windows 11 that hears what you want, does it on your computer, and shows you every step." />
</picture>

<br/>

<a href="https://raunak77711.github.io/yuna-ai/"><img alt="Open the web demo" src="https://img.shields.io/badge/open_the_web_demo-%E2%86%92-d9c7a3?style=for-the-badge&labelColor=141414" /></a>
<a href="https://github.com/raunak77711/yuna-ai/actions/workflows/deploy.yml"><img alt="Website deploy status" src="https://img.shields.io/github/actions/workflow/status/raunak77711/yuna-ai/deploy.yml?branch=main&style=for-the-badge&label=website&labelColor=141414&color=9fd8b4" /></a>

<img alt="Windows 11" src="https://img.shields.io/badge/Windows_11-141414?style=flat-square&logo=windows11&logoColor=white" />
<img alt="Electron 45" src="https://img.shields.io/badge/Electron_45-141414?style=flat-square&logo=electron&logoColor=9FEAF9" />
<img alt="React 19" src="https://img.shields.io/badge/React_19-141414?style=flat-square&logo=react&logoColor=61DAFB" />
<img alt="Python and FastAPI" src="https://img.shields.io/badge/Python_·_FastAPI-141414?style=flat-square&logo=python&logoColor=FFD43B" />
<img alt=".NET 10" src="https://img.shields.io/badge/.NET_10-141414?style=flat-square&logo=dotnet&logoColor=white" />
<img alt="Gemini Live" src="https://img.shields.io/badge/Gemini_Live-141414?style=flat-square&logo=googlegemini&logoColor=8E75FF" />
<img alt="Ollama" src="https://img.shields.io/badge/Ollama-141414?style=flat-square&logo=ollama&logoColor=white" />
<img alt="faster-whisper" src="https://img.shields.io/badge/faster--whisper-141414?style=flat-square&logo=openai&logoColor=white" />
<img alt="Docker Compose" src="https://img.shields.io/badge/Docker_Compose-141414?style=flat-square&logo=docker&logoColor=2496ED" />

<br/><br/>

<b><a href="#whats-new">What’s new</a></b> &nbsp;·&nbsp;
<b><a href="#commands">Commands</a></b> &nbsp;·&nbsp;
<b><a href="#from-words-to-actions">How it works</a></b> &nbsp;·&nbsp;
<b><a href="#run-it">Run it</a></b> &nbsp;·&nbsp;
<b><a href="#settings-file-env">.env</a></b> &nbsp;·&nbsp;
<b><a href="#architecture">Architecture</a></b> &nbsp;·&nbsp;
<b><a href="#safety">Safety</a></b> &nbsp;·&nbsp;
<b><a href="#known-limits">Known limits</a></b>

</div>

<br/>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/glance-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/media/glance-light.svg" />
  <img src="docs/media/glance-dark.svg" width="100%" alt="At a glance: Ctrl + Space brings her up from any app. Local only by default: nothing goes to Google. English and नेपाली, or both in one sentence. Over 1,260 agent and desktop tests, all passing." />
</picture>

<br/><br/>

Yuna understands **English, नेपाली and both mixed in one sentence**. She opens and switches apps, plays music, changes the volume, finds and opens your files, types or tidies text into whatever app you’re in, answers weather, currency and encyclopedia questions, and fills web forms.

You say what you want (*“fill this form using my profile”*) and Yuna does it in a browser you can watch. She asks only what she can’t know, takes spoken corrections mid-task (*“Computer Science. Actually, choose the spring intake.”*), shows you exactly what will be sent, submits only after you approve, and confirms the result from the page itself.

<div align="center">
<br/>
<img src="docs/media/hero.gif" width="92%" alt="Yuna's home window: the headline 'Your computer. Just ask.' fades in word by word" />
<br/>
<sub>The home window, recorded from the <a href="https://raunak77711.github.io/yuna-ai/">web demo</a>. The web demo has no agent behind it, so it shows as not connected.</sub>
<br/><br/>
</div>

> [!NOTE]
> **Status, 2026-12-16.** Everything listed below is built and covered by tests: 1,142 agent and 110 desktop tests passed at the last full run, and the desktop suite now has 121. Most features were also run for real on one Windows 11 PC, including Spotify playback, clicking buttons found by sight, and building the installer.
>
> **Still waiting for a person to try:** the wake word, barge-in and Nepali-English dictation with a real microphone; Gemini Live with the newest tools; and the installer on a clean machine. The full list is in [Known limits](#known-limits), and the measurements are in [docs/validation.md](docs/validation.md).

<br/>

## What’s new

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/whats-new-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="docs/media/whats-new-light.png" />
  <img src="docs/media/whats-new-dark.png" width="100%" alt="The home window's What's new section, 'She shows you, too.': her own cursor, glass zoom, drawing board and 3D models, then research, Word and PDF files, camera countdown, publishing, asking first, everyday tools, one voice at a time and stop from anywhere" />
</picture>

<details>
<summary><b>Every new feature, in words</b></summary>

<br/>

<table>
<tr>
<td width="50%" valign="top">

🙋 **“May I, from now on?”**<br/>
When a permission is off, she asks you for it instead of saying she can’t. Say *yes* and it stays on until you say *turn off file access* (or camera, screen access).

</td>
<td width="50%" valign="top">

🖱️ **Her own cursor**<br/>
*“Show me where the search box is”* flies Yuna’s cursor to it and boxes it. Your mouse doesn’t move. It also appears when she presses something in an app.

</td>
</tr>
<tr>
<td valign="top">

🔍 **Glass zoom**<br/>
A glass lens, six numbered sections, and *“magnify the search box”*.

</td>
<td valign="top">

✏️ **Drawing board**<br/>
Shapes, diagrams and step-by-step explanations, drawn and narrated.

</td>
</tr>
<tr>
<td valign="top">

🧊 **3D models**<br/>
*“Show me a 3D model of a rocket.”* Drag to turn it, scroll to zoom, click a part for its name.

</td>
<td valign="top">

🔎 **Background research**<br/>
*“Research solar panels.”* She works while you carry on and saves a Word report with its sources (Google search with Gemini, otherwise Wikipedia).

</td>
</tr>
<tr>
<td valign="top">

📄 **Word and PDF files**<br/>
*“Write a PDF about healthy sleep.”* Saved in `Documents\Yuna`, then opened for you.

</td>
<td valign="top">

📸 **Camera countdown**<br/>
*“Take a photo with the camera”*: opens the Windows Camera app, counts 3, 2, 1 and presses the shutter.

</td>
</tr>
<tr>
<td valign="top">

📣 **Publishing for you**<br/>
Uses your exact words for short posts, asks what to say when you haven’t said, reads the draft aloud, and presses **Post** after your yes. Email is drafted; sending it stays your click.

</td>
<td valign="top">

💬 **Messages and chats**<br/>
WhatsApp and Discord messages, and your Instagram, Facebook, LinkedIn, X or Gmail inbox. Signing out of a site after a yes.

</td>
</tr>
<tr>
<td valign="top">

⏱️ **Everyday**<br/>
Timers, reminders, to-dos, a today widget, Spotify, Windows Magnifier.

</td>
<td valign="top">

🗣️ **One voice at a time**<br/>
Gemini and the local voice no longer talk over each other, and the local voice is a softer woman’s voice (*Bella*, changeable in Settings).

</td>
</tr>
<tr>
<td colspan="2" align="center">

🛑 **Stop from anywhere** &nbsp; <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>X</kbd> stops speech, tasks, the zoom and the drawing board.

</td>
</tr>
</table>

</details>

<sub>The four pictures at the top of the screenshot are illustrations in the home window, not screen recordings.</sub>

<br/>

## Commands

Say these or type them. You don’t need the exact words when Gemini or a local model is connected.

| | Area | Try |
|:-:|---|---|
| 🪟 | **Apps and windows** | *open Spotify* · *switch to Calculator* · *close this window* · *what’s open* |
| 🎵 | **Music and volume** | *play Pearls by Sade on Spotify* · *pause* · *next song* · *volume down* |
| ⏱️ | **Time** | *set a timer for 10 minutes* · *remind me tomorrow at 10 to call the bank* · *add milk to my to-do list* · *show the widget* |
| 🔍 | **Zoom** | *magnify this* · *place the zoom* · *section 2* · *middle* · *magnify the search box* · *zoom in more* · *stop zooming* · *turn on the magnifier* |
| 🖱️ | **Point** | *show me where the search box is* · *where is the send button* · *click the download button* |
| ✏️ | **Draw** | *draw a star* · *explain how rain works with a drawing* · *draw a 3D cube* · *show me a 3D model of a rocket* · *close the board* |
| 🔎 | **Research and documents** | *research solar panels* · *what are you researching* · *stop the research* · *write a PDF about healthy sleep* · *write a document about bees* |
| 💬 | **Messages** | *send hi to Mom on WhatsApp* · *message Ram saying I’m late* · *open my Instagram chats* |
| 📣 | **Posts and email** | *post hi on LinkedIn* · *write a LinkedIn post about my new job* · *improve the post* · *post it* |
| 🌐 | **Forms and web** | *fill this form using my profile* · *what’s on this page* · *open the third one* · *help me sign in* · *log me out of Instagram* |
| 🖥️ | **Screen** | *what’s on my screen* · *what does this error mean* · *watch this window* · *screenshot this window* |
| 📸 | **Camera** | *take a photo with the camera* · *open the camera* · *take a photo* |
| 📁 | **Files and typing** | *find my latest presentation* · *type: see you soon* · *take a screenshot* |
| 🔐 | **Permissions** | *turn off file access* · *turn on the camera* |
| 🙈 | **Hide** | the eye button on the widget hides and silences her until you say *Yuna* |
| 📦 | **Push a project** | *push the yuna ai folder to github* (shows what will go, asks first) |
| ✋ | **Stop** | *stop* · *रोक* · <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>X</kbd> |

> [!TIP]
> Anything that sends, posts, buys, deletes or uploads still shows you exactly what and waits for a yes. Drawings beyond simple shapes are written by your AI model, so their quality depends on it: Gemini draws far better than a small local model. A website can change its buttons; when Yuna can’t confirm something happened, she says so.

<details>
<summary><b>More things to say, in English, नेपाली and both</b></summary>

<br/>

| | You say | Yuna |
|:-:|---|---|
| 🎵 | *“Play Pearls by Sade”* | Opens YouTube in her browser and plays it out loud |
| 🔉 | *“Volume अलि कम गर न”* | Turns the Windows volume down a little |
| 🪟 | *“Spotify खोल”* | Opens Spotify |
| 🎧 | *“Play Blinding Lights by The Weeknd on Spotify”* | Searches, picks that exact song (not a cover or remix), presses play and says “Playing…” only when Windows reports it playing. Sign-in pages and ads are reported, never worked around |
| 🧠 | *“Remember how you did that”*, later *“run … workflow with Despacito”* | Saves the finished task as steps with parameters (never credentials, never anything that sends or types) and replays it, stopping at the first step that doesn’t verify |
| 🔁 | *“त्यो होइन, अर्को गीत”* | Not that one: plays the next song |
| 📁 | *“Find my latest presentation”* | Finds and opens your newest deck |
| 🌦️ | *“आज Kathmandu को weather कस्तो छ?”* | Asks Open-Meteo for today’s weather |
| 📝 | *“Fill this form using my profile”* | Fills it, asks what’s missing, waits for your approval |
| 📺 | *“What videos are on this page?”* then *“open the third one”* | Reads them in order, then opens it |
| ↕️ | *“Keep scrolling”*, *“slower”*, *“pause”* | Moves through short videos until you say stop |
| 🖱️ | *“Click the download button”* | Finds it by name; asks once per website |
| 📎 | *“Upload my latest PDF”* | Confirms the file, attaches it, does not submit |
| 🖥️ | *“What’s on my screen?”* | Reads the window on this PC |
| 📷 | *“Open the camera”* then *“take a photo”* | Asks first; saves only when you say so |
| ✋ | *“Stop”* / *“रोक”* | Cancels anything, immediately |

What she understands instantly, with no model and no internet: [docs/offline-commands.md](docs/offline-commands.md).

</details>

<br/>

## From words to actions

One sentence becomes a sequence of steps, each one checked. *“Hey Yuna, play Pearls by Sade”*: Yuna listens, works out what you mean, opens YouTube in her own browser, finds the song, **checks on the page that it’s actually playing**, and only then tells you it’s done.

<p align="center">
  <img src="docs/media/words-to-actions.gif" width="100%" alt="Scroll-driven walkthrough: Listens, Understands, Opens YouTube, Finds the song, Verifies playback, Responds" />
</p>

<p align="center"><sub>The home window’s <i>From words to actions</i> section (an illustration, labelled as one in the app). The desktop app also has a <b>Live</b> mode that sends a real request and shows each real step as it happens.</sub></p>

<br/>

## The floating assistant

<table>
<tr>
<td width="44%" valign="top">
<img src="docs/media/assistant-states.gif" width="100%" alt="The floating assistant cycling through its states: resting, listening, thinking, working, speaking, a question, a correction, an approval and a receipt" />
</td>
<td valign="top">

**Tap <kbd>Ctrl</kbd> + <kbd>Space</kbd>** from any app and Yuna appears without taking focus. **Hold it, speak, let go** to push-to-talk.

- 🎙️ **Listens** with live voice levels, in English, नेपाली or both.
- ⚙️ **Works** in the open: each step is named while it runs.
- ❓ **Asks one thing at a time** when information is missing, with choices when the field has options.
- ✍️ **Takes corrections** mid-task and updates only what changed.
- 👀 **Shows what will be sent** before anything consequential, and waits for *“submit”*.
- ✅ **Confirms from the page**: a receipt counts only once it’s read off the site itself.

With a text box focused, push-to-talk **types** your words there instead (fillers removed, never sent).

<sub>Recorded from the component gallery with mock data. Nothing in it is a real task.</sub>

</td>
</tr>
</table>

<br/>

## What Yuna can do

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/capabilities-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="docs/media/capabilities-light.png" />
  <img src="docs/media/capabilities-dark.png" width="100%" alt="Capabilities, 'More than a conversation': computer control, screen intelligence, browser automation, natural voice, adaptive assistance, memory and workflows, intelligent execution, each marked available" />
</picture>

<br/><br/>

## Speak naturally

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/voice-section-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="docs/media/voice-section-light.png" />
  <img src="docs/media/voice-section-dark.png" width="100%" alt="Speak naturally, Yuna understands: an example conversation in mixed English and Nepali, next to natural conversation, context, mixed language, corrections, clarification and interruption" />
</picture>

<br/><br/>

## Your computer stays yours

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/privacy-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="docs/media/privacy-light.png" />
  <img src="docs/media/privacy-dark.png" width="100%" alt="Privacy and control: microphone status, permissions, stop means stop, approval before anything consequential, memory you manage, activity you can see, and what stays on this computer versus what Hybrid mode may send to Gemini" />
</picture>

<br/><br/>

## Settings, all in one place

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/settings-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="docs/media/settings-light.png" />
  <img src="docs/media/settings-dark.png" width="100%" alt="The settings sheet open on Voice and audio, with the other tabs listed: General, AI and providers, Permissions, Profile, Memory, Today, Reminders, Workflows, Activity, Appearance and access, Diagnostics, About" />
</picture>

Settings are a sheet inside the home window (the gear in the top bar, or <kbd>Ctrl</kbd> + <kbd>F</kbd> once it’s open to search every setting). Controls that aren’t implemented yet are shown disabled, with the reason. **API keys never reach this window:** you can paste a Gemini key in Settings → AI, and afterwards the window only learns whether one is saved.

<br/>

## Architecture

```mermaid
flowchart LR
    you(("🗣️ You<br/>Ctrl+Space"))

    subgraph host["Windows 11 host"]
        direction TB
        shell["<b>Electron shell</b><br/>home · capsule · overlay · tray<br/><i>sandboxed renderers, strict CSP</i>"]
        main["<b>Main process</b><br/>holds the local token<br/>zod-validated IPC + route allowlist"]
        winhost["<b>yuna-winhost.exe</b><br/>apps · windows · volume · files · typing<br/><i>typed allowlist, no shell</i>"]
        chrome["<b>Managed Chrome</b><br/>its own profile<br/>CDP on 127.0.0.1:9333"]
    end

    subgraph docker["Docker Compose"]
        direction TB
        agent["<b>agent</b> (FastAPI) :8765<br/>router · controller · permission gate<br/>store (SQLite, AES-GCM) · Gemini bridge"]
        stt["<b>stt</b><br/>faster-whisper · Kokoro voice<br/>commands + wake word"]
        fixtures["<b>fixtures</b> :8088<br/>fictional demo sites"]
    end

    ollama["🧠 <b>Ollama</b><br/>local models, on this PC"]
    cloud["☁️ <b>Gemini</b> (Hybrid only)<br/>Live voice · reasoning · vision"]
    apis["🌐 Open-Meteo · Frankfurter<br/>Currency-api · Wikipedia"]

    you --> shell
    shell <-->|preload bridge| main
    main <-->|WS + HTTP, bearer token| agent
    main -->|typed commands| winhost
    agent -->|CDP| chrome
    agent --> stt
    agent --> ollama
    agent -.->|API key never leaves the agent| cloud
    agent -.-> apis
    chrome --> fixtures
```

| Part | Where | Runs as |
|---|---|---|
| Desktop shell: home window (introduction, live activity, all settings), floating capsule, overlay ring, tray, Ctrl+Space | [apps/desktop](apps/desktop) | Electron app on the host |
| Windows helper: apps, windows, volume, media keys, files, typing, UI Automation (typed commands only, no shell) | [apps/desktop/native/winhost](apps/desktop/native/winhost) | `yuna-winhost.exe`, started by the shell |
| Agent: assistant router (local fast path + model planner), task controller, permission gate, browser control, YouTube, Nexus APIs, profile and memory store, Gemini bridge | [services/agent](services/agent) | Docker (`agent`, 127.0.0.1:8765) |
| Local speech: faster-whisper (command + wake models) and the offline voice | [services/stt](services/stt) | Docker (`stt`, internal only) |
| Demo sites (fictional college, volunteer form, test shop) | [services/fixtures](services/fixtures) | Docker (`fixtures`, 127.0.0.1:8088) |
| UI preview: the home page (offline) and every capsule state with mock data, viewable in any browser | [apps/desktop/Dockerfile.preview](apps/desktop/Dockerfile.preview) | Docker (`ui-preview`, http://localhost:8089) |
| Managed browser (separate Chrome profile) | [scripts/start-browser.ps1](scripts/start-browser.ps1) | Chrome on the host, CDP on 127.0.0.1:9333 |

Design and decisions: [PLAN.md](PLAN.md) · [docs/architecture.md](docs/architecture.md) · [docs/design.md](docs/design.md) · [docs/voice-models.md](docs/voice-models.md) · [docs/offline-commands.md](docs/offline-commands.md) (what she understands instantly, with no model or internet). If something breaks, see [docs/troubleshooting.md](docs/troubleshooting.md).

<br/>

## Run it

<table>
<tr>
<td width="33%" valign="top" align="center">

### 1 · Install

Run `Yuna-Setup-<version>.exe`.<br/>
Per-user, no administrator rights.

</td>
<td width="33%" valign="top" align="center">

### 2 · Start

The home window walks through<br/>Docker → services → Ollama → agent.

</td>
<td width="33%" valign="top" align="center">

### 3 · Ask

Tap <kbd>Ctrl</kbd> + <kbd>Space</kbd> and say<br/>*“open Spotify”*.

</td>
</tr>
</table>

### Install (no scripts)

Needs **Windows 11**, **Docker Desktop** and **Google Chrome** (or Edge). **[Ollama](https://ollama.com)** can be installed from Yuna’s first-run screen. An NVIDIA GPU is used if present (tested on an RTX 4060, 8 GB).

1. Run `Yuna-Setup-<version>.exe` (built with `npm run package` in `apps/desktop`; per-user, no administrator rights). It installs the app, the Windows helper (self-contained, no .NET install needed) and Yuna’s service definitions.
2. Start Yuna. On first start she creates her settings file, `%APPDATA%\Yuna\.env`, with a fresh local token and data-encryption key. Existing values in that file are never replaced.
3. The home window walks through the startup steps: **Docker** → **Yuna services** → **Ollama** → **Agent** → **Local model** → **Yuna browser**. The one-time **Set up** of Yuna’s services downloads about 2 GB (Python packages and the English Whisper speech models) and runs only when you press it; progress is shown step by step. Choose and download a local model in Settings → AI. Nothing is downloaded by itself.
4. The Yuna browser starts in the background, with no window, using its own profile. It opens a window when Yuna or you open a page, and Yuna closes it on quit if she started it.

**Update:** run the newer installer over the old one. Settings, saved data (Docker volume `yuna_yuna-data`), Docker images and models are kept; the service definitions are replaced, and after an update press **Set up** again if the startup steps ask for it. The database only gains tables and columns (additive migrations), so data written by an older version stays readable.

**Uninstall:** Windows Settings → Apps → Yuna. It asks two separate questions (both default to *No*): remove Yuna’s containers and images from Docker, and delete her saved data and settings. Docker Desktop, Ollama and downloaded models are separate programs and are never removed. `Yuna.exe --quit` quits a running Yuna cleanly from a script.

> [!IMPORTANT]
> If you used the scripts below before installing, copy the repository’s `.env` to `%APPDATA%\Yuna\.env` **before** the installed Yuna’s first start. Otherwise she creates a new data key, and the agent can’t read memory and reminders saved with the old one. The old data isn’t destroyed: putting the old `.env` back makes it readable again.

### From the source (development)

Needs, in addition, **Node 22+** and the **.NET 10 SDK**.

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

After the first `deploy.ps1`, **you only start Yuna.** On launch she checks, in order, Docker Desktop (started quietly if it’s closed), her agent and speech containers (`docker compose up` without rebuilding), Ollama (started hidden if it isn’t running), and the local model (loaded onto the GPU). The home window shows each step and what to do if one fails. Nothing she didn’t start is stopped when you quit. *Launch on startup* in Settings → General starts her with Windows.

**Choose a model once:** Settings → AI lists the suggested models with their download sizes, next to how much of your GPU’s memory is free. Yuna never downloads a model by herself; press **Download**, then pick it for *Main reasoning*. Mode **Local only** (the default) sends nothing to Google. **Hybrid** lets Gemini do only the jobs you switch on, and still asks before any screenshot or page text leaves the PC.

**Tap <kbd>Ctrl</kbd> + <kbd>Space</kbd>** to show or hide Yuna. **Hold <kbd>Ctrl</kbd> + <kbd>Space</kbd>**, speak, and let go for push-to-talk: with a text box focused, your words are typed there (fillers removed, never sent); otherwise they’re a command. If another app owns Ctrl+Space, Yuna falls back to Ctrl+Alt+Space, then Ctrl+Shift+Space, and Settings shows which one is active.

> [!TIP]
> While Yuna runs, Ctrl+Space no longer reaches other apps (for example code completion in VS Code). Pick another shortcut in **Settings → General** if you need it. Ctrl+Y (Redo everywhere) is deliberately unused.

Try *“Fill this form using my profile”* on http://localhost:8088/college/apply. Say *“Stop”* or *“रोक”* to cancel anything. The tray has separate **Hide**, **Cancel**, **Mute microphone** and **Quit**.

**Deploy after every change:** `scripts/deploy.ps1` rebuilds only what changed. A redeploy takes about 6–25 s. `scripts/doctor.ps1` re-runs diagnostics on its own.

<details>
<summary><b>The home window</b></summary>

<br/>

`npm start` opens Yuna’s home: one page that introduces her, shows what she can do, and is also the control centre. Its sections are the hero (with a **Talk to Yuna** button that summons the real assistant), *From words to actions* (a scroll-driven **Preview**, clearly labelled as an illustration, and a **Live** mode that sends a real command to the agent), capabilities, *What’s new* (the cursor, zoom, drawing board, 3D models and the rest, with what to say for each), the shortcut keyboard with separate Stop, Mute, Hide and Quit, the conversation and privacy sections, and **Activity** (*Yuna, right now*: the same live state, voice levels and pending questions as the floating capsule).

- Closing the home window doesn’t quit Yuna; she stays in the tray and Ctrl+Space keeps working. The tray’s **Open Yuna**, **Settings…** and **Activity…** reopen it.
- Start without the home window: turn on *Start minimized* in Settings → General, or launch with `--hidden` (what *Launch on startup* uses). `--settings=memory` (or any tab) opens straight to that tab.
- Build only: `npm run build` (main + preload with esbuild, renderers with Vite into `dist/`), then `npx electron .`. `npm run package` makes the unsigned Windows installer (`release/Yuna-Setup-<version>.exe`); `npm run package:dir` the unpacked app only.
- The previous UI (old settings window, dev component page) is kept in `.backup-ui-2026-12-05/` and isn’t built.

</details>

<details>
<summary><b>Gemini</b></summary>

<br/>

Paste a key in Settings → AI (encrypted on this computer, used at once), or put it in `.env` as `GEMINI_API_KEY=…`, or several as `GEMINI_API_KEY_1`, `_2` and so on; the next key takes over on quota or auth errors. After changing `.env`, run `scripts/deploy.ps1`. At startup the agent lists the models each key can use, picks from a measured preference list (or the models you set in `.env`), and smoke-tests the reasoning model. Doctor shows which key variable and which models are in use. The service never gives a key back: a window only learns whether one is saved.

</details>

<details>
<summary><b>The website (web demo)</b></summary>

<br/>

<https://raunak77711.github.io/yuna-ai/> is the home window built as a static site (`npm run build:pages` in `apps/desktop`, output `dist/pages`). [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) builds and deploys it on every push to `main` that touches the renderer or brand assets. It has no backend: no agent, Gemini, microphone, memory or computer control. The page says so in a “Web demo” banner, and every live control is disabled. The component gallery is at [`/yuna-ai/preview.html`](https://raunak77711.github.io/yuna-ai/preview.html). The desktop build (`npm run build`) is unchanged and still uses relative paths for `file://`.

</details>

<details>
<summary><b>The pictures in this README</b></summary>

<br/>

The banner and the strip under it are drawn by [`scripts/readme-art.py`](scripts/readme-art.py) (SVG, dark and light). The section pictures are screenshots of the web demo in both themes; the GIFs were recorded from it.

</details>

<br/>

## Settings file (.env)

Yuna keeps her secrets in a `.env` file that is **never committed**. The installed app creates it for you at `%APPDATA%\Yuna\.env`; from source, run `scripts/setup.ps1`. Every option is explained in [`.env.example`](.env.example).

```ini
YUNA_LOCAL_TOKEN=          # made for you: the app and Yuna's service share it
YUNA_DATA_KEY=             # made for you: encrypts your saved profile
YUNA_AI_MODE=local         # local, or hybrid to let Gemini do the jobs you switch on
GEMINI_API_KEY=            # optional; you can also paste it in Settings → AI
YUNA_MODEL_MAIN=           # for example qwen3:8b
OLLAMA_URL=                # where your local models run
WHISPER_MODEL=small        # local speech recognition
YUNA_ALLOWED_DOMAINS=localhost,127.0.0.1
```

<br/>

## Tests

```powershell
# agent: assistant routing (EN/NE/mixed), page control, permissions, stop/supersede, controller, Gemini
docker compose --profile test run --rm --build agent-tests

# real headless Chrome on this PC (needs services/agent's requirements)
python -m pytest services/agent/tests/test_live_browser.py

# end to end against the demo sites (also: volunteer, stop, gemini)
Get-Content tests/e2e/drive.py -Raw | docker compose exec -T agent python - college

# desktop: allowlist, path rules, pictures, supervisor; then the types
cd apps/desktop; npm test; npm run typecheck

# every capsule state, light and dark
npm run screenshots
```

Live voice: [docs/validation.md](docs/validation.md) (`tests/e2e/live_voice.py` streams synthesized speech through Gemini Live).

The end-to-end runs drive the real agent, the real managed Chrome and the demo sites over the same WebSocket protocol the shell uses. A fixture-side verifier then confirms what was actually received.

<br/>

## Safety

<table>
<tr>
<td width="50%" valign="top">

🌐 **You choose the sites**<br/>
Yuna can open and read websites in her own browser profile. Before she first clicks or types on one she asks (except the allowed domains, default `localhost`, `127.0.0.1`); uploading is asked separately. Remove or block a site in Settings → Permissions. She never copies your personal Chrome profile or its cookies.

</td>
<td width="50%" valign="top">

✅ **You approve**<br/>
Submitting, posting, paying, deleting, uploading and consent checkboxes always need your approval. An approval covers exactly the values you were shown, on that page, and expires after 120 s. Page text can’t approve anything.

</td>
</tr>
<tr>
<td valign="top">

✋ **Stop means stop**<br/>
“Stop” cancels immediately, and nothing more is sent to the page after it.

</td>
<td valign="top">

🔐 **Encrypted at rest**<br/>
Profile values are encrypted (AES-GCM). Saved workflows contain steps, never values or credentials.

</td>
</tr>
<tr>
<td valign="top">

🏠 **Local only**<br/>
All ports bind to 127.0.0.1. The agent refuses any request that carries a web `Origin` and needs a local token, which only the shell holds.

</td>
<td valign="top">

🧪 **Fictional demos**<br/>
The demo sites are fictional. Nothing here submits a real application or order.

</td>
</tr>
<tr>
<td valign="top">

🪟 **Typed Windows actions**<br/>
Windows actions go through a typed allowlist twice (agent and shell, with per-command argument schemas). There is no “run a command” tool. Yuna never presses Enter after typing, never types into password fields, refuses to type over a large selection, and keeps her own pastes out of clipboard history (your clipboard is restored afterwards).

</td>
<td valign="top">

🙋 **Permissions**<br/>
If a switch in Settings → Permissions is off, she asks before anything else happens. Only your own yes turns it on. Apps you block in Settings are never opened, typed into, clicked or read.

</td>
</tr>
<tr>
<td colspan="2" valign="top">

🧠 **Opt-in memory**<br/>
Yuna remembers only what you ask her to (*“remember my favourite song…”*), encrypted, listed and deletable in Settings → Memory.

</td>
</tr>
</table>

<br/>

## Known limits

Said plainly, so nothing here surprises you. The running list is in [PROGRESS.md](PROGRESS.md).

| | Area | What to know |
|:-:|---|---|
| 🎙️ | **Real voices** | The wake word, barge-in, echo cancellation with speakers and Nepali-English dictation have been tested with synthesized speech, not yet by a person at a microphone. |
| 🔤 | **Nepali by voice** | With `WHISPER_MODEL=auto`, local speech recognition picks a model to suit your hardware; the large Nepali model needs a 6 GB+ GPU and that path hasn’t been run yet. Typed Nepali and mixed commands work everywhere. The offline Nepali voice is weak and Hindi-leaning. |
| ☁️ | **Gemini Live** | Verified against the real API with synthesized speech, but not with the newest tools or a real microphone. |
| 🌐 | **Real websites** | Browser control was built and tested on local test pages; YouTube, Shorts, TikTok and LinkedIn change often and may need fixes. |
| 🎨 | **Drawings and vision** | Anything beyond simple shapes, and “what does this picture show”, depends on your model. No vision model is downloaded for you. |
| 📦 | **Installer** | Unsigned, so Windows SmartScreen warns on first run. Installed and run on the development PC, not yet on a clean machine. |
| 🚫 | **Not built** | Changing the wake phrase, usage statistics and AI providers other than Gemini and Ollama. |

<br/>

<div align="center">

<img src="assets/brand/yuna-mark-128.png" width="56" alt="" />

**Yuna AI** · *Your computer. Just ask.*

<sub><a href="https://raunak77711.github.io/yuna-ai/">Web demo</a> · <a href="docs/architecture.md">Architecture</a> · <a href="docs/troubleshooting.md">Troubleshooting</a> · <a href="THIRD_PARTY_NOTICES.md">Third-party notices</a></sub>

</div>
