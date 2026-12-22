"""Whole-file mastering, sample-preserving retakes and content checks."""

import difflib
import json
import math
import re
import sys
import wave
from pathlib import Path

from engine import digest, run


def ffmpeg(ff, *args):
    return run([ff, "-nostdin", "-v", "error", "-xerror", "-n", *args])


def inspect_audio(ff, path):
    # Decode to the null muxer, use the decoded sample clock even for VBR MP3.
    log = ffmpeg(ff, "-progress", "pipe:1", "-i", path, "-map", "0:a:0", "-f", "null", "-")
    times = re.findall(rb"out_time_us=(\d+)", log)
    if not times or int(times[-1]) <= 0:
        raise ValueError("No decodable audio")
    return dict(seconds=int(times[-1]) / 1e6, sha256=digest(path))


def wav_info(path):
    with wave.open(str(path), "rb") as w:
        return w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()


def join(paths, target):
    rate, channels, width, _ = wav_info(paths[0])
    with wave.open(str(target), "wb") as out:
        out.setparams((channels, width, rate, 0, "NONE", ""))
        for path in paths:
            if wav_info(path)[:3] != (rate, channels, width):
                raise ValueError("Inconsistent segment formats")
            with wave.open(str(path), "rb") as part:
                out.writeframes(part.readframes(part.getnframes()))


def bounds(path, start, end):
    rate, channels, width, count = wav_info(path)
    if width != 2 or channels not in (1, 2):
        raise ValueError("Retakes require mono or stereo PCM16 WAV")
    if not (0 <= start < end <= (count + 0.5) / rate):
        raise ValueError("Retake interval outside original audio")
    left, right = round(start * rate), round(end * rate)
    if not 0 <= left < right <= count:
        raise ValueError("Invalid retake sample range")
    return left, right


def splice(original, replacement, target, start, end):
    left, right = bounds(original, start, end)
    rate, channels, width, count = wav_info(original)
    if wav_info(replacement)[:3] != (rate, channels, width):
        raise ValueError("Replacement format must match original")
    with wave.open(str(original), "rb") as old, wave.open(str(replacement), "rb") as new:
        before = old.readframes(left)
        old.setpos(right)
        after = old.readframes(count - right)
        change = new.readframes(new.getnframes())
        with wave.open(str(target), "wb") as out:
            out.setparams(old.getparams())
            out.writeframes(before + change + after)
    with wave.open(str(target), "rb") as check:
        if check.readframes(left) != before:
            raise RuntimeError("Unexpected prefix change")
        check.setpos(left + len(change) // (channels * width))
        if check.readframes(count - right) != after:
            raise RuntimeError("Unexpected suffix change")
    return dict(
        start_frame=left,
        end_frame=right,
        original_sha256=digest(original),
        shift_seconds=(wav_info(target)[3] - count) / rate,
    )


def master(ff, raw, out, speed, retake=None):
    if not math.isfinite(speed) or not 0.5 <= speed <= 2:
        raise ValueError("Speed outside 0.5–2.0. Specify a suitable speed explicitly.")
    name = f"voice-{speed:.8g}x"
    final = out / (name + ".wav")
    mp3 = out / (name + ".mp3")
    rate, channels = wav_info(retake[0])[:2] if retake else (48000, 1)
    filters = [] if speed == 1 else [f"atempo={speed:.12g}"]
    filters.append("loudnorm=I=-16:TP=-1.5:LRA=9")
    section = out / "replacement.wav" if retake else final
    ffmpeg(
        ff,
        "-i",
        raw,
        "-af",
        ",".join(filters),
        "-ar",
        rate,
        "-ac",
        channels,
        "-c:a",
        "pcm_s16le",
        section,
    )
    result = {"speed": speed}
    if retake:
        result["retake"] = splice(retake[0], section, final, *retake[1:])
    ffmpeg(ff, "-i", final, "-b:a", "192k", mp3)
    for path in (final, mp3):
        result[path.name] = inspect_audio(ff, path)
    return result


def differences(expected, actual):
    def normalize(s):
        return re.sub(r"[\W_]+", "", s.casefold())

    a, b = normalize(expected), normalize(actual)
    if not a:
        raise ValueError("No spoken words in the script")
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return [
        dict(kind=op, offset=i, expected=a[i:j], heard=b[k:end])
        for op, i, j, k, end in matcher.get_opcodes()
        if op != "equal"
    ]


def check_text(ff, audio, script, transcript, config, out, offline):
    if transcript:
        doc = json.loads(transcript.read_text(encoding="utf-8-sig"))
    else:
        command = config.get("asr_python", [sys.executable])
        if not isinstance(command, list) or not command:
            raise ValueError("asr_python must be a command array")
        mono = out / "asr-input.wav"
        ffmpeg(ff, "-i", audio, "-ar", 16000, "-ac", 1, "-c:a", "pcm_s16le", mono)
        try:
            run(
                [
                    *command,
                    Path(__file__).with_name("transcribe.py"),
                    mono,
                    out / "transcript.json",
                    config.get("asr_model", "base"),
                    "offline" if offline else "online",
                    config.get("asr_prompt", ""),
                ]
            )
        finally:
            mono.unlink(missing_ok=True)
        doc = json.loads((out / "transcript.json").read_text(encoding="utf-8"))
    diffs = differences(script, doc["text"])
    (out / "differences.json").write_text(
        json.dumps(diffs, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return len(diffs)
