# fs-bld

Minimal build of `mkparts` (Matroska concatenated-segment splitter) extracted from [media-forge-fs-mkv-optimizer-tools](https://github.com/Arezhik/media-forge-fs-mkv-optimizer-tools).

Also contains a **Blood** rewrite under `blood/`.

## C build

```sh
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
```

Binary: `build/mkparts/mkparts`

## Blood rewrite

Requires [Blood](https://github.com/anomalyco/blood) (pre-alpha, ~v0.0.27).

```sh
cd blood
blood test
blood run -- --help
blood run -- recording.mkv
```

Entry point: `blood/mkparts.blood` (equivalent of `mkparts/mkparts.c`).

Current implementation has CLI skeleton + Phase 1 EBML scanner. Real pairing and splitting come in later phases.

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
- `blood/` — Blood rewrite (`package.blood` + `mkparts.blood`)
- `.grok/`, `AGENTS.md`, `.github/agents/` — AI system / agent instructions
- `docs/` — fork conventions
