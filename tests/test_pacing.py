import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/local-narration-studio/scripts"
sys.path.insert(0, str(SCRIPTS))

import audio
import engine
import pacing
import studio
import timeline

RATE = 8000
TEXT = "Hello. Bye!\n\nNext."
LIMIT = {"pause_mode": "limit", "sentence_ms": 300}
TARGET = {"pause_mode": "target", "sentence_ms": 300}


def fixture(path, lengths=(500, 160), stereo=False):
    samples = b"\x10\x12" * 4000
    chunks = [samples]
    words = [dict(word="Hello.", start=0, end=0.5)]
    for i, gap in enumerate(lengths):
        chunks.extend([b"\0\0" * (gap * 8), samples])
        t = words[-1]["end"] + gap / 1000
        words.append(dict(word=[" Bye!", " Next."][i], start=t, end=t + 0.5))
    raw = b"".join(chunks)
    if stereo:
        raw = b"".join(raw[i : i + 2] + b"\x42\x14" for i in range(0, len(raw), 2))
    with wave.open(str(path), "wb") as w:
        w.setparams((2 if stereo else 1, 2, RATE, 0, "NONE", ""))
        w.writeframes(raw)
    return dict(text=TEXT, segments=[dict(words=words, start=0, end=words[-1]["end"])])


def samples(path):
    with wave.open(str(path)) as w:
        return w.readframes(w.getnframes())


