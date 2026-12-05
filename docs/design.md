# Design

## Reference research (what was and wasn't seen)

Done on 2026-12-05, about 15 minutes.

- **Clicky repository** (`clicky/`, e71105c): read the README and the app structure. It's a macOS menu-bar app. You press a hotkey, it takes a screenshot, the model answers aloud, and a cursor companion points at things on screen.
- **heyclicky.com** and **heyclicky.com/for-windows**: both pages loaded, but they're mostly video, GIFs and images, so only the text could be read. The text says:
  - The home page says "press the hotkey"; the Windows page says "hold the shortcut, ask out loud".
  - It "draws right on your screen to point the way".
  - The Windows page describes "a small notch at the top of your screen… stays out of the way until you need it".
  - Privacy: "we only see your screen when you press the hotkey, and screenshots are never stored".
- **Not seen:** the demo videos on the site and the linked X/Twitter posts. I couldn't watch video, so nothing here is based on Clicky's motion, sizes or colours. **No Clicky code, art or styling is used.** Yuna's look comes from its own logo and the brief.

What carried over as principles:
- Appear on demand, over your work, without taking it over.
- Point at the real thing instead of describing where it is.
- Look at the screen only when asked.

## Principles

1. **The page is the main surface.** Yuna works in a browser you can see. The capsule says what's happening in a few words and steps back.
2. **Show exactly what will happen.** Approval cards list the real values read back from the page, not what Yuna intended to type.
3. **One question at a time**, with choices when the field has them, and always "or just say it".
4. **Motion means something.** An element appearing means it's new, expanding means detail, and the ring gliding means "here". Nothing loops unless something is taking a while.

## Components

- **Capsule.** 52 px tall (inside the 46–56 px brief), pill-shaped, near-opaque. Transparent windows can't blur the desktop behind them, so translucent glass would just look washed out. It contains:
  - the logo mark, or the wings loading loop;
  - one status line;
  - a mic toggle (with a level waveform while hearing);
  - a stop button whenever there's something to stop;
  - an expand chevron.
  
  The capsule sits bottom-centre, or under a top edge, on the display you activated it from.
- **Context card.** Opens upward out of the capsule with a clip-path reveal. Variants: question, approval, working (progress from fields verified on the page), receipt, problem and palette.
- **Overlay ring.** A thin accent outline with a 4 px soft halo around the real control. It glides between targets. Labels appear above the control, or below it near the screen top. A question ring breathes twice, then rests. The overlay is click-through and content-protected, so it never blocks the control or shows up in screenshots.
- **Home window** (2026-12-05 redesign). One page, "quiet light" palette: near-black #080808, warm ink #F5F3EE, one champagne accent #D9C7A3, a faint film grain; a light theme inverts it. Sections: hero with the signature voice field (a canvas driven only by real microphone levels and the real assistant state: a light sweep while thinking or working, a slow breath at rest), *From words to actions* (sticky scroll story, Preview vs Live), a bento of capabilities with honest status tags (Available, Needs Gemini, Experimental, Not yet, Example), the shortcut keyboard, conversation, privacy and *Yuna, right now*. The capsule's real `CardView` and `CapsuleView` components are reused, inert, wherever the page shows a card, so illustrations can't drift from the product.
- **Settings sheet.** Slides in over the home page (full screen under 900 px), with a section sidebar and search across every setting (Ctrl+F; Esc clears, then closes). Eleven tabs: General, Voice & audio (with the microphone and wake test), AI & providers, Permissions, Profile, Memory, Workflows, Activity, Appearance & access, Diagnostics, About. Anything not implemented is disabled with its reason.
- **Home motion.** Motion for React with shared tokens (fast 0.18 s, base 0.32 s, slow 0.6 s, ease `cubic-bezier(0.22, 1, 0.36, 1)`). No scroll hijacking and no smooth-scroll library: the page scrolls natively and sections only reveal. Reduced motion (system or Settings) removes movement and keeps opacity changes; the voice field stops animating and pauses when off screen or hidden.
- **Loading loop.** The logo split into its two wing halves, flapping slightly out of phase with a 1.5 px hover. It appears only after 450 ms, so quick actions don't flicker. With reduced motion it becomes a soft opacity pulse.

## Tokens

The accent comes from the logo gradient (#1070F0 → #30A0F0), adjusted for contrast:

| | Light | Dark |
|---|---|---|
| Surface / raised / sunken | #F7F6F2 / #FFFFFF / #EFEEE8 | #191B19 / #222522 / #141614 |
| Text / secondary | #20211F / #656962 | #F4F5EF / #B2B8AE |
| Control border (≥ 3:1) | #8C918A | #737A71 |
| Accent | #1660D9 (5.2:1) | #5AB0F5 (7.4:1) |
| Error / warning / success | #B42318 / #8A5A00 / #1E7B4F | #F97066 / #F5C451 / #5FD39A |

- **Type.** Segoe UI Variable (Text and Display), 12–22 px, all scaled by `--text-scale` (100–130 % in Settings).
- **Motion.** Press 100 ms, text 140, appear 190, expand 260, highlight 210, collapse 250, with ease `cubic-bezier(0.22, 1, 0.36, 1)`. Reduced motion (from the system or Settings) sets expand and highlight to 0 and shortens the others to 80 ms.
- **High contrast.** Opaque surfaces, strong borders, and no meaning carried only by soft fills. `forced-colors` maps to system colours.

## Accessibility

- Every action is reachable by keyboard and has a visible focus ring.
- A screen-reader live region announces questions, approvals and results.
- Text scaling is supported.
- Captions show what Yuna says, and can be turned off.
- Approval works by voice or by a button.
- Colour is never the only signal: states also have words, such as "Done · verified".

## Screens

`npm run screenshots` renders every capsule state from the real components with mock data, in light and dark. The output goes to `apps/desktop/screenshots/` and is labelled "Preview · mock data · not live". `npm run preview` opens an interactive gallery with theme, reduced-motion and 130 % text toggles.
