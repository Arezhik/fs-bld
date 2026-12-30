# fs-bld

Minimal build of `mkparts` (Matroska concatenated-segment splitter) extracted from [media-forge-fs-mkv-optimizer-tools](https://github.com/Arezhik/media-forge-fs-mkv-optimizer-tools).

## Build

```sh
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
```

Binary: `build/mkparts/mkparts`

## Usage

```sh
mkparts recording.mkv
mkparts --quiet recording.mkv
mkparts -h
```

Outputs `recording.0.mkv`, `recording.1.mkv`, ... for concatenated segments.

## Contents

- `mkparts/` — the tool
- `corec/`, `libebml2/`, `libmatroska2/` — required libraries
- `.grok/`, `AGENTS.md`, `.github/agents/` — AI system / agent instructions
- `docs/` — fork conventions
