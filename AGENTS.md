# Agent Instructions

## Repository goal

This repository contains C17 tools and libraries for EBML and Matroska:

- `corec/`: shared runtime helpers
- `libebml2/`: EBML reading, writing, elements, and memory primitives
- `libmatroska2/`: Matroska elements and the parser
- `mkclean/`: remuxes and cleans Matroska files
- `mkvalidator/`: validates EBML and Matroska structure
- `mkparts/`: splits Matroska files
- `spectool/`: schema and code-generation tools
- `tests/`: CMake/CTest integration tests

Read `CMakeLists.txt`, `CMakePresets.json`, `docs/fork-conventions.md`, and the nearest `CMakeLists.txt` before changing code. This fork is separate from the upstream layout. Read the fork convention and upstream sync notes before touching an upstream directory.

## Work as a feature engineer

1. Restate the exact behavior or bug, including the expected exit code, output, and file behavior.
2. Map, then slice. Before reading a large C, H, or Blood file, run `python3 scripts/sym.py list <file>` and `python3 scripts/sym.py slice <file> START END`. Read only the needed slice, at most 400 lines at a time. Read each named slice once, then edit.
3. Write a short plan for a concrete change and test. For ambiguous or high-risk work, wait for approval before editing.
4. Use existing patterns and make a small, focused change. Do not add dependencies or refactor unrelated code.
5. Add or update the smallest test that proves the changed behavior.
6. Build and test with the CTest commands below, or `blood test` for Blood. Use a focused CTest name during a red-green loop, then the dev and sanitizer commands below before a pull request.
7. Summarize the changed files, commands run, and pass/fail results.

Do not change CI or release configuration unless the task explicitly asks for it. Do not add debug prints as a test-discovery technique.

## Fork and C rules

- Substantial new fork behavior belongs in an `mf_<feature>.c` / `mf_<feature>.h` pair beside the tool that uses it (`mkclean/`, `mkvalidator/`, or `mkparts/`) and must be registered in that tool's existing CMake target. Include guards stay `FORK_<MODULE>_H`. Existing unprefixed or already-prefixed fork modules do not need renaming.
- Do not split or reformat existing upstream files. Keep changes inside an upstream file limited to the lines that must change.
- Wrap each new inline modification in an upstream file with:

```c
// --- MEDIA-FORGE FORK START: <brief reason> ---
// ... modified code ...
// --- MEDIA-FORGE FORK END ---
```

Do not retroactively mark existing fork changes.

- Do not modify vendored `libmatroska2/tremor/` or `libmatroska2/lzokay/`.
- Do not edit generated `libmatroska2/` sources by hand. Change the corresponding generator in `spectool/` and regenerate. Do not edit generated `*_project.h` files; edit the `.h.in` templates.
- Use C17. Keep GCC, Clang, MinGW, and MSVC behavior compatible.
- Use platform guards for platform-specific code. Preserve macOS deployment and Windows path/UTF-8 behavior.
- Never mix standard `malloc` / `free` with corec-managed objects. Create and destroy corec nodes with `NodeCreate` / `NodeDelete` (`corec/corec/node/nodebase.h`). Init and release corec arrays with `ArrayInit` / `ArrayClear` (`corec/corec/array/array.h`). Free each allocation with the API that owns it.
- Check every allocation result. State which function owns and frees an allocating result.
- On `realloc` failure, preserve the original pointer. Clean up partial allocations on later failure.
- Use `tchar_t` and `T("...")` for cross-platform strings. Keep UTF-8 as the encoding for paths and CLI text, and keep Windows wide-character APIs inside guarded helpers.
- Keep exit codes and existing CLI wording unchanged unless the task explicitly requests a change.
- CLI output should be clear and deterministic. Errors should identify the relevant file, element, or position without exposing internal debug traces.

## Unit tests

Phase 2 vendors ThrowTheSwitch/Unity v2.7.0 in `tests/third_party/unity/` and builds it as the `unity` static library. `tests/CMakeLists.txt` registers `test_mkclean_unit`, `test_mkvalidator_unit`, and `test_mkparts_unit` through `mf_add_unity_test`. Each test defines `UNIT_TESTING` and includes one tool `.c` file. That tool's entry point stays in the upstream file, wrapped in `#ifndef UNIT_TESTING`. Do not define `UNIT_TESTING` on the CLI targets.

Focused run:

```sh
ctest --test-dir build/dev -R '^test_mk(clean|validator|parts)_unit$' --output-on-failure
```

## Local TDD verification

Locate a symbol with `scripts/sym.py` before opening a large file. Focused C tests use CTest. Blood tests use `blood test` from the package directory, or `scripts/blood-test-all.sh` from the repo root.

