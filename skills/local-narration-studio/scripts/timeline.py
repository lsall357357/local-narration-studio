"""Portable media-bound cue sheet and SRT. No renderer or speech model required."""

import difflib
import json
import re
import wave
from array import array
from bisect import bisect_left
from pathlib import Path

from engine import digest
from speech import norm, risks

SCHEMA = "narration-timeline/v1"


def phrases(text):
    parts = re.split(r"(?<=[。！？!?；;，,])(?<!\d,)|(?<=\.)(?=\s)|\n+", text)
    result = []
    for part in parts:
        if norm(part):
            result.append(part.strip())
        elif result:
            result[-1] += part.strip()
    return result or [text]


def pauses(path):
    """Get local low-energy boundaries on the actual PCM master."""
    try:
        with wave.open(str(path), "rb") as src:
            if src.getsampwidth() != 2:
                return []
            step = max(1, src.getframerate() // 50)
            edges, start = [], None
            while True:
                pos = src.tell() / src.getframerate()
                buf = src.readframes(step)
                if not buf:
                    break
                if max(map(abs, array("h", buf))) < 320:
                    if start is None:
                        start = pos
                elif start is not None:
                    if pos - start >= 0.08:
                        edges.append((pos + start) / 2)
                    start = None
            return edges
    except (wave.Error, EOFError):
        return []


def anchors(text, transcript, duration):
    """Map matching characters to measured word edges, never guess ASR edges."""
    if not transcript:
        return {}, {}
    observed, starts, ends = [], {}, {}
    raw = []
    n = 0
    prev = 0
    for segment in transcript.get("segments", []):
        for word in segment.get("words", []):
            raw.append(word["word"])
            unit = norm(word["word"])
            if not unit:
                continue
            a, b = float(word["start"]), float(word["end"])
            if not (prev - 0.001 <= a <= b <= duration + 0.05 and a >= 0):
                return {}, {}
            if b > a:
                starts[n] = a
                ends[n + len(unit) - 1] = min(b, duration)
            prev = b
            observed.append(unit)
            n += len(unit)
    observed = "".join(observed)
    if not observed or norm("".join(raw)) != norm(transcript["text"]):
        return {}, {}
    matcher = difflib.SequenceMatcher(None, text, observed, autojunk=False)
    if matcher.ratio() < 0.72:
        return {}, {}
    mapped = {}
    for i, j, size in matcher.get_matching_blocks():
        mapped.update((i + k, j + k) for k in range(size))
    return (
        {i: starts[j] for i, j in mapped.items() if j in starts},
        {i: ends[j] for i, j in mapped.items() if j in ends},
    )


def build(display, spoken, wav, duration, transcript=None, lines=None, changes=()):
    shown, said = phrases(display), phrases(spoken)
    if lines:
        shown, said = zip(*[(c["text"], c["spoken"]) for c in lines])
    if len(shown) != len(said) or len(shown) * 0.025 > duration:
        shown, said = [display], [spoken]
    text = "".join(map(norm, said))
    if not text:
        raise ValueError("No alignable text")
    starts, ends = anchors(text, transcript, duration)
    quiet = pauses(wav) if len(said) > 1 and wav.suffix.lower() == ".wav" else []
    points = [0]
    for line in said:
        points.append(points[-1] + len(norm(line)))
    # Pin reliable boundaries first. Interpolate only between neighbouring anchors.
    boundaries = {0: 0.0, len(said): duration}
    for i, pos in enumerate(points[1:-1], 1):
        a, b = ends.get(pos - 1), starts.get(pos)
        if a is not None and b is not None:
            boundaries[i] = (a + b) / 2
    for change in changes:
        if change["offset"] in points[1:-1]:
            boundaries.setdefault(
                points.index(change["offset"]), (change["new_start"] + change["new_end"]) / 2
            )
    pinned = sorted(boundaries)
    for lft, rgt in zip(pinned, pinned[1:]):
        a, b = boundaries[lft], boundaries[rgt]
        if b - a < (rgt - lft) * 0.01 and transcript:
            return build(display, spoken, wav, duration, lines=lines)
        for i in range(lft + 1, rgt):
            t = a + (b - a) * (points[i] - points[lft]) / (points[rgt] - points[lft])
            k = bisect_left(quiet, t)
            near = min(quiet[max(0, k - 1) : k + 1] or [t], key=lambda v: abs(v - t))
            lo, hi = boundaries[i - 1] + 0.01, b - (rgt - i) * 0.01
            boundaries[i] = min(hi, max(lo, near if abs(near - t) < 0.24 else t))
    cues = []
    for i, (display_line, spoken_line) in enumerate(zip(shown, said)):
        a, b = boundaries[i], boundaries[i + 1]
        start, end = starts.get(points[i]), ends.get(points[i + 1] - 1)
        measured = start is not None and end is not None and a - 0.001 <= start < end <= b + 0.001
        if measured:
            a, b = max(a, start), min(b, end)
        cues.append(
            dict(
                id=f"c{i + 1:04}",
                text=display_line,
                spoken=spoken_line,
                start=round(a, 6),
                end=round(b, 6),
                timing="asr" if measured else "estimated",
            )
        )
    if lines and len(lines) == len(cues):
        for c, old in zip(cues, lines):
            c["id"] = old["id"]
    return cues


def read_source(audio, explicit=None):
    path = explicit or audio.with_suffix(".timeline.json")
    if not explicit and (not path.is_file() or path.is_symlink()):
        return None
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Missing or oversized timeline")
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    if doc["schema"] != SCHEMA or digest(audio) not in doc["media"].values():
        raise ValueError("Timeline does not match the source recording")
    if not isinstance(doc["complete"], bool) or not isinstance(doc["cues"], list):
        raise ValueError("Invalid timeline")
    if doc["complete"] and not doc["cues"]:
        raise ValueError("Empty source timeline")
    if audio.suffix.lower() == ".wav":
        with wave.open(str(audio), "rb") as fp:
            if abs(fp.getnframes() / fp.getframerate() - doc["duration"]) > 0.001:
                raise ValueError("Invalid timeline duration")
    ids = set()
    end = 0
    for c in doc["cues"]:
        c.setdefault("spoken", c["text"])
        if not (
            isinstance(c["id"], str)
            and c["id"]
            and isinstance(c["text"], str)
            and isinstance(c["spoken"], str)
            and c["timing"] in ("verified", "asr", "estimated")
            and end <= c["start"] < c["end"] <= doc["duration"] + 0.001
            and c["id"] not in ids
        ):
            raise ValueError("Invalid or duplicate source cue")
        ids.add(c["id"])
        end = c["end"]
    return doc


def retime(previous, pickup, change, rate):
    start, end = change["start_frame"] / rate, change["end_frame"] / rate
    delta = change["shift_seconds"]
    edit = dict(
        parent_sha256=change["original_sha256"],
        start=start,
        old_end=end,
        new_end=end + delta,
        shift_seconds=delta,
    )
    if previous and change["original_sha256"] not in previous["media"].values():
        raise ValueError("Original recording changed during retake")
    if not previous or not previous["complete"]:
        return [], edit
    before, after, removed = [], [], []
    for c in previous["cues"]:
        if c["end"] <= start + 0.5 / rate:
            before.append(dict(c, end=min(c["end"], start)))
        elif c["start"] >= end - 0.5 / rate:
            after.append(
                dict(
                    c, start=round(max(c["start"], end) + delta, 6), end=round(c["end"] + delta, 6)
                )
            )
        elif c["start"] < start - 0.5 / rate or c["end"] > end + 0.5 / rate:
            edit["needs_alignment"] = True
            return [], edit
        else:
            removed.append(c["id"])
    edit["replaced_ids"] = removed
    used = {c["id"] for c in previous["cues"]}
    for i, c in enumerate(pickup):
        key = removed[i] if i < len(removed) else f"pickup-{i + 1}"
        while i >= len(removed) and key in used:
            key += "a"
        c.update(id=key, start=round(start + c["start"], 6), end=round(start + c["end"], 6))
    return before + pickup + after, edit


def stamp(value):
    h, r = divmod(round(value * 1000), 3600000)
    m, r = divmod(r, 60000)
    s, ms = divmod(r, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def export(path, media, duration, cues, *, speed=None, edit=None):
    doc = dict(
        schema=SCHEMA, media=media, duration=duration, speed=speed, complete=bool(cues), cues=cues
    )
    if edit:
        doc["edit"] = edit
    items = []
    for c in cues:
        for item in risks(c["text"]):
            item.update(cue_id=c["id"], start=c["start"], end=c["end"], timing=c["timing"])
            items.append(item)
    doc["listen"] = items
    out = Path(str(path) + ".timeline.json")
    result = dict(
        timeline=out.name,
        cues=len(cues),
        asr_cues=sum(c["timing"] == "asr" for c in cues),
        listen=len(items),
        needs_alignment=not bool(cues),
    )
    if cues and all(round(c["start"] * 1000) < round(c["end"] * 1000) for c in cues):
        srt = Path(str(path) + ".srt")
        srt.write_text(
            "".join(
                f"{i}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{' '.join(c['text'].splitlines())}\n\n"
                for i, c in enumerate(cues, 1)
            ),
            encoding="utf-8",
        )
        doc["draft_srt_sha256"] = digest(srt)
        result["srt"] = srt.name
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result
