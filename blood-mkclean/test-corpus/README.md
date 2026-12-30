# Phase 1 Test Corpus

## CLI baselines (Phase 0, preserved)
- no-args / --help / -h / --version
  - stderr: version line + full help
  - exit: -1

## Remux baselines (Phase 1)
- Valid MKV input: exit 0, output file exists and is valid/playable (pass-through contents match input for minimal remux)
- Missing file: exit -2, stderr "Could not open file \"...\" for reading\r\n"
- No EBML head: exit -4, stderr "EBML head not found! Are you sure it's a matroska/webm file?\r\n"
- Output name: clean.<src> or explicit dst; mode 0644
- Run C and Blood on separate copies of inputs

Real MKV fixtures to be recorded once C binary is built from import PR #41.
