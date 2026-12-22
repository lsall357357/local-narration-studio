"""Optional Whisper worker. Its Python environment can differ from the host."""

import json
import os
import sys
import wave
from pathlib import Path


def main(wav, dest, model, mode, hint):
    import numpy as np
    import torch
    import whisper

    if model not in whisper.available_models():
        raise ValueError("Unrecognized Whisper checkpoint")
    if mode == "offline":
        cache = Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache"))
        model = str(cache / "whisper" / (model + ".pt"))
        if not Path(model).is_file():
            raise FileNotFoundError("Whisper checkpoint missing offline")
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    with wave.open(wav, "rb") as fp:
        samples = (
            np.frombuffer(fp.readframes(fp.getnframes()), dtype="<i2").astype("float32") / 32768
        )
    net = whisper.load_model(model, device="cpu")
    doc = net.transcribe(
        samples, initial_prompt=hint or None, word_timestamps=True, fp16=False, verbose=None
    )
    Path(dest).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
