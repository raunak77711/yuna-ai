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

Gemini Live `gemini-3.8-live` with a prebuilt voice (default **Sulafat**, warm; selectable in Settings → Voice). Every prebuilt voice speaks English and Nepali. Without Gemini, Windows SAPI voices (English) are used.

## Not done yet

A proper evaluation set (real speakers, several accents, noise, 50+ utterances per language) with WER/CER and intent accuracy; open-source Nepali ASR candidates (for example Whisper large-v3 fine-tunes) for an offline path.
