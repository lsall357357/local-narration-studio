import hashlib
import io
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
import studio


def tone(path, frames=8000, value=b"\x10\x00"):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes(value * frames)


class Files(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.text = self.root / "test.txt"
        self.text.write_text("今天。\n\n明天。", encoding="utf-8")
        self.wav = self.root / "original.wav"
        tone(self.wav)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPTS / "studio.py", "--home", self.root, "--offline", *args],
            capture_output=True,
            text=True,
        )

    def test_original_samples_and_duration_shift(self):
        part = self.root / "part.wav"
        tone(part, 800, b"\x03\x20")
        before = engine.digest(self.wav)
        result = self.root / "mix.wav"
        info = audio.splice(self.wav, part, result, 0.2, 0.5)
        self.assertAlmostEqual(info["shift_seconds"], -0.2)
        self.assertEqual(engine.digest(self.wav), before)
        with wave.open(str(result)) as w:
            self.assertEqual(
                w.readframes(6400), b"\x10\x00" * 1600 + b"\x03\x20" * 800 + b"\x10\x00" * 4000
            )
        with self.assertRaises(ValueError):
            audio.bounds(self.wav, 0.9, 1.2)

    def test_one_off_reference_and_model_selection(self):
        args = studio.parser().parse_args(["doctor", "--reference", str(self.wav)])
        _, p = studio.resolve_voice({}, args)
        self.assertEqual(p["model"], engine.QWEN)
        self.assertEqual(p["reference_sha256"], engine.digest(self.wav))
        args.model = engine.KOKORO
        with self.assertRaises(ValueError):
            studio.resolve_voice({}, args)

    def test_missing_offline_is_non_mutating(self):
        e = engine.Engine(self.root, {}, offline=True)
        with patch.object(engine, "install") as install, patch.object(e, "call") as call:
            self.assertFalse(e.inspect(engine.KOKORO)["ready"])
            with self.assertRaises(RuntimeError):
                e.inspect(engine.KOKORO, True)
            install.assert_not_called()
            call.assert_not_called()
            self.assertFalse((self.root / "data").exists())

    def test_same_raw_for_all_speeds(self):
        args = studio.parser().parse_args(
            ["speak", "--text", str(self.text), "--out", str(self.root), "--speed", "1", "1.1"]
        )
        e = engine.Engine(self.root, {})
        e.ff = "ffmpeg"

        def master(ff, raw, folder, speed, retake):
            name = f"voice-{speed:.8g}x"
            tone(folder / (name + ".wav"))
            return {name + ext: dict(sha256="0" * 64, seconds=1.0) for ext in (".wav", ".mp3")}

        job = {}
        with (
            patch.object(e, "inspect"),
            patch.object(e, "synthesize") as make,
            patch.object(audio, "inspect_audio"),
            patch.object(audio, "master", side_effect=master) as render,
        ):
            studio.speak(e, studio.BUILTINS["zh"].copy(), args, job)
        make.assert_called_once()
        self.assertEqual(
            [(c.args[1], c.args[3]) for c in render.call_args_list],
            [(self.root / "raw.wav", 1), (self.root / "raw.wav", 1.1)],
        )

    def test_lexicon_is_single_pass(self):
        mapping = self.root / "map.json"
        mapping.write_text(json.dumps({"AB": "CD", "CD": "EF", "A": "B"}))
        self.assertEqual(studio.pronunciation("AB-CD", mapping), "CD-EF")

    def test_comparison(self):
        self.assertEqual(audio.differences("这是 AI。", "这是ai!"), [])
        self.assertEqual(audio.differences("第一段，第二段", "第一段")[0]["expected"], "第二段")

    def test_invalid_voice_and_output_reuse(self):
        res = self.cli(
            "speak", "--text", self.text, "--out", self.root / "abc", "--voice", "missing"
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse((self.root / "abc").exists())
        res = self.cli("speak", "--text", self.text, "--out", self.root)
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse((self.root / "report.json").exists())

    def test_wrong_voice_digest(self):
        voice = {"model": engine.QWEN, "reference": str(self.wav), "reference_sha256": "wrong"}
        studio.write_json(self.root / "config.json", {"voices": {"test": voice}})
        res = self.cli("doctor", "--voice", "test")
        self.assertIn("SHA-256 mismatch", res.stderr)

    def test_install_integrity(self):
        with (
            patch("urllib.request.urlopen", return_value=io.BytesIO(b"invalid")),
            patch.object(engine, "target", return_value="macos-arm64"),
        ):
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                engine.install(self.root / "bin", "yovoice")
        self.assertFalse((self.root / "bin").exists())

    def test_install_missing_only(self):
        data = {"data_dir": str(self.root)}
        cli = engine.Engine(self.root, data)
        weights = self.root / "weights"
        runtime = self.root / "server"
        history = []

        def call(*args):
            history.append(args)
            if args[0] == "status":
                return {
                    "ready": True,
                    "engineVersion": "1",
                    "state": {"runtimeVersion": "1", "runtimePath": str(runtime)},
                }
            if args[:2] == ("models", "list"):
                return {
                    "catalog": [
                        {
                            "id": engine.KOKORO,
                            "size": 3,
                            "sha256": hashlib.sha256(b"tts").hexdigest(),
                        }
                    ],
                    "installed": [{"id": engine.KOKORO, "path": str(weights)}]
                    if weights.exists()
                    else [],
                }
            if args[:2] == ("models", "download"):
                weights.write_bytes(b"tts")
                runtime.unlink(missing_ok=True)
            if args[0] == "setup":
                runtime.touch()

        with (
            patch.object(cli, "tool", return_value=sys.executable),
            patch.object(cli, "call", call),
            patch.object(engine, "run"),
            patch.object(engine.shutil, "disk_usage") as usage,
        ):
            usage.return_value.free = 10**10
            runtime.touch()
            cli.offline = True
            with self.assertRaises(RuntimeError):
                cli.inspect(engine.KOKORO, True)
            self.assertFalse(weights.exists())
            cli.offline = False
            for _ in range(2):
                self.assertTrue(cli.inspect(engine.KOKORO, True)["ready"])
            self.assertEqual(
                history.count(("models", "download", engine.KOKORO, "--source", "modelscope")), 1
            )
            self.assertEqual(history.count(("setup",)), 1)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_preserved_input_and_transcript(self):
        transcript = self.root / "asr.json"
        studio.write_json(transcript, {"text": "今天"})
        before = engine.digest(self.wav)
        result = self.cli(
            "check",
            "--text",
            self.text,
            "--audio",
            self.wav,
            "--transcript",
            transcript,
            "--out",
            self.root / "audit",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["differences"], 1)
        self.assertEqual(engine.digest(self.wav), before)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_paragraphs_and_master(self):
        class Fake:
            ff = shutil.which("ffmpeg")

            def synthesize(self, voice, text, output):
                tone(output)

        path = studio.synthesize(Fake(), {"mode": "paragraphs"}, self.root, "First.\n\nSecond.")
        self.assertEqual(audio.wav_info(path)[-1], 16000)
        report = audio.master(Fake.ff, path, self.root, 1.2)
        self.assertAlmostEqual(report["voice-1.2x.wav"]["seconds"], 2 / 1.2, delta=0.1)


if __name__ == "__main__":
    unittest.main()
