---
name: local-narration-studio
description: Local offline text-to-speech (TTS) and voiceover for scripts, videos and podcasts. Install missing yovoice models, reuse authorized voice references, regenerate sections, export WAV/MP3 at several speeds or compare narration to text. 用于本地配音、旁白、朗读、声音克隆、分段重配、配音模型安装与录音核对。
---

# Local Narration Studio

Use Python 3.9+ with the absolute path to `scripts/studio.py` in this skill. Run from the task directory. Use a fresh output folder per run. Do not put scripts, recordings or configuration inside the installed skill.

## Select the operation

- For inspection or setup only, run `voices`, `doctor [--voice NAME]` or `prepare [--model ID]` as requested. Doctor exits 1 if components are missing. It does not download. Setup alone does not authorize generating speech.
- For a new narration, respect the user's choice and project voice defaults. Run `voices` to see local names. Keep an unknown named voice unresolved until its identity is clear. Fresh installs default to Kokoro Chinese (`zh`), with `en` for English. Use only authorized reference audio.
- For an already edited or sped-up recording, use `check`. Preserve the supplied master. Do not resynthesize, normalize or apply the preset speed again.
- For a retake, obtain exact cut points from the audio or the user. Use the replacement text alone. See [commands](references/usage.md) for PCM requirements, speed, retakes, machine transcription and private configuration.

## Synthesize

1. Extract only the approved spoken text into plain UTF-8. Preserve meaningful paragraph breaks, omit headings and directions, and keep pronunciation substitutions in a separate lexicon. Never rewrite the source to fit timing.
2. Check the selected model with `doctor`. For a missing model, tell the user the model, download size and source from the report. When installation is within scope, `speak` automatically prepares missing dependencies before synthesis. Respect offline-only requests with the global `--offline` switch. Never silently substitute another model or upload a recording.
3. Run `python3 /path/to/studio.py speak --text narration.txt --out take-01`. Use `--voice NAME` for an existing preset or `--reference FILE` for a one-off clone. Preserve preset settings unless overridden. Use one whole-text request by default. Paragraph mode starts a separate synthesis for each blank-line block. Run jobs sequentially.
4. Inspect `report.json` for completion, durations and exports. For a content check use the actual delivered WAV and `spoken.txt` with `check`. Review differences and listen to names, numbers, joins and endings when possible. Machine matches alone do not establish delivery quality. Report any unresolved mismatches, retake time shifts and missing listening checks precisely. Return actual requested file paths.
