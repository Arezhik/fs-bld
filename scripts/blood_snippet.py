#!/usr/bin/env python3
"""Typecheck or test a Blood 0.0.27 snippet in a temporary package.

The temp package is removed in a finally block. A test item with a `needs`
clause is rejected: Blood 0.0.27 takes no `needs` on a test; use `provide`.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NEEDS_RE = re.compile(
    r"(?m)^[ \t]*(?:#\[test\][ \t]*\n[ \t]*)?"
    r"(?:test\b|fn[ \t]+test_[A-Za-z0-9_]*)"
    r"[^\n{]*\bneeds\b"
)

DIAGNOSTIC = (
    "blood_snippet.py: a test takes no `needs` clause; "
    "supply layers with `provide { ... }` (Blood 0.0.27)"
)


def die(message: str, code: int = 2) -> int:
    print(f"blood_snippet.py: {message}", file=sys.stderr)
    return code


def find_blood(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit if explicit.is_file() else None
    found = shutil.which("blood")
    if found:
        return Path(found)
    home = Path.home() / ".blood" / "bin" / "blood"
    if home.is_file():
        return home
    return None


def read_source(args: argparse.Namespace) -> str:
    if args.file is not None:
        return args.file.read_text(encoding="utf-8")
    return sys.stdin.read()


def package_source(mode: str, source: str) -> str:
    if mode != "test":
        return source
    stripped = source.lstrip()
    if stripped.startswith("test ") or stripped.startswith('test"') or stripped.startswith("#[test]"):
        return source
    body = "\n".join(("    " + line) if line else "" for line in source.splitlines())
    return f'test "snippet" {{\n{body}\n}}\n'


def emit(payload: dict[str, object], as_json: bool, stderr_text: str) -> None:
    if stderr_text:
        sys.stderr.write(stderr_text if stderr_text.endswith("\n") else stderr_text + "\n")
    if as_json:
        print(json.dumps(payload))
        return
    status = payload.get("status")
    mode = payload.get("mode")
    print(f"{mode}: {status}")
    stdout = str(payload.get("stdout") or "")
    if stdout:
        sys.stdout.write(stdout if stdout.endswith("\n") else stdout + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a Blood 0.0.27 snippet in a temp package")
    parser.add_argument("--mode", choices=("snippet", "test"), default="snippet")
    parser.add_argument("--file", type=Path)
    parser.add_argument("--blood-bin", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        source = read_source(args)
    except OSError as exc:
        return die(str(exc))
    needs_hit = NEEDS_RE.search(source) is not None
    blood = find_blood(args.blood_bin)
    temp_dir = tempfile.mkdtemp(prefix="blood-snippet-")
    temp_path = Path(temp_dir)
    stdout_text = ""
    stderr_text = ""
    exit_code = 1
    try:
        (temp_path / "Blood.toml").write_text(
            '[package]\nname = "snippet"\n',
            encoding="utf-8",
        )
        (temp_path / "package.blood").write_text(
            'Package {\n    name: "snippet",\n}\n',
            encoding="utf-8",
        )
        src = temp_path / "src"
        src.mkdir()
        (src / "main.blood").write_text(package_source(args.mode, source), encoding="utf-8")
        if needs_hit:
            stderr_text = DIAGNOSTIC
            exit_code = 1
        elif blood is None:
            stderr_text = "blood_snippet.py: blood 0.0.27 was not found"
            exit_code = 1
        else:
            tool = "check" if args.mode == "snippet" else "test"
            try:
                proc = subprocess.run(
                    [str(blood), tool],
                    cwd=temp_path,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=120,
                )
            except subprocess.TimeoutExpired:
                stderr_text = "blood_snippet.py: blood timed out"
                exit_code = 1
            else:
                stdout_text = proc.stdout
                stderr_text = proc.stderr
                exit_code = proc.returncode
    finally:
        shutil.rmtree(temp_path, ignore_errors=True)
    cleaned = not temp_path.exists()
    status = "ok" if exit_code == 0 and cleaned and not needs_hit else "fail"
    if status != "ok" and exit_code == 0:
        exit_code = 1
    payload = {
        "status": status,
        "mode": args.mode,
        "exit_code": exit_code,
        "temp_dir": temp_dir,
        "cleaned": cleaned,
        "stdout": stdout_text,
        "stderr": stderr_text,
    }
    emit(payload, args.json, stderr_text)
    return 0 if status == "ok" else exit_code


if __name__ == "__main__":
    sys.exit(main())
