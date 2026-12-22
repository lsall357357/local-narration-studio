#!/usr/bin/env python3
"""Local Narration Studio command line."""

import argparse
import json
import os
import re
import sys
import wave
import zipfile
from collections import Counter
from pathlib import Path

import audio
import timeline
from engine import KOKORO, QWEN, SIZES, VOX, Engine, digest
from speech import flag_collapsed_repeats, locate, norm, risks

BUILTINS = {
    "zh": {"model": KOKORO, "speaker": "zf_xiaobei"},
    "en": {"model": KOKORO, "speaker": "af_heart"},
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def resolve_voice(config, args):
    name = args.voice or config.get("default", "zh")
    voices = {**BUILTINS, **config.get("voices", {})}
    if args.reference:
        name = "one-off"
        voices[name] = {
            "model": args.model or QWEN,
            "reference": str(args.reference.expanduser().resolve()),
        }
    elif args.model:
        if args.action == "speak" and args.model != KOKORO:
            raise ValueError("Use --reference for this model, or choose a named --voice instead")
        return "model", {"model": args.model}
    if name not in voices:
        raise ValueError(f"Unknown voice {name}. List presets with voices.")
    p = voices[name].copy()
    model = p["model"]
    if model not in SIZES:
        raise ValueError(f"Unsupported model {model}")
    if args.reference and model == KOKORO:
        raise ValueError("Kokoro uses built-in speakers only")
    if model in (QWEN, VOX):
        ref = Path(p["reference"]).expanduser()
        if not ref.is_absolute() or not ref.is_file():
            raise ValueError("Provide an absolute local reference path")
        sha = digest(ref)
        if p.get("reference_sha256", sha) != sha:
            raise ValueError("Voice reference SHA-256 mismatch")
        p.update(reference=str(ref), reference_sha256=sha)
    if p.get("mode", "whole") not in ("whole", "paragraphs"):
        raise ValueError("Use whole or paragraphs mode")
    if p.get("style") and model != VOX:
        raise ValueError("Only VoxCPM2 supports a style instruction here")
    return name, p


def read_script(path):
    text = path.read_text(encoding="utf-8-sig").strip()
    if not re.search(r"[^\W_]", text):
        raise ValueError("Empty narration")
    return text


def pronunciation(text, lexicon, saved=None):
    if not lexicon and not saved:
        return text
    mapping = read_json(lexicon) if lexicon else saved
    if (
        not isinstance(mapping, dict)
        or not mapping
        or not all(k and isinstance(v, str) and v.strip() for k, v in mapping.items())
    ):
        raise ValueError("Use a nonempty JSON object of spoken substitutions")
    if lexicon and saved:
        if not isinstance(saved, dict) or not all(
            k and isinstance(v, str) and v.strip() for k, v in saved.items()
        ):
            raise ValueError("Invalid private lexicon")
        mapping = {**saved, **mapping}
    pattern = "|".join(map(re.escape, sorted(mapping, key=len, reverse=True)))
    return re.sub(pattern, lambda m: mapping[m.group()], text)


def validate_speed(speeds):
    if not all(0.5 <= x <= 2 for x in speeds):
        raise ValueError("Speeds must be between 0.5 and 2")
    if len({f"{x:.8g}" for x in speeds}) != len(speeds):
        raise ValueError("Duplicate output speed")


def synthesize(engine, p, out, spoken):
    raw = out / "raw.wav"
    source = out / "spoken.txt"
    source.write_text(spoken + "\n", encoding="utf-8")
    if p.get("mode") == "paragraphs":
        parts = []
        for i, block in enumerate(re.split(r"\n[ \t]*\n+", spoken), 1):
            text = out / f"part-{i:04}.txt"
            text.write_text(block, encoding="utf-8")
            path = text.with_suffix(".wav")
            engine.synthesize(p, text, path)
            audio.inspect_audio(engine.ff, path)
            parts.append(path)
        audio.join(parts, raw)
    else:
        engine.synthesize(p, source, raw)
    return raw


def speak(engine, p, args, job):
    text = read_script(args.text)
    spoken = pronunciation(text, args.lexicon, engine.config.get("lexicon"))
    write_json(args.out / "pronunciation.json", risks(text))
    (args.out / "display.txt").write_text(text + "\n", encoding="utf-8")
    if args.style is not None:
        if p["model"] != VOX:
            raise ValueError("--style requires VoxCPM2")
        p["style"] = args.style
    if args.mode:
        p["mode"] = args.mode
    speeds = args.speed or [p.get("speed", 1)]
    validate_speed(speeds)
    retake = None
    previous = None
    if args.replace:
        try:
            previous = timeline.read_source(args.replace, args.timeline)
        except (ValueError, KeyError, AttributeError, TypeError) as exc:
            if args.timeline or args.cue:
                raise ValueError("Invalid retake timeline") from exc
            job["ignored_timeline"] = "stale or invalid"
    elif args.timeline or args.cue:
        raise ValueError("Use --replace with --timeline or --cue")
    if previous and previous.get("speed") is not None and not args.speed:
        speeds = [float(previous["speed"])]
        validate_speed(speeds)
    if args.cue:
        chosen = next((c for c in (previous or {}).get("cues", []) if c["id"] == args.cue), None)
        if not chosen or chosen["timing"] not in ("asr", "verified"):
            raise ValueError("Cue needs speech boundaries. Listen and use an explicit --interval")
        args.interval = (chosen["start"], chosen["end"])
    if args.replace or args.interval:
        if not args.replace or not args.interval or len(speeds) != 1:
            raise ValueError("Use --replace ORIGINAL.wav --interval START END with a single speed")
        audio.bounds(args.replace, *args.interval)
        retake = (args.replace, *args.interval)
    job.update(
        script_sha256=digest(args.text),
        model=p["model"],
        reference_sha256=p.get("reference_sha256"),
        mode=p.get("mode", "whole"),
        seed=p.get("seed", 7),
        speaker=p.get("speaker"),
    )
    job["environment"] = engine.inspect(p["model"], prepare=True)
    raw = synthesize(engine, p, args.out, spoken)
    job["spoken_sha256"] = digest(args.out / "spoken.txt")
    job["raw"] = audio.inspect_audio(engine.ff, raw)
    if not args.speed and p.get("cpm") and (previous or {}).get("speed") is None:
        count = len(re.findall(r"[\u3400-\u9fff]", spoken))
        if not count or p["cpm"] <= 0:
            raise ValueError(
                "Chinese CPM requires Chinese text and a positive target. Set --speed."
            )
        speeds = [job["raw"]["seconds"] * p["cpm"] / (60 * count)]
        job["cpm_target"] = p["cpm"]
        validate_speed(speeds)
    job["exports"] = []
    for speed in speeds:
        info = audio.master(engine.ff, raw, args.out, speed, retake)
        job["exports"].append(info)
        stem = f"voice-{speed:.8g}x"
        master = args.out / (stem + ".wav")
        wav = args.out / "replacement.wav" if retake else master
        duration = info[master.name]["seconds"]
        seconds = audio.inspect_audio(engine.ff, wav)["seconds"] if retake else duration
        transcript = None
        if args.transcribe:
            review = args.out / (stem + "-asr")
            review.mkdir()
            transcript = audio.transcript_doc(
                engine.ff, wav, None, engine.config, review, engine.offline
            )
        cues = timeline.build(text, spoken, wav, seconds, transcript)
        if transcript:
            info.update(compare(review, spoken, transcript, cues))
        edit = None
        if retake:
            cues, edit = timeline.retime(previous, cues, info["retake"], audio.wav_info(master)[0])
        info.update(
            timeline.export(
                args.out / stem,
                {stem + ext: info[stem + ext]["sha256"] for ext in (".wav", ".mp3")},
                duration,
                cues,
                speed=speed,
                edit=edit,
            )
        )


def compare(folder, spoken, transcript, cues):
    rows = audio.differences(spoken, transcript["text"])
    locate(rows, cues)
    flag_collapsed_repeats(rows, transcript)
    write_json(folder / "differences.json", rows)
    return dict(differences=len(rows), review_counts=dict(Counter(x["review"] for x in rows)))


def check(engine, args, job):
    if (
        args.transcript or args.transcribe or args.clips or args.lexicon or args.use_saved
    ) and not args.text:
        raise ValueError("Provide --text for comparison")
    ff = engine.tool("ffmpeg", True)
    if not ff:
        raise ValueError("Install FFmpeg first")
    info = audio.inspect_audio(ff, args.audio)
    job["audio"] = info
    if args.text:
        job["script_sha256"] = digest(args.text)
        text = read_script(args.text)
        spoken = (
            pronunciation(text, args.lexicon, engine.config.get("lexicon"))
            if args.lexicon or args.use_saved
            else text
        )
        transcript = None
        if args.transcript or args.transcribe:
            transcript = audio.transcript_doc(
                ff, args.audio, args.transcript, engine.config, args.out, engine.offline
            )
        prior = None
        try:
            prior = timeline.read_source(args.audio)
        except (ValueError, KeyError, TypeError, AttributeError):
            job["ignored_timeline"] = "stale or invalid"
        lines = None
        if prior and prior["complete"] and not args.lexicon and not args.use_saved:
            prev_spoken = "".join(c["spoken"] for c in prior["cues"])
            display = "".join(c["text"] for c in prior["cues"])
            if norm(text) in (norm(display), norm(prev_spoken)):
                text, spoken = display, prev_spoken
                lines = prior["cues"]
            else:
                prior = None
        if lines and not transcript:
            cues = lines
        else:
            cues = timeline.build(
                text, spoken, args.audio, info["seconds"], transcript, lines=lines
            )
        if transcript:
            job.update(compare(args.out, spoken, transcript, cues))
        if args.clips:
            # File names are generated internally, never taken from a supplied cue ID.
            clips = []
            for i, c in enumerate(cues, 1):
                if not any(r["kind"] == "pronunciation" for r in risks(c["text"])):
                    continue
                clip = f"listen-{i:04}.wav"
                start = max(0, c["start"] - 0.35)
                end = min(info["seconds"], c["end"] + 0.35)
                audio.ffmpeg(
                    ff,
                    "-ss",
                    start,
                    "-i",
                    args.audio,
                    "-t",
                    end - start,
                    "-ac",
                    "1",
                    "-ar",
                    "24000",
                    "-c:a",
                    "pcm_s16le",
                    args.out / clip,
                )
                clips.append(
                    dict(cue_id=c["id"], file=clip, start=start, end=end, timing=c["timing"])
                )
            job["clips"] = clips
        job.update(
            timeline.export(
                args.out / args.audio.stem,
                {args.audio.name: info["sha256"]},
                info["seconds"],
                cues,
                speed=(prior or {}).get("speed"),
                edit=(prior or {}).get("edit"),
            )
        )
    if digest(args.audio) != info["sha256"]:
        raise RuntimeError("Audio changed during inspection")


def parser():
    top = argparse.ArgumentParser(description=__doc__)
    top.add_argument(
        "--home",
        type=Path,
        default=Path(
            os.environ.get("NARRATION_HOME", Path.home() / ".config/local-narration-studio")
        ),
    )
    top.add_argument("--offline", action="store_true", help="Skip dependency downloads")
    top.add_argument("--source", choices=("modelscope", "huggingface", "mirror"))
    sub = top.add_subparsers(dest="action", required=True)
    sub.add_parser("voices", help="List configured names and model IDs")
    risk = sub.add_parser("preflight", help="Review pronunciation risks locally without synthesis")
    risk.add_argument("--text", type=Path, required=True)
    risk.add_argument("--lexicon", type=Path)
    for name in ("doctor", "prepare", "speak"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--voice")
        cmd.add_argument("--model", choices=tuple(SIZES))
        cmd.add_argument(
            "--reference", type=Path, help="One-off reference, defaults to Qwen3-TTS Base"
        )
        if name != "speak":
            cmd.add_argument("--verify", action="store_true", help="Hash the installed model")
        else:
            cmd.add_argument("--text", type=Path, required=True, help="Plain UTF-8 narration")
            cmd.add_argument("--out", type=Path, required=True, help="A new directory")
            cmd.add_argument("--speed", type=float, nargs="+")
            cmd.add_argument("--mode", choices=("whole", "paragraphs"))
            cmd.add_argument("--lexicon", type=Path)
            cmd.add_argument("--style")
            cmd.add_argument("--replace", type=Path, help="PCM16 master to patch")
            cmd.add_argument("--timeline", type=Path)
            cmd.add_argument(
                "--transcribe", action="store_true", help="Align each output with local Whisper"
            )
            cut = cmd.add_mutually_exclusive_group()
            cut.add_argument("--cue", help="Replace a measured cue by ID")
            cut.add_argument("--interval", nargs=2, type=float, metavar=("START", "END"))
    cmd = sub.add_parser(
        "check", help="Read-only input audio check, optional transcript comparison"
    )
    cmd.add_argument("--audio", required=True, type=Path)
    cmd.add_argument("--text", type=Path)
    cmd.add_argument("--out", type=Path, required=True)
    cmd.add_argument("--lexicon", type=Path)
    cmd.add_argument(
        "--use-saved", action="store_true", help="Apply configured lexicon to check text"
    )
    cmd.add_argument("--clips", action="store_true", help="Export short polyphone review clips")
    group = cmd.add_mutually_exclusive_group()
    group.add_argument("--transcript", type=Path, help="Local Whisper JSON")
    group.add_argument("--transcribe", action="store_true", help="Run optional local Whisper")
    return top


def main():
    args = parser().parse_args()
    home = args.home.expanduser().resolve()
    config_path = home / "config.json"
    config = read_json(config_path) if config_path.exists() else {}
    if args.source:
        config["source"] = args.source
    engine = Engine(home, config, args.offline)
    if args.action == "preflight":
        text = read_script(args.text)
        print(
            json.dumps(
                dict(
                    listen=risks(text),
                    spoken=pronunciation(text, args.lexicon, config.get("lexicon")),
                ),
                ensure_ascii=False,
            )
        )
        return 0
    if args.action == "voices":
        voices = {**BUILTINS, **config.get("voices", {})}
        print(
            json.dumps(
                {
                    "default": config.get("default", "zh"),
                    "voices": {k: v["model"] for k, v in voices.items()},
                },
                ensure_ascii=False,
            )
        )
        return 0
    job = dict(action=args.action, status="incomplete")
    if args.action != "check":
        if args.voice and (args.model or args.reference):
            raise ValueError("Choose a saved --voice or an explicit model/reference")
        name, profile = resolve_voice(config, args)
        data_dir = config.get("model_dirs", {}).get(profile["model"])
        if data_dir:
            engine = Engine(home, dict(config, data_dir=data_dir), args.offline)
        job["voice"] = name
        if args.action in ("doctor", "prepare"):
            info = engine.inspect(profile["model"], args.action == "prepare", args.verify)
            print(json.dumps(info))
            return 0 if info["ready"] else 1
    args.out = args.out.expanduser().resolve()
    args.out.mkdir(parents=True, mode=0o700, exist_ok=False)
    record = args.out / "report.json"
    write_json(record, job)
    try:
        if args.action == "check":
            check(engine, args, job)
        else:
            speak(engine, profile, args, job)
        job["status"] = "completed"
    finally:
        write_json(record, job)
    print(json.dumps({"report": str(record), **job}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        EOFError,
        wave.Error,
        zipfile.BadZipFile,
    ) as e:
        sys.exit(f"Local Narration Studio: {e}")
