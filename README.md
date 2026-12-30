# fs-bld

Minimal build of `mkparts` (Matroska concatenated-segment splitter) extracted from [media-forge-fs-mkv-optimizer-tools](https://github.com/Arezhik/media-forge-fs-mkv-optimizer-tools).

Contains a **Blood** rewrite under `blood/` that is approaching full CLI parity with the original C tool.

## C build

```sh
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
```

Binary: `build/mkparts/mkparts`

## Blood rewrite

Requires [Blood](https://github.com/anomalyco/blood) (pre-alpha, pinned to ~v0.0.27).

```sh
cd blood
blood test          # pure tests under VM; full suite needs Clang (see CI)
blood run -- --help
blood run -- recording.mkv
```

Entry point: `blood/mkparts.blood` (equivalent of `mkparts/mkparts.c`).

### Status (Phase 4)

- CLI flags (`--quiet`, `--version`, `-h`, positional input) match original
- EBML vint decode, top-level scan, Head+Segment pairing with warnings
- File splitting with original naming (`stem.N.ext`)
- Quiet mode suppresses progress
- Single-segment inputs warn and do not split (matching original)
- CI workflow runs native `blood test` with Clang

Intentional differences and remaining work are tracked in the epic (#1) and phase issues.

## Usage

```sh
mkparts recording.mkv
mkparts --quiet recording.mkv
mkparts -h
```

Outputs `recording.0.mkv`, `recording.1.mkv`, ... for concatenated segments.

## Contents

- `mkparts/` — the original C tool
- `corec/`, `libebml2/`, `libmatroska2/` — required libraries for the C build
- `blood/` — Blood rewrite (`package.blood` + `mkparts.blood`)
- `.github/workflows/blood-test.yml` — CI for Blood tests
- `.grok/`, `AGENTS.md`, `.github/agents/` — AI system / agent instructions
- `docs/` — fork conventions
