"""Voice-specific tempo and conservative editing of measured PCM silence."""

import copy
import json
import math
import os
import re
import sys
import tempfile
import wave
from array import array
from itertools import groupby

import timeline
from speech import norm

PRESETS = {
    "natural": {"pause_mode": "natural"},
    "relaxed": {"speed": 0.95, "pause_mode": "natural"},
    "compact": {"speed": 1.08, "pause_mode": "limit", "sentence_ms": 320, "paragraph_ms": 450},
}
FIELDS = ("sentence_ms", "paragraph_ms", "opening_ms")
MODES = ("natural", "limit", "target")


def options(parser):
    parser.add_argument("--pace", help="natural, relaxed, compact or a private voice preset")
    parser.add_argument("--pause-mode", choices=MODES)
    for key in FIELDS:
        parser.add_argument(
            "--" + key.replace("_", "-"), type=int, help="Final silence in milliseconds"
        )


def resolve(profile, args):
    """Resolve one run. A named preset overrides the stored default."""
    settings = dict(profile.get("pauses", {}))
    if args.pace:
        choices = {**PRESETS, **profile.get("paces", {})}
        if args.pace not in choices:
            raise ValueError("Unknown pace: " + args.pace)
        named = choices[args.pace].copy()
        if "speed" in named:
            profile["speed"] = named.pop("speed")
            profile.pop("cpm", None)
        settings.update(named)
    for key in ("pause_mode", *FIELDS):
        if getattr(args, key) is not None:
            settings[key] = getattr(args, key)
    if not args.pause_mode and any(getattr(args, k) is not None for k in FIELDS):
        if settings.get("pause_mode", "natural") == "natural":
            settings["pause_mode"] = "limit"
    settings.setdefault("pause_mode", "natural")
    if settings["pause_mode"] not in MODES or set(settings) - set(FIELDS) - {"pause_mode"}:
        raise ValueError("Invalid pause settings")
    for k in FIELDS:
        if k in settings and (type(settings[k]) is not int or not 80 <= settings[k] <= 3000):
            raise ValueError(f"{k} must be 80–3000 ms")
    if settings["pause_mode"] != "natural" and not any(k in settings for k in FIELDS):
        raise ValueError("Specify --sentence-ms or --paragraph-ms")
    if getattr(args, "opening_sentences", 0) < 0:
        raise ValueError("Opening sentence count cannot be negative")
    if (
        hasattr(args, "opening_sentences")
        and args.opening_ms is not None
        and not args.opening_sentences
    ):
        raise ValueError("Use --opening-sentences N with --opening-ms")
    if getattr(args, "opening_sentences", 0) and "opening_ms" not in settings:
        raise ValueError("Specify --opening-ms for the opening")
    return settings


