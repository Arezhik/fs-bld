# fs-bld

Minimal build of `mkparts` (Matroska concatenated-segment splitter) extracted from [media-forge-fs-mkv-optimizer-tools](https://github.com/Arezhik/media-forge-fs-mkv-optimizer-tools).

Also contains a **Blood** rewrite scaffold (Phase 0) under `blood/`.

## C build

```sh
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
```

Binary: `build/mkparts/mkparts`

## Blood scaffold

Requires [Blood](https://github.com/anomalyco/blood) (pre-alpha, ~v0.0.27).

```sh
cd blood
blood test
blood run -- --help
blood run -- recording.mkv
```

Current CLI skeleton matches original flags (`--split`, `--quiet`, `--version`, `-h/--help`) and positional source file. Real EBML scanning and splitting come in later phases.

## Usage (original C tool)

```sh
mkparts recording.mkv
mkparts --quiet recording.mkv
mkparts -h
```

Outputs `recording.0.mkv`, `recording.1.mkv`, ... for concatenated segments.

## Contents

- `mkparts/` — the C tool
- `corec/`, `libebml2/`, `libmatroska2/` — required libraries
- `blood/` — Blood rewrite scaffold (package.blood + main.blood)
- `.grok/`, `AGENTS.md`, `.github/agents/` — AI system / agent instructions
- `docs/` — fork conventions
