# Local Narration Studio · 本地配音助手

**Offline text-to-speech (TTS) and voiceover for Codex and AI agents.** Generate narration, reuse a voice, replace one passage without changing the surrounding WAV samples and compare the result against the script. Runs locally after setup. No cloud TTS API key.

给视频、播客和长文做本地配音。首次使用会先检查环境，按需下载缺少的引擎和模型。支持中文和英文内置音色、授权声音克隆、整稿或分段合成、多倍速导出、局部重配和转写核对。合成前可标出中文多音字和数字，核听时可直接截取易读错的短句。

**[下载技能 ZIP](https://github.com/lsall357357/local-narration-studio/releases/latest/download/local-narration-studio.zip)**　·　[配套技能 · 视频音画同步与成片验收](https://github.com/lsall357357/video-sync-qa)　·　[Agent 安装说明](AGENTS.md)

## 安装 Skill · Install

有 Node.js 时，在目标项目目录运行以下命令，选择使用的 Agent。

```sh
npx skills add lsall357357/local-narration-studio --skill local-narration-studio
```

**豆包 / WorkBuddy 对话安装**　可复制下面这句话给支持安装本地技能的助手。

> 请从 https://github.com/lsall357357/local-narration-studio/tree/main/skills/local-narration-studio 安装 本地配音助手（local-narration-studio），检查运行环境并告诉我是否可用。如果当前环境无法直接安装，请给我技能 ZIP 下载地址和手动导入步骤。

**手动导入**　支持上传技能的客户端可使用上方 ZIP，包内根目录含 `SKILL.md`。仅支持解压安装时，将内容解压到技能目录下名为 `local-narration-studio` 的子文件夹。运行时需允许执行本地脚本。合成需要 Python 3.9+。首次使用按需下载配音引擎和模型，ZIP 不含音色或模型。

## Quick start · 快速开始

With Python 3.9+ and Git, run from the repository root after cloning. No Python packages are required for synthesis.

```sh
git clone https://github.com/lsall357357/local-narration-studio.git
cd local-narration-studio
S="$PWD/skills/local-narration-studio/scripts/studio.py"
printf '欢迎收听今天的节目。\n' > demo.txt
python3 "$S" speak --voice zh --text demo.txt --out outputs/demo
```

To install as a Codex skill, use the built-in installer with access to this repository.

```text
Use $skill-installer to install https://github.com/lsall357357/local-narration-studio/tree/main/skills/local-narration-studio
```

安装后可以这样调用。

> 用 $local-narration-studio 给这份稿子配音。保留原速，另导出 1.1 倍的 WAV 和 MP3。

> 用我提供的参考音重配第 12 到第 18 秒。保留其余原声，告诉我后面的字幕需要移动多少秒。

> Check this recording against my script. Keep the edited audio unchanged and flag likely omissions.

## 语速和句间停顿 · Pacing

可以单独调整说话速度和停顿。默认保留自然节奏。需要更紧凑时，只缩短过长的句间空白，或者分别指定句间和段间的停顿时长。已有干声也能直接调整，保留原文件，更新 WAV、MP3、SRT 和时间轴。

> 语速不变，句间超过 0.4 秒的停顿缩到 0.4 秒，转折处留白。以后这个音色都按这个习惯来。

> 开头两句节奏紧一点，后面恢复正常。只改这一次。

Use `preferences` to preview or remember per-voice choices locally. Use `speak` for a new take or `repace` for an existing PCM16 WAV. Silence detection skips ambiguous gaps. Local word timestamps improve coverage. See [pacing modes and examples](skills/local-narration-studio/references/usage.md#pacing).

### What runs locally · 工作方式

| Task | Behavior |
|---|---|
| First run | Reuse known local tools. Install missing yovoice CLI, FFmpeg, the selected model and audio.cpp in user space. |
| Built-in speech | Kokoro-82M Q8, about 190 MB plus runtime. Use `--voice zh` or `--voice en`. |
| Voice cloning | Supply an authorized sample via `--reference`. Qwen3-TTS Base Q8 uses about 2.70 GB of weights. Select `--model voxcpm2-q8` for VoxCPM2 Q8, about 2.96 GB. |
| Speed variants | Keep `raw.wav`. Each WAV/MP3 pair comes independently from the same take. |
| Pickups | Replace a precise time range in PCM16 WAV and report the exact timing shift. |
| Content review | Compare local transcript JSON or optionally run Whisper. Verify uncertain passages by ear. |

**新机器无需提前下载所有模型。** 未指定音色时使用内置中文音色。首次下载需要联网，默认模型源为 ModelScope，可用 `--source huggingface` 切换。执行 `prepare` 可提前安装，执行 `--offline doctor --verify` 可核对已有模型。若只检查成品录音，无须安装合成模型。文稿、参考音、生成历史和输出保留在本机，请妥善保管。

Managed builds target Apple Silicon macOS, Linux x86-64 with glibc and Windows x64. First-run synthesis was exercised on Apple Silicon macOS. Windows users can run `py -3 skills/local-narration-studio/scripts/studio.py --help`. See [commands and private configuration](skills/local-narration-studio/references/usage.md) for setup, download sources, optional Whisper, troubleshooting and retakes.

## Captions and timing · 配音时间轴

Each speed produces an SRT draft and an optional JSON handoff for editors and agents. Full-cue pickups preserve unaffected IDs and move later captions by the measured change in duration. Use local Whisper word times when available. Estimated boundaries are labelled.

单独安装即可使用。每个语速的 WAV 和 MP3 都有对应的时间轴。与 [Video Sync QA](https://github.com/lsall357357/video-sync-qa) 配合时，AI 可直接核对成片与原声、字幕和原文。录音、转写、个人读音词典留在本机。详见[时间轴与局部重配](skills/local-narration-studio/references/usage.md#timelines-and-listening)。

## Development

Run `python3 -m unittest discover -s tests -v`. The suite uses temporary files and no model downloads. Install full FFmpeg to run the audio integration tests. Optional lint and formatting checks use `ruff check .` and `ruff format --check .`. Do not commit personal presets, scripts to be narrated, recordings, checkpoints or generated output.

## License and attribution

[MIT](LICENSE) applies to the original code and documentation in this repository. External software and model weights are downloaded separately and retain their own licenses. This project uses [yovoice v0.4.1](https://github.com/leemysw/yovoice/releases/tag/v0.4.1), [audio.cpp](https://github.com/0xShug0/audio.cpp), [FFmpeg](https://ffmpeg.org/legal.html) via the system or [imageio-ffmpeg](https://pypi.org/project/imageio-ffmpeg/0.6.0/), and optionally [Whisper](https://github.com/openai/whisper). Review the model terms for [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), [Qwen3-TTS](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base) and [VoxCPM2](https://huggingface.co/openbmb/VoxCPM2). Only use recordings and voices you are authorized to use.