def save(path, config):
    """Atomically store only explicitly requested settings in the private home."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError("Refusing to replace a linked configuration")
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, delete=False, encoding="utf-8"
    ) as f:
        try:
            json.dump(config, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.write("\n")
            f.close()
            os.replace(f.name, path)
        finally:
            if os.path.exists(f.name):
                os.unlink(f.name)


def boundaries(text):
    """Offsets in normalized spoken text, with blank lines marking paragraphs."""
    pattern = r"""(?:[。！？!?…]+|(?:\.(?=\s|$))|\.{3,})[”’」』"')）]*\s*|\n[ \t]*\n\s*"""
    result = []
    pos = 0
    last = 0
    for match in re.finditer(pattern, text):
        chunk = text[last : match.end()]
        if not norm(chunk):
            continue
        pos += len(norm(chunk))
        last = match.end()
        if last == len(text):
            break
        if re.search(r"\b(?:Mr|Mrs|Dr|Prof|Ms|St|e\.g|i\.e)\.\s*$", chunk, re.I):
            continue
        symbol = match.group()
        result.append(
            (
                pos,
                "paragraph" if symbol.count("\n") >= 2 else "sentence",
                "…" in symbol or "..." in symbol or "——" in chunk[-6:],
            )
        )
    return result


def quiet_ranges(samples, rate, channels):
    """5 ms RMS windows. Require quiet on both channels and reject sharp transients."""
    step = max(1, round(rate / 200))
    stride = step * channels
    levels = []
    for i in range(0, len(samples), stride):
        block = samples[i : i + stride]
        levels.append(
            max(
                math.sqrt(sum(v * v for v in block[c::channels]) / (len(block) // channels))
                for c in range(channels)
            )
        )
    quiet = [v < 150 for v in levels]
    for i in range(1, len(quiet) - 1):
        if quiet[i - 1] and quiet[i + 1] and levels[i] < 300:
            quiet[i] = True
    a = 0
    for low, group in groupby(quiet):
        b = a + sum(1 for _ in group)
        if low and a and b < len(quiet) and (b - a) * step >= rate * 0.08:
            if max(map(abs, samples[a * stride : b * stride])) < 1800:
                yield a * step, b * step
        a = b


def match_gaps(text, marks, gaps, rate, duration, doc, lines=None):
    body = norm(text)
    starts, ends = timeline.anchors(body, doc, duration)
    result = {}
    if not doc and lines:
        pos = 0
        for line in lines:
            n = len(norm(line["spoken"]))
            if line["timing"] in ("asr", "verified") and n:
                starts[pos] = line["start"]
                ends[pos + n - 1] = line["end"]
            pos += n
    if not doc and not starts:
        # Without word evidence require one unambiguous gap per clause and
        # agreement with the script's relative timing. Never edit by text alone.
        parts = timeline.phrases(text)
        if len(gaps) == len(parts) - 1:
            pos = 0
            for phrase, (a, b) in zip(parts, gaps):
                pos += len(norm(phrase))
                if abs((a + b) / 2 / rate - duration * pos / len(body)) <= min(
                    0.45, duration * 0.12
                ):
                    result[pos] = (a, b)
        return result
    for pos, _, _ in marks:
        left = next((ends[p] for p in range(pos - 1, pos - 4, -1) if p in ends), None)
        right = next((starts[p] for p in range(pos, pos + 3) if p in starts), None)
        if left is None or right is None or right - left > 1.8:
            continue
        matches = []
        for a, b in gaps:
            start, end = a / rate, b / rate
            mid = (start + end) / 2
            if (
                start <= left + (0.15 if pos - 1 in ends else 0.32)
                and end >= right - (0.23 if pos in starts else 0.35)
                and left - 0.26 <= mid <= right + 0.26
                and abs(mid - (left + right) / 2) <= 0.32
            ):
                matches.append((a, b))
        if len(matches) == 1:
            result[pos] = matches[0]
    return result


def adjust(path, text, settings, doc=None, *, protect=(), opening=0, lines=None):
    """Change only the center of selected internal silences. Keep edge samples."""
    if opening < 0:
        raise ValueError("Opening sentence count cannot be negative")
    marks = boundaries(text)
    if any(i < 1 or i > len(marks) for i in protect):
        raise ValueError("Protected boundary outside script")
    report = dict(
        settings=settings,
        boundaries=len(marks),
        changes=[],
        unresolved=[],
        protected=[],
        alignment="words"
        if doc
        else (
            "timeline" if lines and any(c["timing"] != "estimated" for c in lines) else "acoustic"
        ),
        shift_seconds=0,
    )
    if not marks or settings["pause_mode"] == "natural":
        return report
    with wave.open(str(path), "rb") as src:
        params = src.getparams()
        rate, ch = params.framerate, params.nchannels
        if params.sampwidth != 2 or ch not in (1, 2):
            raise ValueError("Pacing requires mono or stereo PCM16 WAV")
        samples = array("h", src.readframes(params.nframes))
    if sys.byteorder == "big":
        samples.byteswap()
    gaps = list(quiet_ranges(samples, rate, ch))
    links = match_gaps(text, marks, gaps, rate, params.nframes / rate, doc, lines)
    out = array("h")
    cursor = shift = 0
    used = list(links.values())
    for i, (pos, kind, emphasis) in enumerate(marks, 1):
        ms = settings.get(kind + "_ms", settings.get("sentence_ms"))
        if i <= opening:
            ms = settings["opening_ms"]
        if not ms:
            continue
        if i in protect or emphasis:
            report["protected"].append(i)
            continue
        pair = links.get(pos)
        if not pair or used.count(pair) > 1 or pair[0] < cursor:
            report["unresolved"].append(i)
            continue
        a, b = pair
        target = round(rate * ms / 1000)
        if b - a >= 1.2 * rate:
            report["protected"].append(i)
            continue
        delta = target - (b - a)
        if not delta or (delta > 0 and settings["pause_mode"] == "limit"):
            continue
        edge = min(b - a, target) // 2
        left = samples[a * ch : (a + edge) * ch]
        right = samples[(b - edge) * ch : b * ch]
        fade = min(edge, round(rate * 0.008))
        for n in range(fade):
            for c in range(ch):
                j = n * ch + c
                left[-1 - j] = round(left[-1 - j] * n / fade)
                right[j] = round(right[j] * n / fade)
        out.extend(samples[cursor * ch : a * ch])
        out.extend(left)
        out.extend(array("h", [0]) * ((target - 2 * edge) * ch))
        out.extend(right)
        report["changes"].append(
            dict(
                index=i,
                offset=pos,
                kind=kind,
                start=a / rate,
                end=b / rate,
                new_start=(a + shift) / rate,
                new_end=(a + shift + target) / rate,
            )
        )
        shift += delta
        cursor = b
    if report["changes"]:
        out.extend(samples[cursor * ch :])
        if sys.byteorder == "big":
            out.byteswap()
        with wave.open(str(path), "wb") as dst:
            dst.setparams(params)
            dst.writeframes(out.tobytes())
        report["shift_seconds"] = shift / rate
    return report


def remap(doc, report):
    """Transport existing ASR evidence through the exact sample edits."""

    def move(t):
        shift = 0
        for change in report["changes"]:
            if t < change["start"]:
                break
            if t < change["end"]:
                fraction = (t - change["start"]) / (change["end"] - change["start"])
                return change["new_start"] + fraction * (change["new_end"] - change["new_start"])
            shift = change["new_end"] - change["end"]
        return t + shift

    aligned = copy.deepcopy(doc)
    for seg in aligned.get("segments", []):
        for unit in [seg, *seg.get("words", [])]:
            for key in ("start", "end"):
                if key in unit:
                    unit[key] = round(move(unit[key]), 6)
    return aligned
