# TDD lessons

## 2026-12-30

### Stop hook counted only C writes

Root cause: The stop hook counted only C and CMake writes. Blood-only sessions were blocked with "no C source ... has been written" (20 stop blocks across 12 sessions). Agents then edited C files they were told not to touch: PR 11 touched `mkclean/mkclean.c` and reverted it, PR 6 edited `libmatroska2`, PR 7 added a temporary C comment and restored it, gap PR 2 commented `mkclean.c`, gap PR 1 touched `corec` `tools.c` and reverted it, and PR 4 wrote `/tmp/phase1-remux-note.c`.

Fix applied: `AGENTS.md` tells Blood-only tasks not to edit C sources, C headers, or CMake files, not even temporarily. A `.blood` edit is the source write. The orchestrator hook outside this repo now counts `*.blood` as a source write.

How to verify: `git diff -- AGENTS.md` includes the Blood-only rule. `git status --short` on a Blood-only change lists no `.c`, `.h`, or `CMakeLists.txt` files.

### Blood tests reject a needs clause

Root cause: A Blood `test` cannot take `needs`. The compiler reports `syntax_error: a test takes no \`needs\` clause; supply layers with \`provide { ... }\``. That hit the corec port (#44), matroska2 schema (#49), tracks/compression (#53), cues layout (#55), and gap PR 1 (#71).

Fix applied: `AGENTS.md` states that a Blood `test` takes no `needs` clause and that layers are supplied with `provide { ... }`.

How to verify: `blood test` from the repo root (also `scripts/blood-test-all.sh`).

### Package-relative corpus paths failed from the repo root

Root cause: Corpus paths written relative to the package directory failed when `blood test` ran from the repo root.

Fix applied: `matroska2.repo_path` in `blood-matroska2/src/lib.blood` (PR 6, #53). `AGENTS.md` requires `matroska2.repo_path(...)`, or an equivalent that works from both directories, and requires `blood test` to pass from the repo root and from the package directory.

How to verify: `scripts/blood-test-all.sh`

### Turn cap from packing a pipeline into one session

Root cause: PR 4 (#51) session 1 hit max turns (200 loops, 27.0M tokens) and PR 10 (#57) session 1 hit max turns (200 loops, 27.6M tokens). PR 10 took 42.5M tokens over two sessions. Both packed several flag groups, or a whole pipeline, into one session. PR 10 session 1 ran 74 shell commands, 50 of them ad-hoc Python, comparing C and Blood output by hand instead of `scripts/mkclean_side_by_side.py`.

Fix applied: `AGENTS.md` keeps a session to one flag group or one module, says to stop near 120 model calls and continue in a new session, and requires `scripts/mkclean_side_by_side.py` for C-versus-Blood comparisons.

How to verify: `python3 scripts/mkclean_side_by_side.py --help`

### Re-reading large files drove compaction

Root cause: Auto-compaction at about 80% context happened in 13 of 17 build sessions (about 40 compactions). Sessions that re-read large files (`pipeline.blood` five times in #51 and #71) compacted more. Early history of those sessions was not kept.

Fix applied: `AGENTS.md` says to read a large file once, and to slice by named line range only when the task names that range.

How to verify: Session notes show a single read of each large `.blood` file. The progress file records the next slice instead of a second full read.

### Windows failures are POSIX path and symlink assumptions

Root cause: Nineteen Blood tests fail on Windows (#72) because temp and corpus paths are POSIX-only, tests assert the POSIX host delimiter `/`, and symlink creation needs an administrator. This change does not rewrite those tests.

Fix applied: `AGENTS.md` requires path helpers for temp and corpus paths, `_for_os` helpers instead of asserting the host delimiter, and skipping symlink tests when symlink creation fails.

How to verify: `scripts/blood-test-all.sh` on Linux. On Windows, `blood test` after the #72 fixes.

### TDD guard read the wrong JSON key and the wrong text

Root cause: `scripts/tdd_guard.py` read `tool_input["path"]`, but the editor sends `file_path`. The hook ran thousands of times and never blocked. Its rule (`fn ` present and `test ` absent in the snippet) would also block a later implementation edit after tests already exist in the file.

Fix applied: The guard reads `file_path`, then `path`. It exits 2 only when a watched `.blood` edit adds `fn ` and neither the edit nor the on-disk file contains `test `. A write is judged by its content. Malformed input exits 0.

How to verify: `python3 -m unittest discover -s tests/unit`

### Tests landed before implementation where history was kept

Root cause: Kept history shows the test before the implementation in #44, #71 (red: `needs` parse error, then green at 171), #57 session 1 (test added, 150 passed and 2 failed, then green at 152), and #57 session 2 (153 passed and 4 failed, then 157 and 0). Gap PR 2 (#73) shows only a test added after the stop block. Order in compacted sessions is unverified because that early history was not kept.

Fix applied: `AGENTS.md` requires adding or changing the `test` first, running `blood test` until it fails, then implementing until green. The guard allows an edit that adds a test, and allows `fn ` once that file already has a test.

How to verify: `python3 -m unittest discover -s tests/unit`

### CMake presets were a dead end on Blood-only Linux runs

Root cause: Agents configured the `windows-msvc` and `mingw` presets on Linux and reported that they cannot configure. CMake presets were also re-run on Blood-only pull requests, where CTest only covers the C parity tests.

Fix applied: `AGENTS.md` says not to configure `windows-msvc` or `mingw` on Linux, and to skip CMake presets on Blood-only pull requests unless C or CMake files changed. Finish Blood-only work with `scripts/blood-test-all.sh`.

How to verify: `scripts/blood-test-all.sh` exits 0. A Blood-only `git status --short` does not depend on `cmake --preset windows-msvc` or `cmake --preset mingw`.
