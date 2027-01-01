---
name: blood
description: Write, test and port Blood code in fs-bld with the pinned Blood 0.0.27 toolchain. Use when working on .blood files, package.blood or workspace.blood.
---

# Blood

fs-bld is pinned to Blood 0.0.27. Check with `blood --version` (local path `~/.blood/bin/blood`). Blood is pre-alpha and changes between versions; recheck this skill when the pin changes.

`namespace` is dotted; there are no imports. Use qualified names for public definitions. Prelude items include `Vec`, `Box`, `Option`, `Map`, `Ordering`, `NotFound`.

Before writing a reusable helper, look at the existing packages (`blood-corec`, `blood-ebml2`, `blood-matroska2`) and run `blood map --sig 'std.*<kw>*'` (offline). `blood show --docs <sym>` shows one definition. `scripts/sym.py api <keyword>` prints the same stdlib and workspace signatures through `blood map` and `blood show`. Navigate a large `.blood` or `.c` file with `scripts/sym.py` (`list`, `show`, `at`, `callers`, `slice`) instead of reading it whole. See `.grok/skills/blood-locate/SKILL.md`.

## Write this

All rows were checked with Blood 0.0.27.

| Write | Not |
| --- | --- |
| `pub` exported items/fields; `priv` hidden | bare new items (still accepted on 0.0.27; existing fs-bld code has bare helpers, but mark new items explicitly) |
| `@derive(Copy)` / linear struct | `copy struct` (rejected) |
| `let i: u64 = 0; i += 1` | `let mut` (rejected) |
| `loop (i: u64 = 0) { ... continue(i + 1) }` | `recur(..)` (rejected) |
| `provide { std.mem.Arena } { .. }` | `region { .. }` (rejected) |
| `s.len()`, `v.len()`, `m.len()` | `s.len` (rejected) |
| `get_view` / `get_cloned` when absence is normal; `v.get(i)?` when a missing item is an error (`get` fails with `NotFound`; `[i]` traps) | using `v.get(i)?` when absence is normal |
| `dbg(expr)` writes to stderr; remove debug output before finishing | ad-hoc prints |
| `std.sys.Stdio.write_out(s)?` (in `std.sys.Host`) | `std.os.print` (FFI, needs `std.os.Libc`) |
| `pub fn main() -> u8` (returned `u8` is the exit code) | `std.os.exit(1)` (FFI) |
| `std.os.args()[0]` (first user argument; program name is not included) | `std.os.args()[1]` as the first argument |
| `.Some(x)`, `.None`, `.Ok(x)`, `.Err(e)` | `Option.Some { value: x }` (accepted on 0.0.27, but not preferred) |
| `f()?`, `f() catch { E { .. } => v }`, `f() ?? v` | `catch { _ => () }` (swallows failures; lint warns); prefer these over matching on `try f()` |
| `f(mut x)`, `f(move x)` (dot-call `mut` is automatic) | `f(x)` for a `mut` parameter (rejected); always write `move` for a moved argument |
| `fn f(x: T) -> U needs { S } fails { E }` | `needs`/`fails` before `-> U` (rejected) |
| `if x is .Some(v)`, `let .Some(v) = x else { return }` | verbose 2-arm `match` |
| `std.u64.MAX`, `fail .BadInput`, `Malformed { at: 0 }` | `u64::MAX` (rejected); qualified `fail MyError.BadInput` also works |
| `'\n'`, `x + 1`, `[]`, `Vec.filled(n, 0)`, `Map.new()` | `[0; n]` with a variable `n` for `Vec` (rejected) |
| `x.to_u64()`, `"hi $name ${u.age + 1}"`, `s.push(t)` | `as` (rejected), `"$u.age"` (use `${u.age}`), `+` on `str` (rejected on 0.0.27: "str has no +") |
| `for i in 0..n`, `1..=n`; guard `x if ...` | range patterns such as `0..3` in `match` (rejected) |
| `xs.filter { x => x.ok }`, `A -> B`, `ensures { r => r > 0 }` | legacy pipe syntax `\|x\|`, `\|A\| -> B` |