class TestPacing(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.wav = self.folder / "source.wav"
        self.doc = fixture(self.wav)
        self.script = self.folder / "input.txt"
        self.script.write_text(TEXT, encoding="utf8")

    def cli(self, *args, ok=True):
        proc = subprocess.run(
            [
                sys.executable,
                SCRIPTS / "studio.py",
                "--offline",
                "--home",
                self.folder,
                *map(str, args),
            ],
            capture_output=True,
            text=True,
        )
        if ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)
        self.assertNotEqual(proc.returncode, 0)

    def test_default_leaves_every_sample(self):
        before = engine.digest(self.wav)
        self.assertEqual(self.cli("preferences")["pauses"], {"pause_mode": "natural"})
        pacing.adjust(self.wav, TEXT, {"pause_mode": "natural"}, self.doc)
        self.assertEqual(engine.digest(self.wav), before)
        self.assertFalse((self.folder / "config.json").exists())

    def test_first_use_does_not_write_preferences(self):
        self.assertTrue(self.cli("preferences")["first_use"])
        argv = [
            "studio.py",
            "--home",
            str(self.folder),
            "--offline",
            "speak",
            "--text",
            str(self.script),
            "--out",
            str(self.folder / "take"),
        ]
        with (
            patch.object(sys, "argv", argv),
            patch.object(studio, "speak"),
            patch("builtins.print"),
        ):
            self.assertEqual(studio.main(), 0)
        self.assertFalse(self.cli("preferences")["first_use"])
        self.assertFalse((self.folder / "config.json").exists())

    def test_named_private_pace_and_opening(self):
        studio.write_json(
            self.folder / "config.json",
            {
                "voices": {
                    "reader": {
                        "model": engine.KOKORO,
                        "speed": 1.04,
                        "pauses": {"pause_mode": "limit", "sentence_ms": 420, "opening_ms": 210},
                        "paces": {"compact": {"speed": 1.16}},
                    }
                }
            },
        )
        normal = self.cli("preferences", "--voice", "reader")
        fast = self.cli("preferences", "--voice", "reader", "--pace", "compact")
        self.assertEqual(normal["speed"], 1.04)
        self.assertEqual(fast["speed"], 1.16)
        self.assertEqual(fast["pauses"], normal["pauses"])
        self.assertEqual(self.cli("preferences", "--voice", "reader"), normal)

    def test_existing_timeline_retiming_preserves_ids(self):
        rows = timeline.build(TEXT, TEXT, self.wav, 2.16, self.doc)
        rows[0]["id"] = "opening"
        result = pacing.adjust(self.wav, TEXT, LIMIT, lines=rows)
        self.assertEqual(result["alignment"], "timeline")
        after = pacing.remap({"segments": rows}, result)["segments"]
        self.assertEqual(after[0]["id"], "opening")
        self.assertEqual(after[1]["start"], 0.8)
        self.assertEqual(after[2]["end"], 1.96)

    def test_limit_does_not_extend_short_silence(self):
        original = samples(self.wav)
        report = pacing.adjust(self.wav, TEXT, LIMIT, self.doc)
        self.assertEqual([x["index"] for x in report["changes"]], [1])
        self.assertAlmostEqual(report["shift_seconds"], -0.2)
        self.assertEqual(samples(self.wav), original[:8000] + original[11200:])

    def test_distinct_paragraph_with_mapped_transcript(self):
        report = pacing.adjust(self.wav, TEXT, dict(TARGET, paragraph_ms=600), self.doc)
        words = pacing.remap(self.doc, report)["segments"][0]["words"]
        self.assertEqual([c["kind"] for c in report["changes"]], ["sentence", "paragraph"])
        self.assertEqual([w["start"] for w in words], [0, 0.8, 1.9])
        self.assertAlmostEqual(audio.wav_info(self.wav)[3] / RATE, 2.4)
        self.assertEqual(self.doc["segments"][0]["words"][1]["start"], 1)

    def test_protected_opening_and_emphasis(self):
        result = pacing.adjust(
            self.wav, TEXT, dict(TARGET, opening_ms=180), self.doc, opening=1, protect=[2]
        )
        self.assertAlmostEqual(result["changes"][0]["new_end"], 0.68)
        self.assertEqual(result["protected"], [2])
        self.assertEqual(pacing.boundaries("第一句……\n\n第二句。")[0][1:], ("paragraph", True))
        self.assertEqual(len(pacing.boundaries("版本 2.5，先试用。接着看！")), 1)
        self.assertEqual(len(pacing.boundaries("Dr. Wood. Next!")), 1)

    def test_no_confident_anchor_no_edit(self):
        before = engine.digest(self.wav)
        result = pacing.adjust(self.wav, TEXT, TARGET, dict(self.doc, text="Unrelated"))
        self.assertEqual(result["unresolved"], [1, 2])
        self.assertEqual(engine.digest(self.wav), before)

    def test_never_cut_active_second_channel(self):
        doc = fixture(self.wav, stereo=True)
        original = samples(self.wav)
        result = pacing.adjust(self.wav, TEXT, LIMIT, doc)
        self.assertEqual(result["changes"], [])
        self.assertEqual(samples(self.wav), original)

    def test_respect_long_break(self):
        doc = fixture(self.wav, (1400, 180))
        r = pacing.adjust(self.wav, TEXT, LIMIT, doc)
        self.assertEqual(r["protected"], [1])
        self.assertEqual(r["changes"], [])

    def test_preserve_clause_pauses(self):
        script = "Hello, bye! Next."
        r = pacing.adjust(self.wav, script, TARGET, dict(self.doc, text=script))
        self.assertEqual(len(r["changes"]), 1)
        self.assertAlmostEqual(r["changes"][0]["start"], 1.5)

    def test_acoustic_matching_with_and_without_ambiguity(self):
        result = pacing.adjust(self.wav, "One. Two. End.", LIMIT)
        self.assertEqual(len(result["changes"]), 1)
        before = engine.digest(self.wav)
        self.assertEqual(pacing.adjust(self.wav, "One. End.", LIMIT)["unresolved"], [1])
        self.assertEqual(engine.digest(self.wav), before)

    def test_preference_scope_and_overrides(self):
        cfg = self.folder / "config.json"
        other = {"model": engine.KOKORO, "speaker": "example", "cpm": 260}
        studio.write_json(cfg, {"voices": {"other": other}, "language": "en"})
        self.cli(
            "preferences", "--voice", "zh", "--sentence-ms", "280", "--speed", "1.05", "--save"
        )
        self.assertEqual(self.cli("preferences", "--voice", "zh")["pauses"]["sentence_ms"], 280)
        before = engine.digest(cfg)
        self.assertEqual(
            self.cli("preferences", "--voice", "zh", "--pace", "natural")["pauses"]["pause_mode"],
            "natural",
        )
        self.assertEqual(
            self.cli("preferences", "--pace", "compact", "--speed", "1.15")["speed"], 1.15
        )
        self.cli("preferences", "--sentence-ms", "15", "--save", ok=False)
        self.cli("preferences", "--speed", "3", "--save", ok=False)
        self.assertEqual(engine.digest(cfg), before)
        self.assertEqual(studio.read_json(cfg)["voices"]["other"], other)
        self.assertEqual(studio.read_json(cfg)["language"], "en")

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_repace_pcm_and_export(self):
        before = engine.digest(self.wav)
        trans = self.folder / "asr.json"
        studio.write_json(trans, dict(self.doc, audio_sha256=before))
        out = self.folder / "cut"
        report = self.cli(
            "repace",
            "--audio",
            self.wav,
            "--text",
            self.script,
            "--transcript",
            trans,
            "--sentence-ms",
            300,
            "--paragraph-ms",
            410,
            "--pause-mode",
            "target",
            "--out",
            out,
        )
        self.assertEqual(engine.digest(self.wav), before)
        self.assertEqual(report["pacing"]["unresolved"], [])
        final = out / "paced.wav"
        doc = timeline.read_source(final)
        self.assertAlmostEqual(doc["duration"], 2.21)
        self.assertEqual(len(doc["cues"]), 3)
        self.assertEqual(doc["cues"][2]["start"], 1.71)
        self.assertIn("00:00:01,710", (out / report["srt"]).read_text())
        self.assertEqual(doc["media"]["paced.mp3"], engine.digest(out / "paced.mp3"))
        self.assertEqual(
            studio.read_json(out / "paced-asr/transcript.json")["audio_sha256"],
            engine.digest(final),
        )
        self.cli(
            "repace",
            "--audio",
            final,
            "--text",
            self.script,
            "--transcript",
            trans,
            "--sentence-ms",
            200,
            "--out",
            self.folder / "bad",
            ok=False,
        )

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_speak_one_take_multiple_tempos(self):
        args = studio.parser().parse_args(
            [
                "speak",
                "--text",
                str(self.script),
                "--out",
                str(self.folder),
                "--speed",
                "1",
                "1.15",
                "--sentence-ms",
                "300",
                "--transcribe",
            ]
        )
        worker = engine.Engine(self.folder, {}, offline=True)
        worker.ff = shutil.which("ffmpeg")
        job = {}

        def times(ff, wav, *args):
            ratio = (audio.wav_info(wav)[3] / 48000) / 2.16
            data = json.loads(json.dumps(self.doc))
            for w in data["segments"][0]["words"]:
                w["start"] *= ratio
                w["end"] *= ratio
            return data

        with (
            patch.object(worker, "inspect", return_value={}),
            patch.object(
                worker, "synthesize", side_effect=lambda p, t, d: shutil.copyfile(self.wav, d)
            ) as synth,
            patch.object(audio, "transcript_doc", side_effect=times),
        ):
            studio.speak(worker, studio.BUILTINS["zh"], args, job)
        synth.assert_called_once()
        for export in job["exports"]:
            self.assertEqual(len(export["pacing"]["changes"]), 1)
            change = export["pacing"]["changes"][0]
            self.assertAlmostEqual(change["new_end"] - change["new_start"], 0.3)
            doc = timeline.read_source(self.folder / f"voice-{export['speed']:g}x.wav")
            self.assertEqual(doc["speed"], export["speed"])
            self.assertLessEqual(doc["cues"][-1]["end"], doc["duration"] + 0.001)
