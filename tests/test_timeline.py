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
import speech
import studio
import timeline


class Timelines(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.master = self.tmp / "take.wav"
        with wave.open(str(self.master), "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", ""))
            w.writeframes(b"\x01\x00" * 24000)
        self.lines = "调用。重配。结尾。"
        self.words = dict(
            text=self.lines,
            segments=[
                dict(
                    words=[
                        dict(word=w, start=i + 0.1, end=i + 0.9)
                        for i, w in enumerate(["调用。", "重配。", "结尾。"])
                    ]
                )
            ],
        )
        self.cues = timeline.build(self.lines, self.lines, self.master, 3, self.words)
        self.hash = engine.digest(self.master)
        self.doc = dict(media={self.master.name: self.hash}, complete=True, cues=self.cues)

    def test_polyphones_reported_even_with_verbatim_transcript(self):
        self.assertEqual(speech.differences(self.lines, self.words["text"]), [])
        self.assertEqual([r["term"] for r in speech.risks(self.lines)], ["调用", "重配"])
        self.assertEqual([c["timing"] for c in self.cues], ["asr"] * 3)
        self.assertEqual(self.cues[1]["start"], 1.1)

    def test_spoken_substitutions_and_caption_spelling(self):
        path = self.tmp / "lexicon.json"
        studio.write_json(path, {"ABC": "Alpha"})
        text = "ABC。重配。"
        spoken = studio.pronunciation(text, path, {"ABC": "Other", "重配": "重新配音"})
        self.assertEqual(spoken, "Alpha。重新配音。")
        cues = timeline.build(text, spoken, self.master, 3)
        self.assertEqual(cues[1]["spoken"], "重新配音。")
        self.assertEqual(cues[1]["text"], "重配。")
        self.assertTrue(all(c["timing"] == "estimated" for c in cues))

    def test_asr_risks_never_silently_dropped(self):
        for a, b, tag in [
            ("剪", "减", "possible_homophone"),
            ("21万", "12万", "number_review"),
            ("一点二", "1.2", "number_format"),
            ("二十一万", "21万", "number_format"),
            ("25%", "2.5%", "number_review"),
            ("甲乙", "甲", "content_review"),
        ]:
            self.assertEqual(speech.differences(a, b)[0]["review"], tag)
        rows = speech.differences(self.lines, "调用。结尾。")
        speech.locate(rows, self.cues)
        self.assertEqual(rows[0]["cue_id"], "c0002")

    def test_collapsed_repeat_is_marked_and_preserved(self):
        text = "共计21件"
        rows = speech.differences(text, text + text)
        words = [dict(word=c, start=i, end=i + 1) for i, c in enumerate(text)]
        repeat = [dict(word=c, start=5, end=5) for c in text]
        doc = dict(segments=[dict(words=words), dict(words=repeat)])
        speech.flag_collapsed_repeats(rows, doc)
        self.assertEqual(rows[0]["review"], "possible_asr_repeat")
        self.assertEqual(rows[0]["heard"], text)
        doc["segments"][-1]["words"] = words
        rows = speech.differences(text, text + text)
        speech.flag_collapsed_repeats(rows, doc)
        self.assertEqual(rows[0]["review"], "number_review")

    def test_unusable_word_times_are_not_measurements(self):
        self.words["segments"][0]["words"][-1]["end"] = 3.9
        cues = timeline.build(self.lines, self.lines, self.master, 3, self.words)
        self.assertEqual([c["timing"] for c in cues], ["estimated"] * 3)

    def test_reject_transcript_of_other_audio(self):
        path = self.tmp / "asr.json"
        studio.write_json(path, dict(self.words, audio_sha256="0" * 64))
        with self.assertRaisesRegex(ValueError, "different recording"):
            audio.transcript_doc(None, self.master, path, {}, self.tmp, True)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg not installed")
    def test_cue_pickup_keeps_speed_and_updates_srt(self):
        timeline.export(self.tmp / "take", self.doc["media"], 3, self.cues, speed=1.2)
        line = self.tmp / "pickup.txt"
        line.write_text("替换。", encoding="utf-8")
        folder = self.tmp / "out"
        folder.mkdir()
        args = studio.parser().parse_args(
            [
                "speak",
                "--out",
                str(folder),
                "--text",
                str(line),
                "--replace",
                str(self.master),
                "--cue",
                "c0002",
            ]
        )
        worker = engine.Engine(self.tmp, {}, offline=True)
        worker.ff = shutil.which("ffmpeg")
        job = {}
        with (
            patch.object(worker, "inspect", return_value={}),
            patch.object(
                worker,
                "synthesize",
                side_effect=lambda p, source, target: shutil.copyfile(self.master, target),
            ),
        ):
            studio.speak(worker, studio.BUILTINS["zh"].copy(), args, job)
        export = job["exports"][0]
        self.assertEqual(export["speed"], 1.2)
        doc = timeline.read_source(folder / "voice-1.2x.wav")
        self.assertEqual(doc["edit"]["replaced_ids"], ["c0002"])
        self.assertEqual(doc["cues"][1]["text"], "替换。")
        self.assertAlmostEqual(
            doc["cues"][-1]["start"], 2.1 + doc["edit"]["shift_seconds"], places=5
        )
        self.assertIn("替换", (folder / export["srt"]).read_text(encoding="utf-8"))
        self.assertEqual(self.hash, engine.digest(self.master))

    def test_retake_preserves_other_ids_and_moves_suffix(self):
        change = dict(
            start_frame=8000, end_frame=16000, shift_seconds=-0.25, original_sha256=self.hash
        )
        pickup = timeline.build("替换。", "替换。", self.master, 0.75)
        cues, edit = timeline.retime(self.doc, pickup, change, 8000)
        self.assertEqual(edit["replaced_ids"], ["c0002"])
        self.assertEqual(cues[0], self.cues[0])
        self.assertEqual(cues[-1]["id"], "c0003")
        self.assertEqual(cues[-1]["start"], 1.85)
        self.assertEqual(cues[1]["end"], 1.75)
        self.assertEqual(self.cues[-1]["start"], 2.1)

    def test_partial_cue_has_no_invented_full_script(self):
        change = dict(
            start_frame=12000, end_frame=16000, shift_seconds=0, original_sha256=self.hash
        )
        cues, edit = timeline.retime(self.doc, [], change, 8000)
        info = timeline.export(self.tmp / "partial", self.doc["media"], 3, cues, edit=edit)
        self.assertTrue(info["needs_alignment"])
        self.assertFalse((self.tmp / "partial.srt").exists())

    def test_reject_stale_and_duplicate_ids(self):
        timeline.export(self.tmp / "take", self.doc["media"], 3, self.cues)
        self.assertEqual(timeline.read_source(self.master)["cues"], self.cues)
        self.cues[-1]["id"] = "c0001"
        timeline.export(self.tmp / "take", self.doc["media"], 3, self.cues)
        with self.assertRaises(ValueError):
            timeline.read_source(self.master)
        self.master.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "does not match"):
            timeline.read_source(self.master)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg not installed")
    def test_check_exports_review_clips_without_mutating_input(self):
        script = self.tmp / "script.txt"
        script.write_text(self.lines, encoding="utf-8")
        studio.write_json(self.tmp / "words.json", self.words)
        out = self.tmp / "review"
        result = subprocess.run(
            [
                sys.executable,
                SCRIPTS / "studio.py",
                "--home",
                self.tmp,
                "--offline",
                "check",
                "--audio",
                self.master,
                "--text",
                script,
                "--transcript",
                self.tmp / "words.json",
                "--clips",
                "--out",
                out,
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["asr_cues"], 3)
        self.assertEqual(len(report["clips"]), 2)
        self.assertTrue((out / report["clips"][0]["file"]).is_file())
        self.assertIn("重配", (out / "take.srt").read_text(encoding="utf-8"))
        self.assertEqual(engine.digest(self.master), self.hash)
