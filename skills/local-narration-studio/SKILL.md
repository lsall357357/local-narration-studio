---
name: local-narration-studio
description: Local offline text-to-speech (TTS) and voiceover for scripts, videos and podcasts. Install missing yovoice models, reuse authorized voice references, regenerate sections, export WAV/MP3 at several speeds or compare narration to text. 用于本地配音、旁白、朗读、声音克隆、语速与句间停顿调整、分段重配、中文多音字核听、配音时间轴、配音模型安装与录音核对。
---

# Local Narration Studio

Use Python 3.9+ with the absolute path to `scripts/studio.py` in this skill. Run from the task directory. Use a fresh output folder per run. Do not put scripts, recordings or configuration inside the installed skill.

## Select the operation

- For inspection or setup only, run `voices`, `doctor [--voice NAME]` or `prepare [--model ID]` as requested. Doctor exits 1 if components are missing. It does not download. Setup alone does not authorize generating speech.
- For a new narration, respect the user's choice and project voice defaults. Run `voices` to see local names. Keep an unknown named voice unresolved until its identity is clear. Fresh installs default to Kokoro Chinese (`zh`), with `en` for English. Use only authorized reference audio.
- For an already edited or sped-up recording, use `check` for inspection. Only when asked to change the pauses of an existing dry WAV use `repace`. Preserve the supplied master. Do not resynthesize, normalize or apply the preset speed again.
- For a retake, obtain exact cut points from the audio or the user. Use the replacement text alone. See [commands](references/usage.md) for PCM requirements, speed, retakes, machine transcription and private configuration.

## Choose pacing

- For a named voice read `preferences --voice NAME`. Respect the current request, then the project and saved voice settings. When `first_use` is true and `configured` is false, briefly offer natural, relaxed or compact delivery and mention that sentence gaps can change independently. Continue with the natural default unless a choice is essential. Do not repeat the prompt on routine jobs.
- “Speak faster” changes `--speed`. “Keep my speed but shorten long pauses” uses `--pause-mode limit --sentence-ms MS`. For a specific silence length use `target`. “Tighter overall” can use `--pace compact`. Use `--opening-sentences N` only for a requested fast opening with a configured opening duration. Preserve deliberate beats, punchlines, transitions and reading holds with `--protect`. See [pacing controls](references/usage.md#pacing).
- Keep overrides temporary unless asked to remember them. Persist only the agreed settings with `preferences --voice NAME ... --save`. Never write private settings into the installed skill or project repository.
- Inspect `pacing.changes`, `unresolved`, `protected` and any warning before reporting success. Review the joins. Do not describe unlocated gaps as adjusted. Use the new WAV and matching timeline before rendering scenes. Avoid applying pacing twice.

## Synthesize

1. Extract only the approved spoken text into plain UTF-8. Preserve meaningful paragraph breaks, omit headings and directions, and keep pronunciation substitutions in a separate lexicon. Never rewrite the source to fit timing. For Chinese or mixed scripts run `preflight --text narration.txt` first. Resolve readings in context. Apply only approved pronunciation substitutions. Store a confirmed recurring reading in the private lexicon only when the user wants it remembered.
2. Check the selected model with `doctor`. For a missing model, tell the user the model, download size and source from the report. When installation is within scope, `speak` automatically prepares missing dependencies before synthesis. Respect offline-only requests with the global `--offline` switch. Never silently substitute another model or upload a recording.
3. Run `python3 /path/to/studio.py speak --text narration.txt --out take-01`. Use `--voice NAME` for an existing preset or `--reference FILE` for a one-off clone. Preserve preset settings unless overridden. Use one whole-text request by default. Paragraph mode starts a separate synthesis for each blank-line block. Run jobs sequentially. For timed video work or speech review, use `--transcribe` when the optional local ASR worker and weights are already available. Use `--offline` to avoid new downloads. Without ASR keep the estimated cues for planning.
4. Inspect `report.json` for completion, durations and exports. Each speed has a matching SRT draft and timeline. Keep these with the actual master. For edited or mixed audio regenerate timing on that file with `check` and its full script. Use `--clips` with `check` to hear polyphones. A retake's `spoken.txt` contains only the replacement. Review differences and listen to names, numbers, joins and endings when possible. Machine matches alone do not establish delivery quality. Report any unresolved mismatches, retake time shifts and missing listening checks precisely. Return actual requested file paths.

## Reuse in production

Use the matching cue sheet internally for captions and scene timing. For a whole-cue pickup use `--replace` and `--cue` only after checking the cut by ear. For partial cues use exact `--interval` boundaries and recheck the full revised recording. Regenerate downstream timing from the new take. Keep user-authored captions intact.

When an export audit is in scope, pass the current master as the reference. A compatible auditor can discover its adjacent timeline. Supply the latest `check` timeline explicitly if it lives elsewhere. Use the actual delivery captions for comparison. No separate timeline installation or user setup is required.
