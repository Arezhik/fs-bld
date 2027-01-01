#!/usr/bin/env python3
"""Windows portability pre-check for Blood tests and Python scripts.

Reports path:line: rule: message. Exit 0 is clean, 1 means findings, 2 is usage.
An inline portability-ok: comment opts that line out. The checker source and
tests/unit/test_portability_check.py are skipped so pattern literals stay quiet.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

EXEMPT_NAMES = {"portability_check.py", "test_portability_check.py"}
TMP_RE = re.compile(r"""["']/tmp/""")
HOST_ASSERT_RE = re.compile(
    r"""assert\s+[A-Za-z_][A-Za-z0-9_]*\s*==\s*(?P<quote>["'])(?P<body>(?:(?!(?P=quote)).)*)(?P=quote)"""
)
SHELL_LN_RE = re.compile(r"\bln\b")
SHELL_CHMOD_RE = re.compile(r"\bchmod\b")
UNIT_FS_RE = re.compile(r"\b(mkdir|makedirs|chdir|mkdtemp|open)\s*\(")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    message: str

    def format(self) -> str:
        return f"{self.path}:{self.line}: {self.rule}: {self.message}"

    def as_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "line": self.line,
            "rule": self.rule,
            "message": self.message,
        }


def _opt_out(line: str) -> bool:
    return "portability-ok:" in line


def _is_unit_test(path: str) -> bool:
    parts = Path(path).parts
    return "tests" in parts and "unit" in parts


def _suffix(path: str) -> str:
    return Path(path).suffix.lower()


def _tmp_finding(path: str, line_no: int, line: str) -> Finding | None:
    if not TMP_RE.search(line) or _opt_out(line):
        return None
    suffix = _suffix(path)
    if suffix == ".py" and _is_unit_test(path):
        # Unit tests embed /tmp strings as normalizer fixtures. Flag only real FS use.
        if UNIT_FS_RE.search(line) is None:
            return None
    elif suffix not in {".blood", ".py", ".sh"}:
        return None
    return Finding(path, line_no, "tmp-path", "hardcoded /tmp path")


def _posix_finding(path: str, line_no: int, line: str) -> Finding | None:
    if _opt_out(line):
        return None
    suffix = _suffix(path)
    if suffix == ".blood":
        if SHELL_LN_RE.search(line) or SHELL_CHMOD_RE.search(line):
            return Finding(path, line_no, "posix-shell", "POSIX-only shell command")
        return None
    if suffix == ".py" and "ln -s" in line:
        return Finding(path, line_no, "posix-shell", "POSIX-only shell command")
    return None


def _host_finding(path: str, line_no: int, line: str) -> Finding | None:
    if _suffix(path) != ".blood" or _opt_out(line) or "assert" not in line:
        return None
    if "_for_os" in line or "expect_host_dst" in line:
        return None
    match = HOST_ASSERT_RE.search(line)
    if match is None:
        return None
    body = match.group("body")
    # Escape sequences such as \n and \r are not host delimiters.
    if "/" not in body:
        return None
    return Finding(path, line_no, "host-delimiter", "asserted host path delimiter")


def _test_blocks(lines: list[str]) -> list[list[tuple[int, str]]]:
    blocks: list[list[tuple[int, str]]] = []
    index = 0
    total = len(lines)
    while index < total:
        stripped = lines[index].lstrip()
        if not stripped.startswith("test ") and not stripped.startswith("test\""):
            index += 1
            continue
        depth = 0
        started = False
        block: list[tuple[int, str]] = []
        cursor = index
        while cursor < total:
            block.append((cursor + 1, lines[cursor]))
            depth += lines[cursor].count("{") - lines[cursor].count("}")
            if "{" in lines[cursor]:
                started = True
            if started and depth <= 0:
                break
            cursor += 1
        blocks.append(block)
        index = cursor + 1
    return blocks


def _symlink_findings(path: str, lines: list[str]) -> list[Finding]:
    if _suffix(path) != ".blood":
        return []
    findings: list[Finding] = []
    for block in _test_blocks(lines):
        body = "\n".join(line for _, line in block)
        if "symlink_or_skip" in body:
            continue
        for line_no, line in block:
            if _opt_out(line):
                continue
            if "std.sys.Fs.symlink" in line or ".symlink(" in line or "ln -s" in line:
                findings.append(
                    Finding(
                        path,
                        line_no,
                        "symlink-skip",
                        "symlink created without symlink_or_skip",
                    )
                )
    return findings


