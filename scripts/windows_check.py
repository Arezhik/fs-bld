#!/usr/bin/env python3
"""Windows/CENCOM verification runner for Blood packages.

Runs ``blood test`` in the selected packages, optionally runs Python unit
tests, and prints one line per check plus ``WINDOWS_CHECK: PASS|FAIL``.
Exit 0 means nothing failed, 1 means a check failed, and 2 is a setup error.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PACKAGES = ("blood-mkclean",)
COUNT_RE = re.compile(r"\b(passed|failed|skipped)=(\d+)\b")
RAN_RE = re.compile(r"Ran (\d+) test")
UNIT_FAIL_RE = re.compile(r"^(?:FAIL|ERROR):\s+(.+)$")
UNIT_SKIP_RE = re.compile(r"skipped\s+'([^']*)'")
_COMPLETE_STOPS = frozenset({"complete", "passed", "pass", "ok", "success"})


def _as_text(data: str | bytes | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data


def parse_blood_counts(text: str) -> tuple[int, int, int] | None:
    """Return passed, failed, skipped from the last Blood summary line."""
    chosen: tuple[int, int, int] | None = None
    for line in text.splitlines():
        if "passed=" not in line or "failed=" not in line:
            continue
        found = {key: int(value) for key, value in COUNT_RE.findall(line)}
        if "passed" not in found or "failed" not in found:
            continue
        chosen = (found["passed"], found["failed"], found.get("skipped", 0))
    return chosen


def parse_unit_counts(text: str) -> tuple[int, int, int] | None:
    """Return passed, failed, skipped from unittest discover output."""
    ran: int | None = None
    for line in text.splitlines():
        match = RAN_RE.search(line.strip())
        if match is not None:
            ran = int(match.group(1))
    if ran is None:
        return None
    failures = _first_int(text, "failures")
    errors = _first_int(text, "errors")
    skipped = _first_int(text, "skipped")
    failed = failures + errors
    passed = ran - failed - skipped
    if passed < 0:
        passed = 0
    return passed, failed, skipped


def _first_int(text: str, name: str) -> int:
    match = re.search(rf"\b{name}=(\d+)\b", text)
    if match is None:
        return 0
    return int(match.group(1))


def _unique(names: list[str]) -> list[str]:
    seen: set[str] = set()
    chosen: list[str] = []
    for name in names:
        if name in seen:
            continue
        seen.add(name)
        chosen.append(name)
    return chosen


def _json_object(text: str) -> dict[str, object] | None:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _stop_text(observation: object) -> str | None:
    if isinstance(observation, str):
        return observation
    if not isinstance(observation, dict):
        return None
    stop = observation.get("stop")
    if isinstance(stop, str):
        return stop
    return None


def _choice_skipped(choice: dict[str, object], stop: str | None) -> bool:
    if choice.get("skipped") is True:
        return True
    if stop is None:
        return False
    token = stop.strip().casefold()
    return token == "skipped" or token.startswith("skip")


def names_from_choices(choices: object) -> tuple[list[str], list[str]]:
    """Split Blood JSON choices into failed and skipped names."""
    failed: list[str] = []
    skipped: list[str] = []
    if not isinstance(choices, list):
        return [], []
    for choice in choices:
        if not isinstance(choice, dict):
            continue
        raw_name = choice.get("name")
        if not isinstance(raw_name, str) or raw_name.strip() == "":
            continue
        name = raw_name.strip()
        stop = _stop_text(choice.get("observation"))
        if _choice_skipped(choice, stop):
            skipped.append(name)
            continue
        if stop is None or stop.strip().casefold() in _COMPLETE_STOPS:
            continue
        failed.append(name)
    return _unique(failed), _unique(skipped)


def _as_count(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise TypeError(f"not a count: {value!r}")
    return int(value)


def counts_from_payload(payload: dict[str, object]) -> tuple[int, int, int] | None:
    if "passed" not in payload or "failed" not in payload:
        return None
    try:
        passed = _as_count(payload["passed"])
        failed = _as_count(payload["failed"])
        skipped = _as_count(payload.get("skipped", 0))
    except (TypeError, ValueError):
        return None
    return passed, failed, skipped


def parse_blood_text_names(text: str) -> tuple[list[str], list[str]]:
    """Names are header lines followed by an indented fail or skip line."""
    failed: list[str] = []
    skipped: list[str] = []
    lines = text.splitlines()
    index = 0
    while index + 1 < len(lines):
        current = lines[index]
        nxt = lines[index + 1]
        if not current.strip() or current[:1].isspace():
            index += 1
            continue
        body = nxt.lstrip(" \t")
        if body == nxt or not body:
            index += 1
            continue
        kind = body.casefold()
        if kind.startswith("fail"):
            failed.append(current.strip())
            index += 2
            continue
        if kind.startswith("skip"):
            skipped.append(current.strip())
            index += 2
            continue
        index += 1
    return _unique(failed), _unique(skipped)


def parse_blood_outcome(text: str) -> tuple[tuple[int, int, int] | None, list[str], list[str]]:
    """Prefer Blood ``--format=json``; otherwise use the text summary and fail headers."""
    payload = _json_object(text)
    if payload is not None and ("choices" in payload or "passed" in payload or "failed" in payload):
        counts = counts_from_payload(payload)
        if counts is None:
            counts = parse_blood_counts(text)
        if "choices" in payload:
            failed, skipped = names_from_choices(payload.get("choices"))
        else:
            failed, skipped = parse_blood_text_names(text)
        return counts, failed, skipped
    failed, skipped = parse_blood_text_names(text)
    return parse_blood_counts(text), failed, skipped


def parse_unit_names(text: str) -> tuple[list[str], list[str]]:
    """Names from ``FAIL:`` / ``ERROR:`` lines and verbose ``skipped '...'`` lines."""
    failed: list[str] = []
    skipped: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        match = UNIT_FAIL_RE.match(line)
        if match is not None:
            name = match.group(1).strip()
            if name:
                failed.append(name)
            continue
        skip = UNIT_SKIP_RE.search(line)
        if skip is None:
            continue
        if "..." in line:
            name = line.partition("...")[0].strip()
            if name:
                skipped.append(name)
                continue
        quoted = skip.group(1).strip()
        if quoted:
            skipped.append(quoted)
    return _unique(failed), _unique(skipped)


def discover_packages(repo: Path) -> list[str]:
    """List blood-* packages, plus ``blood`` (mkparts), that have a manifest."""
    if not repo.is_dir():
        return []
    names: list[str] = []
    for child in sorted(repo.iterdir(), key=lambda item: item.name):
        if not child.is_dir():
            continue
        if child.name != "blood" and not child.name.startswith("blood-"):
            continue
        if (child / "Blood.toml").is_file() or (child / "package.blood").is_file():
            names.append(child.name)
    return names


def resolve_blood(explicit: str | None) -> Path | None:
    """Find blood. An explicit path is used as given and does not fall through."""
    if explicit is not None and explicit.strip() != "":
        candidate = Path(explicit)
        if candidate.is_file():
            return candidate
        return None
    env_bin = os.environ.get("BLOOD_BIN", "").strip()
    if env_bin:
        candidate = Path(env_bin)
        if candidate.is_file():
            return candidate
    found = shutil.which("blood")
    if found:
        candidate = Path(found)
        if candidate.is_file():
            return candidate
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        candidate = Path(local) / "Programs" / "Blood" / "bin" / "blood.exe"
        if candidate.is_file():
            return candidate
    home_bin = Path.home() / ".blood" / "bin"
    for name in ("blood", "blood.exe"):
        candidate = home_bin / name
        if candidate.is_file():
            return candidate
    return None


def read_version(blood: Path, timeout: float) -> str:
    try:
        proc = subprocess.run(
            [str(blood), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    text = (proc.stdout or "").strip() or (proc.stderr or "").strip()
    if not text:
        return ""
    return text.splitlines()[0].strip()


def _run_command(
    cmd: list[str],
    cwd: Path,
    timeout: float,
    env: dict[str, str] | None = None,
) -> tuple[int, str, float]:
    started = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        duration = time.monotonic() - started
        output = _as_text(exc.stdout) + "\n" + _as_text(exc.stderr)
        return 1, output, duration
    except OSError as exc:
        duration = time.monotonic() - started
        return 1, str(exc), duration
    duration = time.monotonic() - started
    output = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    return int(proc.returncode), output, duration


def run_package(blood: Path, folder: Path, name: str, timeout: float) -> dict[str, object]:
    code, output, duration = _run_command(
        [str(blood), "test", "--no-color", "--format=json"],
        folder,
        timeout,
    )
    counts, failed_tests, skipped_tests = parse_blood_outcome(output)
    if counts is None:
        passed, failed, skipped = 0, 1, 0
        ok = False
    else:
        passed, failed, skipped = counts
        ok = code == 0 and failed == 0
    return {
        "name": name,
        "status": "PASS" if ok else "FAIL",
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "failed_tests": failed_tests,
        "skipped_tests": skipped_tests,
        "exit_code": code,
        "duration_s": round(duration, 3),
    }


def _unit_env(blood: Path | None) -> dict[str, str]:
    """Put the resolved blood directory on PATH for tests that call ``blood``."""
    env = os.environ.copy()
    if blood is None:
        return env
    bindir = str(blood.resolve().parent)
    current = env.get("PATH", "")
    env["PATH"] = bindir + (os.pathsep + current if current else "")
    return env


def run_unit(repo: Path, timeout: float, blood: Path | None = None) -> dict[str, object]:
    code, output, duration = _run_command(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests/unit", "-v"],
        repo,
        timeout,
        env=_unit_env(blood),
    )
    counts = parse_unit_counts(output)
    failed_tests, skipped_tests = parse_unit_names(output)
    if counts is None:
        passed, failed, skipped = 0, 1, 0
        ok = False
    else:
        passed, failed, skipped = counts
        ok = code == 0 and failed == 0
    return {
        "status": "PASS" if ok else "FAIL",
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "failed_tests": failed_tests,
        "skipped_tests": skipped_tests,
        "exit_code": code,
        "duration_s": round(duration, 3),
    }


def format_line(status: str, name: str, passed: int, failed: int, skipped: int, seconds: float) -> str:
    return (
        f"{status} {name} passed={passed} failed={failed} "
        f"skipped={skipped} ({seconds:.1f}s)"
    )


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def print_details(pkg: str, failed: object, skipped: object) -> None:
    for name in _string_list(failed):
        print(f"  FAILED {pkg}: {name}")
    for name in _string_list(skipped):
        print(f"  SKIPPED {pkg}: {name}")


def read_commit(repo: Path, timeout: float) -> str:
    """Return git rev-parse HEAD for repo, or an empty string when git cannot."""
    if not (repo / ".git").exists():
        return ""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if proc.returncode != 0:
        return ""
    return (proc.stdout or "").strip()


def collect_failed(packages: list[dict[str, object]], unit: dict[str, object] | None) -> list[str]:
    names: list[str] = []
    for item in packages:
        pkg = str(item.get("name", ""))
        for test_name in _string_list(item.get("failed_tests")):
            names.append(f"{pkg}: {test_name}")
    if unit is not None:
        for test_name in _string_list(unit.get("failed_tests")):
            names.append(f"unit-tests: {test_name}")
    return names


def select_packages(repo: Path, pkgs: list[str] | None, all_pkgs: bool) -> list[str]:
    if all_pkgs:
        return discover_packages(repo)
    if pkgs:
        return list(pkgs)
    return list(DEFAULT_PACKAGES)


def _die(message: str) -> int:
    print(f"windows_check.py: {message}", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CENCOM Windows Blood verification runner")
    parser.add_argument("--repo", type=Path, default=None, help="repository root (default: this repo)")
    parser.add_argument("--blood-bin", default=None, help="path to blood (default: discover)")
    parser.add_argument("--pkg", action="append", default=None, help="package directory name (repeatable)")
    parser.add_argument(
        "--all-pkgs",
        action="store_true",
        help="run every blood-* package (and blood/) that has Blood.toml or package.blood",
    )
    parser.add_argument("--unit", action="store_true", help="also run python -m unittest discover -s tests/unit")
    parser.add_argument("--json", action="store_true", help="also print a JSON report")
    parser.add_argument("--timeout", type=float, default=300, help="seconds per package and for unit tests")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo = (args.repo if args.repo is not None else ROOT).resolve()
    if not repo.is_dir():
        return _die(f"repository not found: {repo}")
    if args.timeout <= 0:
        return _die("timeout must be positive")
    blood = resolve_blood(args.blood_bin)
    if blood is None:
        return _die("blood binary not found")
    names = select_packages(repo, args.pkg, args.all_pkgs)
    if not names:
        return _die("no Blood packages found")
    for name in names:
        folder = repo / name
        if not folder.is_dir():
            return _die(f"package directory not found: {name}")
    version = read_version(blood, args.timeout)
    packages = [run_package(blood, repo / name, name, args.timeout) for name in names]
    unit = run_unit(repo, args.timeout, blood) if args.unit else None
    ok = all(item["status"] == "PASS" for item in packages)
    if unit is not None and unit["status"] != "PASS":
        ok = False
    overall = "PASS" if ok else "FAIL"
    report: dict[str, object] = {
        "packages": packages,
        "unit": unit,
        "overall": overall,
        "blood_version": version,
        "host_os": platform.system(),
        "commit": read_commit(repo, args.timeout),
        "failed_tests": collect_failed(packages, unit),
    }
    for item in packages:
        print(
            format_line(
                str(item["status"]),
                str(item["name"]),
                int(item["passed"]),
                int(item["failed"]),
                int(item["skipped"]),
                float(item["duration_s"]),
            )
        )
        print_details(str(item["name"]), item.get("failed_tests"), item.get("skipped_tests"))
    if unit is not None:
        print(
            format_line(
                str(unit["status"]),
                "unit-tests",
                int(unit["passed"]),
                int(unit["failed"]),
                int(unit["skipped"]),
                float(unit["duration_s"]),
            )
        )
        print_details("unit-tests", unit.get("failed_tests"), unit.get("skipped_tests"))
    print(f"WINDOWS_CHECK: {overall}")
    if args.json:
        print(json.dumps(report, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
