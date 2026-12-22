# local-narration-studio · 本地配音助手

Offline voiceover, voice cloning, pronunciation review and retakes with timed captions.

## Install and verify

- Read [skills/local-narration-studio/SKILL.md](skills/local-narration-studio/SKILL.md) for activation and scope. Install only this skill directory.
- Use `npx skills add lsall357357/local-narration-studio --skill local-narration-studio` from the target project or the [skill ZIP](https://github.com/lsall357357/local-narration-studio/releases/latest/download/local-narration-studio.zip). For manual installation, extract into a new `local-narration-studio` folder under the host's skills directory.
- From the installed skill folder run `python3 scripts/studio.py doctor` to check prerequisites. Report missing components separately from installation status.
- Follow [runtime instructions](skills/local-narration-studio/references/usage.md) for setup. Use only authorized voice samples. Keep voice presets and generated recordings outside this repository. Install models only when synthesis or setup is requested.

## Development

Run `python3 -m unittest discover -s tests` from the repository root with the dependencies in [README.md](README.md). Keep personal data, media and local configuration out of commits and release archives.
