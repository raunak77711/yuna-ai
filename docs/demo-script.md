# Demo script (90–120 s)

**Setup, before recording:**
- Run `scripts/deploy.ps1`, then `scripts/start-browser.ps1`, then `npm start` in `apps/desktop`.
- Open http://localhost:8088/college/apply in the Yuna browser. Put the browser on the left two-thirds of the screen.
- In Settings, turn captions on and keep reduced motion off.

All names and sites are fictional (Mira Okafor, Halden College).

| Time | You | What the viewer sees |
|---|---|---|
| 0:00 | (voiceover) "This is a college application. Normally ten minutes of typing." | The empty 3-step form. |
| 0:08 | Press **Ctrl+Y**: "Fill this using my student profile." | The capsule rises with "On it." The ring glides field to field and each value appears in the page. The working card counts the fields verified on the page. |
| 0:25 | — | Step 2. Yuna asks: "What should I choose for Intended major?" The question card shows choices and the ring breathes on the field. |
| 0:32 | "Computer Science. Actually, choose the spring intake." | Major is set, then Intake changes to Spring 2028: "Done. Intake is now Spring 2028." No restart. |
| 0:45 | "What are you doing?" | Yuna answers with its current step. |
| 0:52 | — | The approval card lists exactly what will be sent, read back from the page, plus "I'll also tick: I confirm…". |
| 1:00 | "Yes, submit it." | Submitting… then the receipt card: **Submitted · confirmed on the page**, reference HC-2026-xxxxx. |
| 1:10 | "Stop" during a second run (optional) | Everything halts at once: "Stopped. What's already filled stays on the page." |
| 1:20 | (voiceover) "Your intention is the interface." | The capsule collapses back to rest. |

**Things to say if asked:**
- "Approval covers exactly these values and expires in 2 minutes."
- "Emergency contact is someone else, so Yuna didn't use your own phone number."
- "This demo is local mode. Gemini Live plugs into the same controller."

**Fallback:** if live voice misbehaves, play a recording of this exact flow. It must carry an on-screen label: **"Recorded run, local mode, fictional data"**. Don't present a recording as live. No such recording exists yet; capture one with the Windows Game Bar (Win+Alt+R). Yuna's own windows are content-protected, so record with that protection off, or the capsule will be missing from the recording.
