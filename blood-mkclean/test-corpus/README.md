# mkclean test corpus

Synthetic Matroska fixtures and C mkclean v0.10.0 `--regression` baselines for the Blood side-by-side harness. The harness writes each run into its own temp directory. It does not modify these fixtures.

## Fixtures

| File | What it is |
| --- | --- |
| `test-ffmpeg-default.mkv` | ffmpeg default mux |
| `test-ffmpeg-cues-front.mkv` | cues element before clusters |
| `test-mkvmerge-default.mkv` | mkvmerge default mux |
| `test-mkclean-0.9-optimize.mkv` | file already optimized by mkclean 0.9 |

`baselines.json` is the C mkclean v0.10.0 `--regression` record for each fixture: exit code, output filename, size, sha256, mode, and stderr. Stderr paths are stored with `<src>`, `<dst>`, and `<tmpdir>` in place of the temp copy. Record baselines only with v0.10.0. mkclean v0.9.0 is a different tool and must not be used as the reference.

## Running the harness

From the repo root:

```sh
python3 -m unittest discover -s tests/unit -p 'test_mkclean_harness.py' -v

python3 scripts/mkclean_side_by_side.py --self-test

python3 scripts/mkclean_side_by_side.py \
  --check-baselines \
  --c-bin /path/to/mkclean-v0.10.0

python3 scripts/mkclean_side_by_side.py \
  --c-bin /path/to/mkclean-v0.10.0 \
  --blood-bin blood-mkclean/app

python3 scripts/mkclean_side_by_side.py --cli-only \
  --c-bin /path/to/mkclean-v0.10.0 \
  --blood-bin blood-mkclean/app

python3 scripts/mkclean_side_by_side.py --validate \
  --c-bin /path/to/mkclean-v0.10.0 \
  --blood-bin blood-mkclean/app

python3 scripts/mkclean_side_by_side.py --record-baselines \
  --c-bin /path/to/mkclean-v0.10.0
```

Default file mode compares every `*.mkv` in this directory (except `clean.*`) with `--regression`. Each tool gets a separate temp copy of the input. The script compares:

- exit code, with the unsigned 8-bit status folded onto the signed C value (`255` and `-1` match)
- stderr, exact bytes including `\r` progress, after temp-path normalization
- output filename, file size, and file mode (for example `0644`)
- output bytes, as sha256 plus the first differing offset

`blood build` in `blood-mkclean` writes the Blood binary to `blood-mkclean/app`.

`--flags '--optimize'` replaces the default `--regression` flags for both tools. `--validate` runs `mkvalidator` and `ffprobe` when they are on `PATH`. `--self-test` checks the comparison helpers and checks that `scripts/tdd_guard.py` watches `blood-matroska2/`.

The side-by-side remux comparison is expected to fail while Blood still pass-through copies the input. CI runs the unit tests only. It does not fail on that parity gap.

## Same path for source and destination

Blood refuses a destination that is the same file as the source. That includes a destination path that is a hard link to the source inode. Blood leaves the source in place and returns an error. C mkclean deletes the source in that situation. The harness always stages a separate copy per tool, so this refusal is not scored as a side-by-side mismatch.

## Deferred decoders (#47)

bzip2, LZO1X, and Vorbis decoding are deferred (#47). These fixtures do not require those decoders.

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

## Phase 2 baselines (optimize / cues / flags)
- --optimize / --optimize_nv / --no-optimize: transform behavior (full match deferred)
- --keep-cues: cues preserved and moved forward
- --quiet: suppress non-error output
- --compalgo, --unsafe, --regression, --live, --alt-3d, --doctype, --timecodescale: accepted and applied
- Side-by-side with C on real MKVs required before close

## Phase 2 remaining transforms (cite C)
- OptimizeCues ~534
- GenerateCueEntries ~754
- LinkClusters / SettleClustersWithCues
- CleanTracks ~977
- ShrinkCommonHeader / BlockIsCompressed
- Exact warning texts, Void/CRC32 reporting, progress dots
- Side-by-side real MKV content match vs C
