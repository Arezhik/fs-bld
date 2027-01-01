# fs-bld

Minimal build of `mkparts` (Matroska concatenated-segment splitter) and `mkclean` (Matroska remuxer and cleaner) extracted from [media-forge-fs-mkv-optimizer-tools](https://github.com/Arezhik/media-forge-fs-mkv-optimizer-tools).

Contains a **Blood** rewrite under `blood/` that is approaching full CLI parity with the original C tool.

The Blood `mkclean` rewrite lives in `blood-mkclean/`. The independent parity review (#38) is still open, and some decoders are deferred (#47).

## C build

`mkparts` and `mkclean` share one CMake build:

```sh
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
```

Binaries:

- `build/mkparts/mkparts`
- `build/mkclean/mkclean`

## Blood rewrite

Requires [Blood](https://github.com/anomalyco/blood) (pre-alpha, pinned to exactly 0.0.27).

The Blood workspace file is `workspace.blood`. Its members are `blood-corec/`, `blood-ebml2/`, `blood-matroska2/`, and `blood-mkclean/`. The `mkparts` rewrite is separate, in `blood/`.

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

## Commands from the repository root

```sh
scripts/blood-test-all.sh
scripts/verify.sh
python3 -m unittest discover -s tests/unit
python3 scripts/mkclean_side_by_side.py
python3 scripts/mkclean_side_by_side.py --check-baselines
python3 scripts/mkclean_side_by_side.py --flags '--regression'
```

`scripts/mkclean_side_by_side.py` compares C mkclean and Blood mkclean on separate temp copies of each input. It compares exit code (signed and unsigned 8-bit forms), stderr with carriage returns kept intact, output filename, file mode, size, and bytes (sha256 and the first differing offset). The default run uses `--regression` on every fixture in `blood-mkclean/test-corpus`. `--check-baselines` checks the stored baselines. `--flags` selects the flags passed to both tools.

Known differences: [docs/blood-known-differences.md](docs/blood-known-differences.md).

## Usage

```sh
mkparts recording.mkv
mkparts --quiet recording.mkv
mkparts -h
```

Outputs `recording.0.mkv`, `recording.1.mkv`, ... for concatenated segments.

## Contents

- `mkparts/` — the original C tool
- `mkclean/` — the original C mkclean tool
- `corec/`, `libebml2/`, `libmatroska2/` — required libraries for the C build
- `blood/` — Blood rewrite of mkparts (`package.blood` + `mkparts.blood`)
- `workspace.blood` — Blood workspace for the libraries and mkclean
- `blood-corec/`, `blood-ebml2/`, `blood-matroska2/`, `blood-mkclean/` — workspace members
- `scripts/blood-test-all.sh` — Blood package tests, then Python unit tests
- `scripts/verify.sh` — verification gate
- `scripts/mkclean_side_by_side.py` — C versus Blood mkclean comparison
- `.github/workflows/blood-test.yml` — CI for Blood tests and Python unit tests
- `.grok/`, `AGENTS.md`, `.github/agents/` — AI system / agent instructions
- `docs/` — fork conventions and [known Blood differences](docs/blood-known-differences.md)