def scan_text(path: str, text: str) -> list[Finding]:
    if Path(path).name in EXEMPT_NAMES:
        return []
    lines = text.splitlines()
    findings: list[Finding] = []
    for index, line in enumerate(lines, start=1):
        tmp = _tmp_finding(path, index, line)
        if tmp is not None:
            findings.append(tmp)
        posix = _posix_finding(path, index, line)
        if posix is not None:
            findings.append(posix)
        host = _host_finding(path, index, line)
        if host is not None:
            findings.append(host)
    findings.extend(_symlink_findings(path, lines))
    return findings


def scan_file(path: Path, *, display: str | None = None) -> list[Finding]:
    if path.name in EXEMPT_NAMES:
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return scan_text(display or str(path), text)


def _display(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def iter_all_files(root: Path) -> list[Path]:
    files: list[Path] = []
    if not root.is_dir():
        return files
    for child in sorted(root.iterdir(), key=lambda item: item.name):
        if child.is_dir() and child.name.startswith("blood"):
            files.extend(sorted(child.rglob("*.blood")))
    unit = root / "tests" / "unit"
    if unit.is_dir():
        files.extend(sorted(path for path in unit.glob("*.py") if path.is_file()))
    scripts = root / "scripts"
    if scripts.is_dir():
        files.extend(sorted(path for path in scripts.glob("*.py") if path.is_file()))
    return files


def _git(root: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, proc.stdout


def _porcelain_paths(text: str) -> list[str]:
    names: list[str] = []
    for line in text.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip()
        if " -> " in path:
            path = path.split(" -> ", 1)[1].strip()
        if len(path) >= 2 and path[0] == path[-1] == '"':
            path = path[1:-1]
        if path:
            names.append(path)
    return names


def changed_files(root: Path) -> list[Path]:
    names: list[str] = []
    code, _out = _git(root, "rev-parse", "--verify", "origin/main")
    if code == 0:
        diff_code, diff = _git(root, "diff", "--name-only", "origin/main")
        if diff_code == 0:
            names.extend(line.strip() for line in diff.splitlines() if line.strip())
    else:
        parent_code, _parent = _git(root, "rev-parse", "--verify", "HEAD~1")
        if parent_code == 0:
            diff_code, diff = _git(root, "diff", "--name-only", "HEAD~1")
            if diff_code == 0:
                names.extend(line.strip() for line in diff.splitlines() if line.strip())
    status_code, status = _git(root, "status", "--porcelain", "-uall")
    if status_code == 0:
        names.extend(_porcelain_paths(status))
    seen: set[str] = set()
    files: list[Path] = []
    for name in names:
        if name in seen:
            continue
        seen.add(name)
        path = root / name
        if path.is_file() and path.suffix.lower() in {".blood", ".py", ".sh"}:
            files.append(path)
    return files


def collect_paths(root: Path, paths: list[str] | None, scan_all: bool) -> list[Path]:
    if paths:
        collected: list[Path] = []
        for item in paths:
            path = Path(item)
            if not path.is_absolute():
                path = root / path
            if path.is_file():
                collected.append(path)
        return collected
    if scan_all:
        return iter_all_files(root)
    return changed_files(root)


def scan_paths(root: Path, paths: list[Path]) -> list[Finding]:
    findings: list[Finding] = []
    for path in paths:
        findings.extend(scan_file(path, display=_display(root, path)))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Windows portability pre-check")
    parser.add_argument("--all", action="store_true", help="scan Blood, unit tests, and scripts")
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    parser.add_argument("--root", type=Path, default=None, help="repository root (default: cwd)")
    parser.add_argument("--paths", nargs="*", default=None, help="files to scan instead of the default set")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)
    root = (args.root or Path.cwd()).resolve()
    if not root.is_dir():
        print(f"error: root is not a directory: {root}", file=sys.stderr)
        return 2
    selected = collect_paths(root, args.paths, args.all)
    findings = scan_paths(root, selected)
    if args.json:
        payload = {"count": len(findings), "findings": [item.as_dict() for item in findings]}
        print(json.dumps(payload, indent=2))
    else:
        for item in findings:
            print(item.format())
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
