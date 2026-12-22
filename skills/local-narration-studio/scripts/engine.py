"""Isolated installation and local inference through the yovoice CLI."""

import hashlib
import http.client
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

VERSION = "0.4.1"
KOKORO = "kokoro-82m-q8"
VOX = "voxcpm2-q8"
QWEN = "qwen3-tts-base-q8"
SIZES = {KOKORO: 189549408, VOX: 2955000480, QWEN: 2695175104}
CLI_SHA = {
    "macos-arm64": "fc9afb4533b885f81ca7c0d2fbef128e0cdb49eec8e65bc7fb7f0bddc296bea3",
    "linux-x64": "4a7e6aa65c29c6701471913598634074cddede597d11a5a4c04bb6a7f51bea26",
    "windows-x64": "5659d96ec79e33e33da0a30f672d5041ea4949072cd6a6be784693c61dc3cef8",
}
FF_SHA = {
    "macos-arm64": "b1ae3173414b5fc5f538a726c4e48ea97edc0d2cdc11f103afee655c463fa742",
    "linux-x64": "c7e46fcec401dd990405049d2e2f475e2b397779df2519b544b8aab515195282",
    "windows-x64": "02fa47c83703c37df6bfe4896aab339013f62bf02c5ebf2dce6da56af04ffc0a",
}
SUFFIX = ".exe" if os.name == "nt" else ""


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run(args, **kwargs):
    result = subprocess.run(
        [str(x) for x in args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, **kwargs
    )
    if result.returncode:
        try:
            message = json.loads(result.stdout)["error"]
        except (ValueError, KeyError, TypeError):
            message = f"{Path(args[0]).name} exited with {result.returncode}"
        raise RuntimeError(message)
    return result.stdout


def target():
    cpu = platform.machine().lower()
    if sys.platform == "darwin" and cpu == "arm64":
        return "macos-arm64"
    if cpu in ("amd64", "x86_64") and sys.platform in ("win32", "linux"):
        return "windows-x64" if sys.platform == "win32" else "linux-x64"
    raise RuntimeError(f"No managed build for {sys.platform} {cpu}")


def install(folder, tool):
    arch = target()
    if tool == "yovoice":
        sha = CLI_SHA[arch]
        url = (
            f"https://github.com/leemysw/yovoice/releases/download/v{VERSION}/"
            f"yovoice-v{VERSION}-cli-{arch}.zip"
        )
    else:
        sha = FF_SHA[arch]
        with urllib.request.urlopen(
            "https://pypi.org/pypi/imageio-ffmpeg/0.6.0/json", timeout=30
        ) as r:
            urls = [x["url"] for x in json.load(r)["urls"] if x["digests"]["sha256"] == sha]
        if len(urls) != 1 or not urls[0].startswith("https://files.pythonhosted.org/"):
            raise RuntimeError("Missing pinned imageio-ffmpeg build")
        url = urls[0]

    folder.parent.mkdir(parents=True, exist_ok=True)
    if folder.exists():
        raise RuntimeError(
            f"Incomplete installation at {folder}. Choose another home or repair it."
        )
    print(f"Installing {tool} from {url}", file=sys.stderr, flush=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        archive = Path(temp) / "download.zip"
        stage = Path(temp) / "files"
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=90) as source, archive.open("wb") as dest:
                    shutil.copyfileobj(source, dest)
                break
            except (
                urllib.error.URLError,
                TimeoutError,
                ConnectionError,
                http.client.IncompleteRead,
            ):
                if attempt == 2:
                    raise
                time.sleep(2**attempt)
        if digest(archive) != sha:
            raise RuntimeError(f"{tool} SHA-256 mismatch")
        with zipfile.ZipFile(archive) as src:
            src.extractall(stage)
        if tool == "ffmpeg":
            (binary,) = (stage / "imageio_ffmpeg/binaries").glob("ffmpeg-*")
            binary.rename(stage / ("ffmpeg" + SUFFIX))
        else:
            for path in (stage / "tools/ffmpeg", stage / "tools/ocho/ocho"):
                if path.is_file():
                    path.chmod(0o755)
        exe = stage / (tool + SUFFIX)
        exe.chmod(0o755)
        run([exe, "--version" if tool == "yovoice" else "-version"])
        stage.rename(folder)


class Engine:
    def __init__(self, home, config, offline=False):
        self.home = home
        self.offline = offline
        self.config = config
        legacy = Path.home() / ".yovoice"
        default = home / "data"
        if (
            home == (Path.home() / ".config/local-narration-studio").resolve()
            and not default.exists()
            and (legacy / "yovoice.db").exists()
        ):
            default = legacy
        self.data = Path(config.get("data_dir", default)).expanduser().resolve()
        self.source = config.get("source", "modelscope")
        if self.source not in ("modelscope", "huggingface", "mirror"):
            raise ValueError("Unknown model source")

    def tool(self, name, prepare):
        if name in self.config:
            path = Path(self.config[name]).expanduser()
            if not path.is_absolute() or not path.is_file():
                raise ValueError(f"Invalid configured {name} path")
            return path
        folder = self.home / (f"yovoice-{VERSION}" if name == "yovoice" else "imageio-ffmpeg-0.6.0")
        managed = folder / (name + SUFFIX)
        if managed.is_file():
            return managed
        found = shutil.which(name)
        if found:
            return Path(found).resolve()
        if prepare and not self.offline:
            install(folder, name)
            return managed
        return None

    def call(self, *args):
        return json.loads(run([self.cli, *args, "--data-dir", self.data, "--json"]))

    def runtime_ready(self):
        doc = self.call("status")
        state = doc["state"]
        return bool(
            doc["ready"]
            and state.get("runtimeVersion") == doc["engineVersion"]
            and state.get("runtimePath")
            and Path(state["runtimePath"]).is_file()
        )

    def model_ready(self, model, verify):
        info = self.call("models", "list")
        entry = next((x for x in info["catalog"] if x["id"] == model), None)
        if not entry:
            raise RuntimeError(f"{model} missing from CLI catalog. Use yovoice {VERSION}.")
        for item in info.get("installed") or []:
            if item["id"] == model:
                path = Path(item["path"])
                if not path.is_file() or path.stat().st_size != entry["size"]:
                    return False
                if verify and digest(path) != entry["sha256"]:
                    raise RuntimeError(
                        f"Damaged model {model}. Repair using yovoice models download."
                    )
                return True
        return False

    def inspect(self, model, prepare=False, verify=False):
        self.cli = self.tool("yovoice", prepare)
        self.ff = self.tool("ffmpeg", prepare)
        if self.ff:
            run([self.ff, "-version"])
        runtime = installed = False
        if self.cli and ((prepare and not self.offline) or self.data.is_dir()):
            runtime = self.runtime_ready()
            installed = self.model_ready(model, verify)
            if prepare and not self.offline:
                if not installed:
                    needed = SIZES[model]
                    if shutil.disk_usage(self.data).free < needed + 128 * 1024**2:
                        raise RuntimeError(
                            f"Insufficient space for {model} ({needed} bytes plus working space)"
                        )
                    print(
                        f"Downloading {model} ({needed} bytes) from {self.source}", file=sys.stderr
                    )
                    self.call("models", "download", model, "--source", self.source)
                    installed = self.model_ready(model, True)
                # Kokoro installs additional runtime assets. Re-read the executable
                # after the model transaction instead of trusting an old ready flag.
                runtime = self.runtime_ready()
                if not runtime:
                    self.call("setup")
                    runtime = self.runtime_ready()
                    if not runtime:
                        raise RuntimeError("Runtime setup did not produce a usable engine")
        report = dict(
            yovoice=bool(self.cli),
            ffmpeg=bool(self.ff),
            runtime=runtime,
            model=model,
            installed=installed,
            source=self.source,
            model_bytes=SIZES[model],
            ready=bool(self.ff and runtime and installed),
        )
        if prepare and not report["ready"]:
            raise RuntimeError(f"Missing dependencies. Run prepare online. {report}")
        return report

    def synthesize(self, profile, text_file, output):
        model = profile["model"]
        args = [
            "generate",
            "--model",
            model,
            "--seed",
            profile.get("seed", 7),
            "--text-file",
            text_file,
            "--output",
            output,
        ]
        if model == KOKORO:
            args.extend(["--speaker", profile.get("speaker", "zf_xiaobei")])
        else:
            args.extend(["--reference", profile["reference"], "--option", "text_chunk_size=200"])
            if model == QWEN:
                args.extend(
                    [
                        "--language",
                        profile.get("language", "zh"),
                        "--reference-text",
                        profile.get("reference_text", ""),
                    ]
                )
            else:
                args.extend(
                    [
                        "--vox-mode",
                        "clone",
                        "--voice-description",
                        profile.get("style", ""),
                        "--guidance-scale",
                        2,
                        "--inference-steps",
                        10,
                        "--option",
                        'voxcpm2.chunk_strategy="stateless"',
                    ]
                )
        self.call(*args)
        if not output.is_file() or output.stat().st_size <= 44:
            raise RuntimeError("Empty synthesis output")
