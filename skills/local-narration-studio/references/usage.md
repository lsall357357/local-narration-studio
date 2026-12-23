# Commands and local configuration

Set `S` to the absolute path of the installed `scripts/studio.py`. Examples use a POSIX shell. Place global options before the command. Every output directory must be new.

## Install and verify

```sh
python3 "$S" voices
python3 "$S" doctor --voice zh
python3 "$S" prepare --voice zh --verify
python3 "$S" --offline speak --text narration.txt --voice zh --out take-01
```

`prepare` and `speak` check yovoice, full FFmpeg, the selected model and audio.cpp before synthesis. Missing components install in user space. Automatic builds support Apple Silicon macOS, Linux x86-64 (glibc) and Windows x64. Use a native Python interpreter. The CLI and FFmpeg downloads are pinned by SHA-256. The CLI manages runtime downloads. New model files are checked against its catalog. `doctor --verify` also hashes an existing model.

| Model ID | Approximate model size | Input |
|---|---:|---|
| kokoro-82m-q8 | 190 MB | Built-in Chinese or English speaker |
| qwen3-tts-base-q8 | 2.70 GB | Reference clip, optional transcript, default language zh |
| voxcpm2-q8 | 2.96 GB | Reference clip, optional performance instruction |

Allow additional space for downloads, runtime, outputs and operating system swap. The default model source is ModelScope. Retry a failed transfer with the same `prepare` command, or select `--source huggingface` or `--source mirror` explicitly. A failed synthesis leaves an incomplete report. Use another output directory. Do not start competing jobs on the same data directory. If busy, wait for the current process. Never edit the engine database by hand.

## Synthesis and retakes

```sh
python3 "$S" speak --text narration.txt --out take-02 --voice en --speed 1 1.1
python3 "$S" speak --text narration.txt --out take-03 --reference sample.wav
python3 "$S" speak --text narration.txt --out take-04 --model voxcpm2-q8 --reference sample.wav --style '轻松自然'
python3 "$S" speak --text pickup.txt --voice en --replace take-02/voice-1x.wav --interval 0.4 2.8 --out take-05
```

A reference should contain one consenting speaker in a clean 1–60 second recording. The one-off default is Qwen3-TTS Base. `--mode paragraphs` splits only at blank lines and keeps individual files. `--mode whole` submits the full script once. `--lexicon terms.json` applies literal, longest-first, non-recursive substitutions, e.g. `{"API":"A P I"}`. Keep display text separate.

`raw.wav` is the unprocessed take. Each 0.5–2× export starts from that raw take, with a single whole-file tempo adjustment and a loudness target of −16 LUFS / −1.5 dBTP. Standard output is mono PCM16 at 48 kHz plus a 192 kbps MP3 preview. Explicit speeds override the preset. Chinese CPM counts Han characters only. For mixed text, prefer an explicit speed.

A retake requires mono or stereo PCM16 WAV, one speed and a half-open interval in seconds. Only the replacement is mastered. The new WAV retains the original channel count, rate and all PCM samples outside the cut. MP3 is lossy. Review the updated cues and `shift_seconds` before reusing subtitles or scene timing. Choose quiet boundaries and listen across both cuts. No crossfade or forced stretch is applied.

## Pacing

```sh
python3 "$S" preferences --voice zh
python3 "$S" speak --voice zh --pace compact --text narration.txt --out compact
python3 "$S" speak --voice zh --speed 1.05 --pause-mode limit --sentence-ms 380 --paragraph-ms 600 --text narration.txt --out voiced
python3 "$S" repace --audio voiced/voice-1.05x.wav --text narration.txt --pause-mode target --sentence-ms 400 --protect 2 5 --out adjusted
python3 "$S" preferences --voice zh --sentence-ms 380 --opening-ms 270 --pause-mode limit --save
```

Use the final command only for confirmed persistent changes. Without `--save`, preferences previews the effective settings. It never needs the synthesis model. After the first successful synthesis, an empty `.pacing-used` marker in the private home suppresses repeat setup prompts. Save a single speed or leave the existing speed or Chinese CPM alone. Saving an explicit speed replaces CPM for that voice. The voice selection itself does not change the global default.

