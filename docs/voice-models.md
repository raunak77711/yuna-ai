# Voice models: what Yuna uses and why

Measured on 2026-12-05 against the Gemini API from this machine. Small samples: treat as direction, not benchmarks.

## Speech to text

| Model | Mixed "Volume अलि कम गर न" | Mixed "YouTube मा Sade को Pearls बजाऊ" | Nepali "भोल्युम अलि कम गर न" | Nepali dictation (12 words) | Latency |
|---|---|---|---|---|---|
| `gemini-3.5-transcribe` | ✗ Bengali script | names misheard ("साडेको परोस") | ✗ "भोलि" | ✓ exact | 0.6–2.4 s |
| `gemini-3.5-flash-lite` (prompted) | ✓ romanized | ✗ garbled | ✓ | ✗ garbled | 2.0–5.0 s |
| `gemini-3.5-flash` (prompted) | ✓ (13.5 s) | ✗ invented words | ✓ | ✗ one word wrong | 4.5–13.5 s |
| Local Whisper `base.en` | English only | — | — | — | offline fallback |

Clips were Gemini TTS (voice Sulafat) played through the laptop speakers or decoded directly. The prompt does not change `gemini-3.5-transcribe`'s output (it behaves as a pure recogniser).

**What Yuna does:** push-to-talk audio goes to `gemini-3.5-transcribe` first. Dictation into a text field keeps that transcript. A short Nepali command the local router can't place, or any transcript in a script a Nepali/English speaker doesn't dictate (Bengali, Cyrillic, Arabic…), is re-read by `gemini-3.5-flash-lite`; its reading is used if the router understands it or the first one was in the wrong script. If Gemini is unavailable, local Whisper (English) is used.

**Names:** every model spells song and artist names phonetically for a Nepali speaker. For music requests in Nepali or mixed speech, flash-lite respells the search ("साडेको परोस", "Seed by Pearls" → "Sade Pearls"; "द वीकेन्डको ब्लाइन्डिङ लाइट्स" → "The Weeknd Blinding Lights"), about 2.5 s.

## Yuna's voice

**Online:** Gemini Live `gemini-3.8-live` with a prebuilt voice (default **Sulafat**, warm; selectable in Settings → Voice). Every prebuilt voice speaks English and Nepali. It is the primary voice.

**Offline (new, 2026-12-16): Kokoro-82M**, run by the speech service (`services/stt/tts.py`), played by the shell. Settings → Voice & audio → Offline voice: natural or Windows, which natural voice, a Preview button, speaking speed and volume. Until the model is ready (first use downloads 120 MB, checked against a pinned SHA-256) or if it isn't installed, the Windows voice speaks, so there is never silence.

| Candidate | Licence | Windows / CPU | Verdict |
|---|---|---|---|
| **Kokoro-82M** (`kokoro-onnx`, int8, 92 MB) | Apache-2.0 | yes, onnxruntime CPU | **Chosen.** Natural adult female voices (Heart, Nicole, Sarah, Bella, Emma); English; Hindi voices usable for Nepali text |
| Piper | engine GPL-3.0 (`piper-tts`); voices vary | yes | Not bundled: copyleft engine. Its Nepali voices (`ne_NP` chitwan, CC0 data; google, CC-BY-SA) are the best offline Nepali candidate and need an Apache runtime (sherpa-onnx) to ship; not done |
| Meta MMS-TTS (Nepali `npi`) | CC-BY-NC-4.0 | yes, but 1 monotone voice | Not bundled: non-commercial licence, robotic delivery |
| Chatterbox, F5-TTS | MIT / CC-BY-NC | need a GPU for usable speed | Not tried: this laptop has a 2 GB MX450 and an i5-1135G7 |

**What was actually measured** (i5-1135G7, 8 threads, 19.8 GB RAM, other apps running; int8 model):
- Load 1.5-6.7 s (first call also loads espeak), about +130-190 MB RAM for the engine.
- Speed: real-time factor **0.41-0.58 on an idle laptop** (Heart 0.41, Nicole 0.44, Sarah and Bella 0.49, Emma 0.55, the Nepali setup 0.58), **1.2-1.5 when the CPU was busy** (an earlier run, with Spotify, Whisper and a model download going). So the first sentence of a reply starts about 1-2 s after it is ready when idle and 2-4 s when busy; the shell cuts a long first sentence at its comma and makes sentence N+1 while N plays. Fine for an offline fallback; Gemini Live stays primary.
- Round trip, English (Kokoro speaks → Whisper `small` transcribes): word error 0.06-0.07 for all five English voices, the only miss being "VS Code" spelled differently. This says the pronunciation is intelligible; it says nothing about warmth.
- Nepali (Kokoro Hindi voice with espeak `ne` phonemes → Whisper `small`, language `ne`): the text comes back as recognisable Nepali with Hindi-leaning spelling ("नमस्ते में युना हूम तबाईनलाई कसरी मद्ध करन सक्चो"), word error 0.97 against the exact Devanagari reference. Whisper `small` is itself weak in Nepali, so this is not a fair score, but it is **not good Nepali**. Use Gemini Live for Nepali conversation.

**Not tested:** a human listening test. Whether Heart sounds "warm, soft and friendly" is a judgement that must be made by ear (Settings → Preview); Kokoro's voice `af_heart` is the default because it is the highest-graded voice in the model's own voice table, not because I heard it.

## Not done yet

A proper evaluation set (real speakers, several accents, noise, 50+ utterances per language) with WER/CER and intent accuracy; open-source Nepali ASR candidates (for example Whisper large-v3 fine-tunes) for an offline path.