During a red-green loop, build the dev preset and run one CTest name or regex:

```sh
cmake --preset dev
cmake --build --preset dev --parallel
ctest --test-dir build/dev -R '^test_mkclean_unit$' --output-on-failure
```

Before opening a pull request, run the dev suite, the AddressSanitizer and UndefinedBehaviorSanitizer suite, and the Blood and Python tests:

```sh
cmake --preset dev
cmake --build --preset dev --parallel
ctest --test-dir build/dev --output-on-failure
cmake --preset asan-ubsan
cmake --build --preset asan-ubsan --parallel
ctest --test-dir build/asan-ubsan --output-on-failure
scripts/blood-test-all.sh
python3 -m unittest discover -s tests/unit
```

The default preset is `dev`. The sanitizer preset is `asan-ubsan`. A test filter that matches nothing is a failure. On Windows, pass `--config Release` to `cmake --build` and `-C Release` to `ctest` for a multi-config generator. Format and static analysis for changed C and H files follow `docs/fork-conventions.md`. `mf_apply_strict_warnings` and `mf_add_sidecar_library` attach the `mf_strict_warnings` interface to those fork targets only.

## Build and test

Map a file before editing it:

```sh
python3 scripts/sym.py list path/to/file.c
python3 scripts/sym.py slice path/to/file.c START END
```

Configure, build, and run one test:

```sh
cmake --preset dev
cmake --build --preset dev --parallel
ctest --test-dir build/dev -R <test_name> --output-on-failure
```

The full `dev` suite is the same `ctest` command without `-R`.

AddressSanitizer and UndefinedBehaviorSanitizer:

```sh
cmake --preset asan-ubsan
cmake --build --preset asan-ubsan --parallel
ctest --test-dir build/asan-ubsan --output-on-failure
```

The same configure, build, and `ctest --test-dir` pattern applies to `macos-arm64`, `macos-x86_64`, `windows-msvc`, and `mingw`. For a multi-config generator, pass `--config Release` to `cmake --build` and `-C Release` to `ctest`.

Keep LeakSanitizer enabled where supported. The sanitizer job is blocking. Its test step sets `ASAN_OPTIONS=detect_leaks=1:strict_string_checks=1:halt_on_error=1` and `UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1`, and the job fails when the built binary has no AddressSanitizer symbols. A task change must not add a leak or sanitizer failure.

On Windows, use the `windows-msvc` or `mingw` preset that matches the task. Do not assume a Windows toolchain is available locally.

The hidden `base` preset sets `CMAKE_EXPORT_COMPILE_COMMANDS` to `ON`, and every other preset inherits it. `cmake --preset dev` writes `build/dev/compile_commands.json` for Makefile and Ninja generators. Visual Studio generators do not write that file.

## Validation

- Run the smallest relevant CTest test for focused work, then the relevant preset suite.
- When changing corec helpers, also consider direct corec test binaries.
- Run `clang-format` and `clang-tidy` only on changed C/H files, never across the whole tree. On a modified upstream file, check or format only the changed lines. Do not reformat the rest of an upstream file.
- Run `clang-tidy` on changed `.c` files with `build/dev/compile_commands.json` available.
- Follow `docs/fork-conventions.md` for exact formatting and tidy commands.

## Blood ports (blood-corec, blood-ebml2, blood-matroska2, blood-mkclean)

- Blood work follows `.grok/skills/blood/SKILL.md`.
- Navigate large `.blood` and `.c` files with `scripts/sym.py` (`list`, `show`, `at`, `callers`, `slice`, `api`). See `.grok/skills/blood-locate/SKILL.md`.
- TDD: add or change the `test` first, run `blood test`, see it fail (red), then implement until green.
- A Blood `test` takes no `needs` clause; supply layers with `provide { ... }`.
- Build corpus and fixture paths with `matroska2.repo_path(...)` (or an equivalent that works from both directories). `blood test` must pass from the repo root and from the package directory.
- Before finishing, run `scripts/blood-test-all.sh`.
- Portable tests: build temp and corpus paths with the path helpers, do not assert the host delimiter (use the `_for_os` helpers), and skip symlink tests when symlink creation fails (#72).
- Blood-only tasks: do not edit C sources, C headers, or CMake files, not even temporarily, to satisfy a stop check. A `.blood` edit is the source write.
- Use `scripts/mkclean_side_by_side.py` for C-versus-Blood comparisons.
- Do not configure the `windows-msvc` or `mingw` presets on Linux. On Blood-only pull requests, skip CMake presets unless C or CMake files changed.
- Keep a session to one flag group or one module. If a session passes about 120 model calls, stop, update the progress file, and continue in a new session.
- Read a large file once. Slice by named line range only when the task names that range.