- `--pause-mode natural` leaves pauses at the mastered tempo. `limit` shortens only longer silences. `target` can also lengthen detected gaps. Set final milliseconds (80–3000) independently of tempo. A duration alone enables limit mode for an otherwise natural voice. Sentence duration also applies across blank lines unless a paragraph duration is given. A paragraph-only setting leaves ordinary sentences alone.
- Built-in `--pace natural` keeps voice speed and disables pause edits. `relaxed` uses 0.95× with natural pauses. `compact` uses 1.08× with 320 ms sentence and 450 ms paragraph caps. A private voice can override or add names via `"paces": {"tutorial": {"speed": 1.03, "pause_mode": "limit", "sentence_ms": 420}}`. Named values override that voice’s saved `pauses` and speed. Explicit options win. Multiple speeds still start from one take. CPM is calibrated before optional gap edits, which can change overall words per minute.
- Specify `--opening-sentences 2 --opening-ms 270` to use the opening setting after the first two sentences only. A saved opening duration stays inactive until the count is supplied. `--protect 2 5` leaves boundaries after sentences 2 and 5 alone. Count sentence endings and blank-line breaks once, excluding the end of the recording. Commas do not trigger edits. Ellipses and gaps of 1.2 seconds or longer are protected. Speech, breaths and rhetorical intent need listening review.
- `repace` accepts mono or stereo PCM16 WAV and matching script. It writes paced.wav, an MP3 preview, timeline and SRT to a fresh folder. It applies no speed change, synthesis or loudness normalization. Give it the original narration text with punctuation and paragraph breaks. Avoid finished mixes with music. For synthesis, pacing runs after tempo and before encoding or pickup splicing. Pickup changes refer to the replacement clip only.
- The editor checks actual quiet spans on a 5 ms grid. It preserves both sides and fades only the inner join. It never inserts a pause without a detected quiet span. For best accuracy use local Whisper via `--transcribe`, or for `repace` supply `--transcript FILE` from the exact source. Private voice setting `"auto_align": true` attempts offline transcription automatically when pacing is active. It never downloads a checkpoint. Without ASR, matching uses available measured cue boundaries or conservative acoustic matching when the clause and silence counts agree. Uncertain gaps stay unchanged.
- In each export's `pacing` record, `changes` lists source and final seconds, `shift_seconds` gives total duration change, and `unresolved` identifies boundaries to check. The automatic route can reuse a matching adjacent transcript. Mapped word times in the output ASR directory are marked `mapped_from_pre_pause_audio`. They follow the sample edits and are not a second independent transcription. For fresh verification, run `check --transcribe` on the new master.

## Verification

```sh
python3 "$S" check --audio final.wav --out decode-check
python3 "$S" check --audio final.wav --text narration.txt --transcript existing.json --out review
python3 "$S" check --audio final.wav --text narration.txt --transcribe --out review-02
```

