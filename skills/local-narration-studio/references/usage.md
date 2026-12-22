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

A retake requires mono or stereo PCM16 WAV, one speed and a half-open interval in seconds. Only the replacement is mastered. The new WAV retains the original channel count, rate and all PCM samples outside the cut. MP3 is lossy. Check `shift_seconds` before reusing subtitles or scene timing. Choose quiet boundaries and listen across both cuts. No crossfade or forced stretch is applied.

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
