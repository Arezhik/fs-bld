#!/usr/bin/env python3
"""Compare C mkclean and Blood mkclean on one input.

Reports MATCH or DIFF per mode: exit codes, output lengths, the first
differing byte, that byte's EBML path in each output, and a short hex window.
Exit 0 when every mode matches, 1 when any mode differs, and 2 on setup errors.
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import ebml_util

REPO_ROOT = Path(__file__).resolve().parents[1]
PHASE2_C_BIN = Path("/workspace/macos-dev-test/work/fs-bld-phase2/cbuild/mkclean/mkclean")
MODES = (
    "--regression",
    "--regression --optimize",
    "--regression --remux",
    "--regression --keep-cues",
    "--regression --live",
    "--regression --unsafe",
)


class ProbeError(Exception):
    """The probe could not run a tool or read its input."""


@dataclass
class ModeResult:
    flags: str
    status: str
    c_rc: int
    blood_rc: int
    c_len: int
    blood_len: int
    first_diff: int | None
    c_path: str
    blood_path: str
    c_hex: str
    blood_hex: str
    c_out: bytes
    blood_out: bytes

    @property
    def matched(self) -> bool:
        return self.status == "MATCH"


def resolve_bin(path: Path | None) -> Path | None:
    if path is None or not path.is_file():
        return None
    return path


def discover_blood_bin(repo: Path) -> Path | None:
    """Prefer `build/blood-mkclean/mkclean`, then a file at `build/blood-mkclean`."""
    candidates = (
        repo / "build" / "blood-mkclean" / "mkclean",
        repo / "build" / "blood-mkclean",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def discover_c_bin(repo: Path) -> Path | None:
    """Same lookup order as verify.py: the dev build, then the phase2 binary."""
    candidates = (
        repo / "build" / "dev" / "mkclean" / "mkclean",
        PHASE2_C_BIN,
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def first_diff_offset(left: bytes, right: bytes) -> int | None:
    if left == right:
        return None
    limit = min(len(left), len(right))
    for index in range(limit):
        if left[index] != right[index]:
            return index
    return limit


def run_tool(bin_path: Path, flags: str, src: bytes) -> tuple[int, bytes]:
    """Run mkclean in a fresh temp directory. The caller owns nothing afterward."""
    args = shlex.split(flags) if flags.strip() else []
    try:
        with tempfile.TemporaryDirectory(prefix="parity-probe-") as temp:
            root = Path(temp)
            target = root / "input.mkv"
            target.write_bytes(src)
            proc = subprocess.run(
                [str(bin_path), *args, target.name],
                cwd=str(root),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=60,
                check=False,
            )
            output = root / f"clean.{target.name}"
            payload = output.read_bytes() if output.is_file() else b""
            return proc.returncode, payload
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProbeError(str(exc)) from exc


def compare_mode(flags: str, src: bytes, c_bin: Path, blood_bin: Path) -> ModeResult:
    c_rc, c_out = run_tool(c_bin, flags, src)
    blood_rc, blood_out = run_tool(blood_bin, flags, src)
    diff = first_diff_offset(c_out, blood_out)
    matched = c_rc == blood_rc and diff is None
    if diff is None:
        c_path = ""
        blood_path = ""
        c_hex = ""
        blood_hex = ""
    else:
        c_path = ebml_util.element_path(c_out, diff)
        blood_path = ebml_util.element_path(blood_out, diff)
        c_hex = ebml_util.hex_context(c_out, diff)
        blood_hex = ebml_util.hex_context(blood_out, diff)
    return ModeResult(
        flags=flags,
        status="MATCH" if matched else "DIFF",
        c_rc=c_rc,
        blood_rc=blood_rc,
        c_len=len(c_out),
        blood_len=len(blood_out),
        first_diff=diff,
        c_path=c_path,
        blood_path=blood_path,
        c_hex=c_hex,
        blood_hex=blood_hex,
        c_out=c_out,
        blood_out=blood_out,
    )


def format_human(result: ModeResult) -> list[str]:
    line = (
        f"{result.status} flags={result.flags} "
        f"c_rc={result.c_rc} blood_rc={result.blood_rc} "
        f"c_len={result.c_len} blood_len={result.blood_len}"
    )
    if result.status == "DIFF":
        shown = "none" if result.first_diff is None else str(result.first_diff)
        line += f" first_diff={shown}"
    lines = [line]
    if result.status == "DIFF":
        lines.append(f"  c_path: {result.c_path}")
        lines.append(f"  blood_path: {result.blood_path}")
        lines.append(f"  c_hex: {result.c_hex}")
        lines.append(f"  blood_hex: {result.blood_hex}")
    return lines


def vector_of(result: ModeResult, src: bytes) -> dict[str, object]:
    return {
        "input_hex": src.hex(),
        "flags": result.flags,
        "c_rc": result.c_rc,
        "blood_rc": result.blood_rc,
        "c_out_hex": result.c_out.hex(),
        "blood_out_hex": result.blood_out.hex(),
        "matched": result.matched,
        "first_diff": result.first_diff,
    }


def mode_json(result: ModeResult) -> dict[str, object]:
    return {
        "flags": result.flags,
        "status": result.status,
        "c_rc": result.c_rc,
        "blood_rc": result.blood_rc,
        "c_len": result.c_len,
        "blood_len": result.blood_len,
        "first_diff": result.first_diff,
        "c_path": result.c_path,
        "blood_path": result.blood_path,
        "c_hex": result.c_hex,
        "blood_hex": result.blood_hex,
    }


def _slug(flags: str) -> str:
    parts = [part.lstrip("-") for part in shlex.split(flags)]
    text = "-".join(part for part in parts if part)
    return text or "default"


def _keep(directory: Path, result: ModeResult, src: bytes) -> None:
    mode_dir = directory / _slug(result.flags)
    mode_dir.mkdir(parents=True, exist_ok=True)
    (mode_dir / "input.mkv").write_bytes(src)
    (mode_dir / "c.mkv").write_bytes(result.c_out)
    (mode_dir / "blood.mkv").write_bytes(result.blood_out)


def _load_input(args: argparse.Namespace) -> bytes:
    selected = sum(bool(item) for item in (args.file, args.hex is not None, args.stdin))
    # `--hex ""` is an explicit empty value and still counts as the hex source.
    if args.hex is not None:
        selected = sum(bool(item) for item in (args.file, True, args.stdin))
    if selected != 1:
        raise ProbeError("pass exactly one of --file, --hex, or --stdin")
    if args.file is not None:
        path = Path(args.file)
        if not path.is_file():
            raise ProbeError(f"input not found: {path}")
        return path.read_bytes()
    if args.hex is not None:
        try:
            return bytes.fromhex("".join(str(args.hex).split()))
        except ValueError as exc:
            raise ProbeError("invalid --hex") from exc
    return sys.stdin.buffer.read()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare C and Blood mkclean on one input")
    parser.add_argument("--file", type=Path, help="input Matroska or EBML file")
    parser.add_argument("--hex", help="input bytes as hex")
    parser.add_argument("--stdin", action="store_true", help="read input bytes from stdin")
    parser.add_argument("--flags", default="--regression", help="flags for both tools")
    parser.add_argument("--all-modes", action="store_true", help="run the six regression modes")
    parser.add_argument("--c-bin", type=Path, help="C mkclean binary")
    parser.add_argument("--blood-bin", type=Path, help="Blood mkclean binary")
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    parser.add_argument("--keep", type=Path, help="directory for input and both outputs")
    parser.add_argument("--emit-vector", type=Path, help="write a JSON parity vector")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)
    try:
        src = _load_input(args)
    except ProbeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.c_bin is not None:
        c_bin = resolve_bin(args.c_bin)
    else:
        c_bin = discover_c_bin(REPO_ROOT)
    if args.blood_bin is not None:
        blood_bin = resolve_bin(args.blood_bin)
    else:
        blood_bin = discover_blood_bin(REPO_ROOT)
    if c_bin is None or blood_bin is None:
        missing = []
        if c_bin is None:
            missing.append("C mkclean")
        if blood_bin is None:
            missing.append("Blood mkclean")
        print("error: not found: " + ", ".join(missing), file=sys.stderr)
        return 2
    modes = MODES if args.all_modes else (args.flags,)
    results: list[ModeResult] = []
    try:
        for flags in modes:
            result = compare_mode(flags, src, c_bin, blood_bin)
            results.append(result)
            if args.keep is not None:
                _keep(args.keep, result, src)
    except ProbeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    matched = all(result.matched for result in results)
    if args.json:
        report = {"matched": matched, "modes": [mode_json(result) for result in results]}
        print(json.dumps(report, indent=2))
    else:
        for result in results:
            for line in format_human(result):
                print(line)
    if args.emit_vector is not None:
        vectors = [vector_of(result, src) for result in results]
        payload: object = vectors if args.all_modes else vectors[0]
        args.emit_vector.parent.mkdir(parents=True, exist_ok=True)
        args.emit_vector.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 0 if matched else 1


if __name__ == "__main__":
    sys.exit(main())