`check` decodes without editing the input. The second form accepts a local Whisper-style JSON object with a string field `text`. The third requires [openai-whisper](https://github.com/openai/whisper) in the selected Python environment. Install it only if transcription is requested and needed, in a dedicated environment, for example with `python3 -m venv ~/.config/local-narration-studio/asr` followed by `~/.config/local-narration-studio/asr/bin/python -m pip install openai-whisper`. Configure `asr_python` below. First use downloads the chosen Whisper weights unless offline. Word times are estimates. `differences.json` gives offsets in normalized text, ignoring case, spaces and punctuation. Script variants, homophones and ASR errors can produce false positives. Successful execution may still report differences.

## Private presets

The home is `~/.config/local-narration-studio`, overridable by `NARRATION_HOME` or `--home DIR`. Use a trusted, private `config.json` there. Executable paths in this file run locally. Never load an untrusted project file. All keys are optional. Merge only requested changes.

```json
{
  "default": "reader",
  "voices": {
    "reader": {
      "model": "qwen3-tts-base-q8",
      "reference": "~/voices/reader.wav",
      "language": "zh",
      "seed": 7,
      "mode": "whole",
      "speed": 1.1
    }
  }
}
```

- A voice can pin `reference_sha256`. Use `reference_text` for Qwen, `style` for VoxCPM2, or `speaker` for Kokoro. Set either `speed` or a Chinese `cpm` target. To add a persistent preset, keep the authorized WAV outside the skill, compute its SHA-256 locally, add the entry and verify with `doctor --voice NAME`. Keep other voices and the default intact unless asked.
- Optional top-level keys include absolute `yovoice` and `ffmpeg` executable paths, `source`, `data_dir` and `model_dirs` (a model-ID-to-data-directory map taking priority). By default, the skill uses its home’s `data` directory. With the standard home and no local data yet it reuses an existing `~/.yovoice/yovoice.db`. Point to the actual yovoice data root when reusing another installation.
- Optional `asr_python` takes a command array such as `["/absolute/path/to/asr/bin/python"]`. `asr_model` defaults to `base`. `asr_prompt` can supply a short language or terminology hint. Do not pass the full script as a hint.
- Local output and yovoice history can contain text, recordings and voice references. Keep both outside source control. The skill does not require a cloud TTS key.

## Timelines and listening

```sh
python3 "$S" preflight --text narration.txt
python3 "$S" --offline speak --voice zh --text narration.txt --transcribe --out timed
python3 "$S" --offline check --audio final.wav --text narration.txt --transcript transcript.json --clips --out checked
python3 "$S" speak --text pickup.txt --replace timed/voice-1x.wav --cue c0002 --out revised
```

- Preflight needs no models. Review context, numbers, names, Latin terms and known Chinese polyphones. A private top-level `"lexicon": {"API":"A P I"}` in config persists confirmed substitutions. Per-run `--lexicon` overrides matching keys. Synthesis keeps `display.txt` and `spoken.txt` separate. With `check`, use `--use-saved` or `--lexicon` to apply rules to new display text. A recognized prior script can reuse its spoken form.
- `check --text` alone makes a planning timeline. Supply a transcript from the same recording or use `--transcribe` for comparison. With synthesis, `--transcribe` runs on each mastered take, or just the pickup on a retake. Differences in a pickup's ASR folder use pickup time. Full-file checks use master time. New local transcripts carry an audio fingerprint. A different master invalidates them. Older text-only transcripts can still compare content.
- `differences.json` distinguishes possible homophones, simple number formatting, numeric risks, suspected ASR repetition with collapsed word times and other changes. Keep every finding until reviewed. An identical transcript cannot prove tone or pronunciation. `check --clips` saves context around flagged polyphonic phrases. A timeline's `listen` items provide other suggested listening ranges.
- Each WAV/MP3 pair shares `<stem>.timeline.json` and `<stem>.srt`. Times use decoded seconds from audio start. The WAV is the editing master. In `check` these files go in the new output directory. Keep the sidecar with its master or supply its explicit path to downstream tools.
- JSON `schema` is `narration-timeline/v1`. `media` maps local audio basenames to SHA-256. `duration` is in seconds. Ordered, nonoverlapping `cues` have unique `id`, half-open `start` and `end`, display `text`, `spoken` and `timing`. `asr` means matching word boundaries from transcription, `estimated` uses text proportions and available PCM pauses, `verified` is reserved for externally checked boundaries. The SRT is a draft. Review timings, line lengths and reading speed in the cut.
- A retake inherits the previous speed unless explicitly overridden. It automatically reads the original WAV's companion or accepts `--timeline FILE`. `--cue` requires measured boundaries. For a full-cue replacement, `edit` records `parent_sha256`, `start`, `old_end`, `new_end`, `shift_seconds` and replaced IDs. Only the new export gets updated cues. If a cut crosses a cue or lacks usable history, `complete` is false and no full SRT is fabricated. Run a full `check` on the revised WAV with its complete revised script.
