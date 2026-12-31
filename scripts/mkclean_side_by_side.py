#!/usr/bin/env python3
"""Compare C mkclean and Blood mkclean on separate temp copies of each input.

Compares exit code (signed and unsigned 8-bit forms), stderr with carriage
returns kept intact, output filename, file mode, size, and bytes (sha256 and
the first differing offset). Temp paths in stderr are rewritten to <src>,
<dst>, and <tmpdir> before the text is compared or stored.

The default run uses --regression on every fixture in blood-mkclean/test-corpus.
--check-baselines and the unit tests stay green while Blood remux is still a
pass-through copy. The full side-by-side run is the red check for that gap.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import importlib.util
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = REPO_ROOT / "blood-mkclean" / "test-corpus"
DEFAULT_BASELINES = DEFAULT_CORPUS / "baselines.json"
TDD_GUARD = REPO_ROOT / "scripts" / "tdd_guard.py"
HARNESS_TESTS = REPO_ROOT / "tests" / "unit" / "test_mkclean_harness.py"
KNOWN_C_BIN = Path("/workspace/macos-dev-test/work/fs-bld-phase2/cbuild/mkclean/mkclean")
DEFAULT_FLAGS = "--regression"
SCHEMA = 1


@dataclass
class ToolRun:
    exit_code: int
    raw_exit: int
    stdout: str
    stderr: str
    output_path: Path | None
    output_filename: str | None
    size: int | None
    mode: int | None
    sha256: str | None


@dataclass
class CompareResult:
    name: str
    ok: bool
    lines: list[str]


def normalize_exit(code: int) -> int:
    """Fold an 8-bit wait status onto the signed value C returns.

    `return -1` is 255 from subprocess. A caller that already has -1 passes
    -1. Both results compare equal. Status values 128..255 map to -128..-1.
    """
    code = int(code)
    if -128 <= code < 0:
        return code
    if code < 0:
        return code
    if code > 255:
        code &= 0xFF
    if code > 127:
        return code - 256
    return code


def format_mode(mode: int | None) -> str:
    if mode is None:
        return "missing"
    return f"{mode & 0o777:04o}"


def parse_mode(text: str | None) -> int | None:
    if text is None or text == "missing":
        return None
    return int(str(text), 8)


def parse_flags(text: str) -> list[str]:
    if not text or not text.strip():
        return []
    return shlex.split(text)


def decode_output(data: bytes | None) -> str:
    if not data:
        return ""
    # Keep \r. text=True would translate carriage returns away.
    return data.decode("utf-8", "replace")


def normalize_stderr(stderr: str, src: Path | None, dst: Path | None) -> str:
    """Replace temp paths. Longer paths are replaced first."""
    pairs: list[tuple[str, str]] = []

    def add(path: Path | None, token: str) -> None:
        if path is None:
            return
        texts = [str(path)]
        try:
            resolved = str(path.resolve())
        except OSError:
            resolved = ""
        if resolved and resolved not in texts:
            texts.append(resolved)
        for text in texts:
            if text:
                pairs.append((text, token))

    add(dst, "<dst>")
    add(src, "<src>")
    if src is not None:
        add(src.parent, "<tmpdir>")
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    for old, new in pairs:
        stderr = stderr.replace(old, new)
    return stderr


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def first_diff_offset_files(left: Path, right: Path) -> int | None:
    with left.open("rb") as left_handle, right.open("rb") as right_handle:
        offset = 0
        while True:
            left_chunk = left_handle.read(65536)
            right_chunk = right_handle.read(65536)
            if not left_chunk and not right_chunk:
                return None
            limit = min(len(left_chunk), len(right_chunk))
            for index in range(limit):
                if left_chunk[index] != right_chunk[index]:
                    return offset + index
            if len(left_chunk) != len(right_chunk):
                return offset + limit
            offset += limit


def visible_whitespace(text: str) -> str:
    return text.replace("\r", "\\r").replace("\n", "\\n\n")


def stderr_diff(left: str, right: str) -> str:
    lines = list(
        difflib.unified_diff(
            left.splitlines(keepends=True),
            right.splitlines(keepends=True),
            fromfile="c",
            tofile="blood",
            n=1,
        )
    )
    text = "".join(lines)
    if not text:
        text = f"{left!r} != {right!r}"
    shown = visible_whitespace(text)
    if len(shown) > 4000:
        return shown[:4000] + "\n... stderr diff truncated"
    return shown


def iter_fixtures(corpus: Path) -> list[Path]:
    files: list[Path] = []
    if not corpus.is_dir():
        return files
    for path in corpus.iterdir():
        if not path.is_file():
            continue
        if path.suffix.lower() != ".mkv":
            continue
        if path.name.startswith("clean."):
            continue
        files.append(path)
    files.sort(key=lambda item: item.name)
    return files


def locate_output(workdir: Path, src_name: str, before: set[str]) -> Path | None:
    expected = workdir / f"clean.{src_name}"
    if expected.is_file():
        return expected
    created = [
        entry
        for entry in workdir.iterdir()
        if entry.is_file() and entry.name not in before
    ]
    if len(created) == 1:
        return created[0]
    return None


def run_process(bin_path: Path, args: list[str], cwd: Path) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [str(bin_path), *args],
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=180,
        check=False,
    )


def execute(bin_path: Path, flags: list[str], src: Path) -> ToolRun:
    before = {entry.name for entry in src.parent.iterdir()}
    proc = run_process(bin_path, [*flags, src.name], src.parent)
    output = locate_output(src.parent, src.name, before)
    size = None
    mode = None
    digest = None
    filename = None
    if output is not None and output.is_file():
        info = output.stat()
        size = info.st_size
        mode = stat.S_IMODE(info.st_mode)
        digest = sha256_file(output)
        filename = output.name
    stderr = normalize_stderr(decode_output(proc.stderr), src, output)
    return ToolRun(
        exit_code=normalize_exit(proc.returncode),
        raw_exit=proc.returncode,
        stdout=decode_output(proc.stdout),
        stderr=stderr,
        output_path=output,
        output_filename=filename,
        size=size,
        mode=mode,
        sha256=digest,
    )


def stage_copy(src: Path) -> tempfile.TemporaryDirectory[str]:
    directory = tempfile.TemporaryDirectory(prefix="mkclean-sbs-")
    dest = Path(directory.name) / src.name
    shutil.copyfile(src, dest)
    os.chmod(dest, 0o644)
    return directory


def validation_notes(path: Path | None) -> list[str]:
    if path is None:
        return ["output: missing"]
    notes = []
    checks = (
        ("mkvalidator", []),
        ("ffprobe", ["-v", "error", "-show_format", "-show_streams"]),
    )
    for tool, extra in checks:
        exe = shutil.which(tool)
        if exe is None:
            notes.append(f"{tool}: not on PATH")
            continue
        proc = subprocess.run(
            [exe, *extra, str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=120,
            check=False,
        )
        notes.append(f"{tool}: exit {normalize_exit(proc.returncode)}")
    return notes


def compare_runs(
    left: ToolRun,
    right: ToolRun,
    *,
    left_name: str = "c",
    right_name: str = "blood",
    validate: bool = False,
) -> list[str]:
    diffs: list[str] = []
    if left.exit_code != right.exit_code:
        diffs.append(
            f"exit code: {left_name}={left.exit_code} {right_name}={right.exit_code}"
        )
    if left.stderr != right.stderr:
        diffs.append(
            f"stderr differs:\n{stderr_diff(left.stderr, right.stderr)}"
        )
    if left.output_filename != right.output_filename:
        diffs.append(
            "output filename: "
            f"{left_name}={left.output_filename} {right_name}={right.output_filename}"
        )
    if left.size != right.size:
        diffs.append(f"size: {left_name}={left.size} {right_name}={right.size}")
    if left.mode != right.mode:
        diffs.append(
            f"mode: {left_name}={format_mode(left.mode)} {right_name}={format_mode(right.mode)}"
        )
    if left.sha256 != right.sha256:
        diffs.append(f"sha256: {left_name}={left.sha256} {right_name}={right.sha256}")
        if left.output_path is not None and right.output_path is not None:
            offset = first_diff_offset_files(left.output_path, right.output_path)
            diffs.append(f"first diff offset: {offset}")
    if validate:
        left_notes = validation_notes(left.output_path)
        right_notes = validation_notes(right.output_path)
        note_pair = [
            f"validate {left_name}: " + "; ".join(left_notes),
            f"validate {right_name}: " + "; ".join(right_notes),
        ]
        if left_notes != right_notes or diffs:
            diffs.extend(note_pair)
    return diffs


def compare_fixture(
    c_bin: Path,
    blood_bin: Path,
    src: Path,
    flags: list[str],
    *,
    validate: bool = False,
) -> CompareResult:
    left_dir = stage_copy(src)
    right_dir = stage_copy(src)
    try:
        left = execute(c_bin, flags, Path(left_dir.name) / src.name)
        right = execute(blood_bin, flags, Path(right_dir.name) / src.name)
        diffs = compare_runs(left, right, validate=validate)
    finally:
        left_dir.cleanup()
        right_dir.cleanup()
    if diffs:
        lines = [f"FAIL {src.name}"] + [f"  {line}" for line in diffs]
        return CompareResult(src.name, False, lines)
    return CompareResult(src.name, True, [f"OK {src.name}"])


def compare_corpus(
    c_bin: Path,
    blood_bin: Path,
    corpus: Path,
    flags: list[str],
    *,
    validate: bool = False,
) -> int:
    fixtures = iter_fixtures(corpus)
    if not fixtures:
        print(f"no MKV fixtures in {corpus}", file=sys.stderr)
        return 1
    failed = 0
    for src in fixtures:
        result = compare_fixture(c_bin, blood_bin, src, flags, validate=validate)
        print("\n".join(result.lines))
        if not result.ok:
            failed += 1
    print(f"{len(fixtures) - failed}/{len(fixtures)} matched")
    return 1 if failed else 0


def _version_text(bin_path: Path) -> str:
    try:
        with tempfile.TemporaryDirectory(prefix="mkclean-ver-") as temp:
            proc = run_process(bin_path, ["--version"], Path(temp))
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return decode_output(proc.stdout) + decode_output(proc.stderr)


def reject_v090(bin_path: Path) -> None:
    text = _version_text(bin_path)
    if "v0.9." in text and "v0.10" not in text:
        raise SystemExit(
            f"error: {bin_path} looks like mkclean v0.9.x; use the v0.10.0 reference binary"
        )


def reference_label(bin_path: Path) -> str:
    text = _version_text(bin_path)
    for token in text.replace("\r", "\n").split():
        if token.startswith("v") and token[1:2].isdigit():
            return f"mkclean {token.rstrip(',')}"
    return "mkclean"


def snapshot_case(bin_path: Path, src: Path, flags: list[str]) -> dict[str, object]:
    directory = stage_copy(src)
    try:
        run = execute(bin_path, flags, Path(directory.name) / src.name)
    finally:
        directory.cleanup()
    return {
        "input": src.name,
        "exit_code": run.exit_code,
        "output_filename": run.output_filename,
        "size": run.size,
        "sha256": run.sha256,
        "mode": format_mode(run.mode) if run.mode is not None else None,
        "stderr": run.stderr,
    }


def record_baselines(c_bin: Path, corpus: Path, flags: list[str], dest: Path) -> int:
    fixtures = iter_fixtures(corpus)
    if not fixtures:
        print(f"no MKV fixtures in {corpus}", file=sys.stderr)
        return 1
    payload = {
        "schema": SCHEMA,
        "reference": reference_label(c_bin),
        "flags": flags,
        "cases": [snapshot_case(c_bin, src, flags) for src in fixtures],
    }
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"recorded {len(fixtures)} cases in {dest}")
    return 0


def _case_diffs(recorded: dict[str, object], fresh: dict[str, object]) -> list[str]:
    diffs = []
    for key in ("exit_code", "output_filename", "size", "sha256", "mode", "stderr"):
        if recorded.get(key) != fresh.get(key):
            if key == "stderr":
                diffs.append(
                    "stderr differs:\n"
                    + stderr_diff(str(recorded.get(key) or ""), str(fresh.get(key) or ""))
                )
            else:
                diffs.append(f"{key}: recorded={recorded.get(key)} fresh={fresh.get(key)}")
    return diffs


def check_baselines(c_bin: Path, corpus: Path, flags: list[str], src_path: Path) -> int:
    if not src_path.is_file():
        print(f"baselines not found: {src_path}", file=sys.stderr)
        return 1
    payload = json.loads(src_path.read_text(encoding="utf-8"))
    recorded_flags = payload.get("flags")
    if recorded_flags != flags:
        print(
            f"baseline flags {recorded_flags} do not match this run {flags}",
            file=sys.stderr,
        )
        return 1
    recorded = {case["input"]: case for case in payload.get("cases", [])}
    fixtures = iter_fixtures(corpus)
    names = [path.name for path in fixtures]
    failed = 0
    missing = sorted(set(recorded) - set(names))
    extra = sorted(set(names) - set(recorded))
    for name in missing:
        print(f"FAIL {name}\n  missing from corpus")
        failed += 1
    for name in extra:
        print(f"FAIL {name}\n  missing from baselines")
        failed += 1
    for path in fixtures:
        if path.name not in recorded:
            continue
        fresh = snapshot_case(c_bin, path, flags)
        diffs = _case_diffs(recorded[path.name], fresh)
        if diffs:
            print(f"FAIL {path.name}")
            for line in diffs:
                print(f"  {line}")
            failed += 1
        else:
            print(f"OK {path.name}")
    if failed:
        print(f"BASELINES FAIL ({failed})")
        return 1
    print(f"BASELINES OK ({len(fixtures)})")
    return 0


def run_cli_case(bin_path: Path, args: list[str]) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory(prefix="mkclean-cli-") as temp:
        proc = run_process(bin_path, args, Path(temp))
    return (
        normalize_exit(proc.returncode),
        decode_output(proc.stderr),
        decode_output(proc.stdout),
    )


def compare_cli(c_bin: Path, blood_bin: Path) -> int:
    cases = (
        ("no-args", []),
        ("--help", ["--help"]),
        ("-h", ["-h"]),
        ("--version", ["--version"]),
    )
    failed = 0
    for name, args in cases:
        c_code, c_err, c_out = run_cli_case(c_bin, args)
        b_code, b_err, b_out = run_cli_case(blood_bin, args)
        diffs = []
        if c_code != b_code:
            diffs.append(f"exit code: c={c_code} blood={b_code}")
        if c_err != b_err:
            diffs.append(f"stderr differs:\n{stderr_diff(c_err, b_err)}")
        if c_out != b_out:
            diffs.append(f"stdout differs:\n{stderr_diff(c_out, b_out)}")
        if diffs:
            print(f"FAIL {name}")
            for line in diffs:
                print(f"  {line}")
            failed += 1
        else:
            print(f"OK {name}")
    print(f"{len(cases) - failed}/{len(cases)} cli matched")
    return 1 if failed else 0


def tdd_guard_watches_blood_matroska2(guard_path: Path | None = None) -> bool:
    path = guard_path or TDD_GUARD
    text = path.read_text(encoding="utf-8")
    watched = (
        '"blood-matroska2" in path' in text or "'blood-matroska2' in path" in text
    )
    if not watched:
        return False
    event = {
        "tool_name": "write",
        "tool_input": {
            "path": "blood-matroska2/src/cluster.blood",
            "content": "fn read_cluster() -> int { return 1 }\n",
        },
    }
    proc = subprocess.run(
        [sys.executable, str(path)],
        input=json.dumps(event),
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.returncode == 2


def cmd_self_test() -> int:
    if not HARNESS_TESTS.is_file():
        print(f"missing {HARNESS_TESTS}", file=sys.stderr)
        return 1
    spec = importlib.util.spec_from_file_location("test_mkclean_harness", HARNESS_TESTS)
    if spec is None or spec.loader is None:
        print(f"could not load {HARNESS_TESTS}", file=sys.stderr)
        return 1
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def _require_bin(path: Path | None, label: str) -> Path:
    if path is None:
        raise SystemExit(f"error: --{label} is required")
    if not path.is_file():
        raise SystemExit(f"error: {label} not found: {path}")
    return path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--c-bin", type=Path, default=None, help="C mkclean v0.10.0 binary")
    parser.add_argument("--blood-bin", type=Path, default=None, help="Blood mkclean binary")
    parser.add_argument("--corpus-dir", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--baselines", type=Path, default=None, help="baselines.json path")
    parser.add_argument(
        "--flags",
        default=DEFAULT_FLAGS,
        help="flags passed to both tools (default: --regression). Example: --flags '--optimize'",
    )
    parser.add_argument("--cli-only", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--record-baselines", action="store_true")
    parser.add_argument("--check-baselines", action="store_true")
    parser.add_argument(
        "--validate",
        action="store_true",
        help="run mkvalidator and ffprobe on each output when those tools are on PATH",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    modes = [
        args.self_test,
        args.record_baselines,
        args.check_baselines,
        args.cli_only,
    ]
    if sum(bool(mode) for mode in modes) > 1:
        parser.error(
            "choose only one of --self-test, --record-baselines, --check-baselines, --cli-only"
        )
    if args.validate and any(modes):
        parser.error("--validate is for the side-by-side file comparison")
    if args.self_test:
        return cmd_self_test()

    flags = parse_flags(args.flags)
    baselines = args.baselines or (args.corpus_dir / "baselines.json")
    c_default = KNOWN_C_BIN if KNOWN_C_BIN.is_file() else None
    c_bin = _require_bin(args.c_bin or c_default, "c-bin")
    reject_v090(c_bin)

    if args.record_baselines:
        return record_baselines(c_bin, args.corpus_dir, flags, baselines)
    if args.check_baselines:
        return check_baselines(c_bin, args.corpus_dir, flags, baselines)
    blood_bin = _require_bin(args.blood_bin, "blood-bin")
    if args.cli_only:
        return compare_cli(c_bin, blood_bin)
    return compare_corpus(c_bin, blood_bin, args.corpus_dir, flags, validate=args.validate)


if __name__ == "__main__":
    sys.exit(main())