## First-try rules

Verified on 0.0.27:

- `let` (no `let mut`); bare params borrow (`.clone()` / `move` to own; no `@derive(Clone)`).
- `str`: `s.push(t)` (`.push_str` is for `std.bytes.Bytes`). To join strings use interpolation, for example `"${a}${b}"`. `+` and `+=` on `str` are errors on 0.0.27. `s[a..b]` has type `str` and borrows `s`; `.clone()` to own or store, `: view str` for a view; `.to_owned()` is for `view str` / `view T`.
- Failing calls need `?`, `??`, `catch`, or `try f()`. No `.unwrap()`. Inside `try { f()? } catch { .. }`, keep the `?`.
- Struct error: `fail E {}` (`fail NotFound {}`); enum error: `fail .V`.
- `catch` arms: qualify enum variants (unit `E.V`; record `E.V { .. }`); no trailing `_ =>` when exhaustive (rejected as unreachable). On 0.0.27 the unit form `E.V {}` is also accepted; prefer `E.V`.
- `test "..."` shares the `fn` namespace; keep test and fn names distinct.

## Idioms and pitfalls

- Zero-arg closure: `retry() { ... }`. Parenthesize closures in `if` / `while` / `match` / `for` headers. `match` works on `str` with `|`.
- Comments are `//` and `///` only; `/* */` is rejected. Prefer no trailing semicolons (0.0.27 still accepts them). One statement per line.
- `defer` runs on structured exits, not traps.
- Bytes: `std.bytes.Bytes.new()`, `.push_byte(u8)`, `.push_bytes([u8])`, `.push_u16_be` and the same for `u24` / `u32` / `u64`, little-endian and big-endian, `.clear()`, `.to_str()?`. `std.bytes.of_str(str) -> Vec<u8>`. `std.bytes.validate_utf8(bytes)?` raises `Malformed`. Look up exact signatures with `scripts/sym.py api <keyword>` or `blood show --sig`.
- `@overflow(wrap)` is verified for wrapping arithmetic. Integer conversions with `to_*()` are unchecked; check ranges when a format requires it.
- Views do not keep buffers alive. Bare borrows; `mut` exclusive; `move` takes ownership.
- `std.mem.replace(mut place, value)` and `std.mem.take` exist.
- `blood test -k <text>` exits 2 when nothing matches.
- `Vec.filled` needs a typed fill value or an annotation, `Vec.new<T>()` works when nothing else fixes the type, and suffixes such as `10u8` are still accepted on 0.0.27 but should be omitted when the type is known.
- Optional lookups: [language.md](https://github.com/anomalyco/blood/blob/635fdfc3b31d20361847ba01d5da6d3fd8193937/skills/blood/references/language.md), [traps.md](https://github.com/anomalyco/blood/blob/635fdfc3b31d20361847ba01d5da6d3fd8193937/skills/blood/references/traps.md), and offline `blood guide` for `bytes`, `testing`, `ownership`, and `effects`.

## fs-bld

### Workspace

- `workspace.blood` lists `blood-corec`, `blood-ebml2`, `blood-matroska2`, and `blood-mkclean`.
- `blood-corec/` (package `corec`): shared runtime helpers.
- `blood-ebml2/` (package `ebml2`): EBML; depends on `corec`.
- `blood-matroska2/` (package `matroska2`): Matroska subset; depends on `corec` and `ebml2`.
- `blood-mkclean/` (package `mkclean`, entry `app.main`): mkclean; test corpus in `blood-mkclean/test-corpus/`.
- `blood/` (package `mkparts`): mkparts; a separate package outside `workspace.blood`.

### TDD

- Add or change the test first, run `blood test`, see it fail for the expected reason, then implement until green.
- The hook `.grok/hooks/tdd-guard` (configured in `.grok/hooks/tdd.json`) runs `scripts/tdd_guard.py`. Keep the hook executable; never disable or bypass it.
- A Blood test takes no `needs` clause; supply layers with `provide { ... }`.
- Typecheck a snippet with `scripts/blood_snippet.py`. Scaffold C-oracle tests with `scripts/blood_tdd.py` and `.grok/skills/blood-tdd/SKILL.md`.

### Windows-portable tests

- Use `std.test.TempDir`, never `/tmp`. Verified form:

```blood
provide { std.sys.SystemFs, std.sys.SystemEnv, std.sys.Stdio.Capture } {
    let tmp = std.test.TempDir.new()?
    defer std.test.TempDir.close_quiet(move tmp)
    let p = std.test.TempDir.join(tmp, "a.mkv")?
    assert p.len() > 0
}
```

- No POSIX shell commands (use `std.sys.Fs` APIs, for example `std.sys.Fs.link_os` instead of `ln`).
- Build expected paths with the host separator: `\` on Windows, `/` elsewhere (see `expect_host_dst` in [blood-mkclean/mkclean.blood](../../../blood-mkclean/mkclean.blood)), and use `_for_os` helpers such as `corec.path.add_path_delimiter_for_os`.
- Skip symlink tests at runtime only when creation fails with a permission or unsupported error; any other error fails the test (see `symlink_or_skip` in [blood-mkclean/pipeline.blood](../../../blood-mkclean/pipeline.blood)).
- Corpus paths: `matroska2.repo_path(...)` or equivalent, so tests pass from the repo root and the package directory.

### Inner loop and finish

Inner loop: from the repo root, `scripts/verify.sh --focus <pkg> -k <filter>`. That runs `blood test -k` in the package and does not write a full-gate receipt.

Finish, from the repo root:

1. `scripts/verify.sh` runs the full gate: Blood 0.0.27, `blood check`, `scripts/blood-test-all.sh`, the corec and ebml2 parity ctests, mkclean side-by-side for the six regression modes, and `scripts/portability_check.py`.
2. `scripts/verify.sh --check-receipt` exits 0 only when that full gate passed for the current worktree fingerprint.

`blood check` on 0.0.27 passes at the repo root, the four workspace packages, and `blood/`. The gate builds Blood mkclean under `build/blood-mkclean` unless `--blood-bin` is set.

Future step: `blood lint` exists on 0.0.27 but currently exits 1 on the workspace because of existing lint findings. Make it a finish step only after the tree is clean. Do not run `blood lint --fix` across unrelated files.

### C parity

- Match the C reference at `f56a687` (mkclean v0.10.0). Cite the C file and line, for example `mkclean/mkclean.c:123`.
- Do not copy bugs from the original C. Leave original C bugs for later work.
- Record intentional differences in `docs/blood-known-differences.md` and `docs/blood-known-differences.json`. Pin each intentional difference with a test. The JSON is keyed by fixture sha256, mode, and the expected C and Blood results.
- Compare one input with `scripts/parity_probe.py` (`--file`, `--hex`, or `--stdin`; `--all-modes` for the six regression modes). Build deterministic EBML fixtures with `scripts/ebml_fixture.py` (`build`, `preset`, `walk`). Shared VINT and element parsing lives in `scripts/ebml_util.py`.

Remaining rules are in [AGENTS.md](../../../AGENTS.md) and [docs/tdd-lessons.md](../../../docs/tdd-lessons.md).

## Attribution

Adapted from [skills/blood/SKILL.md](https://github.com/anomalyco/blood/blob/635fdfc3b31d20361847ba01d5da6d3fd8193937/skills/blood/SKILL.md) (tag v0.0.27, commit `635fdfc3b31d20361847ba01d5da6d3fd8193937`), with first-try rules from dev commit `fa79d83c95e2277689dca683be31bb74a1e2a89c` verified on 0.0.27.

MIT License

Copyright (c) 2026 Anomaly

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
