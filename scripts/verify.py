#!/usr/bin/env python3
"""Single-command fs-bld verification gate.

Exit 0 passes, 1 is a gate failure, and 2 is a missing tool or setup error.
A focused run never writes the full-gate receipt.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
PINNED_BLOOD = "0.0.27"
RECEIPT_NAME = "fs-bld-verify-receipt.json"
PHASE2_CBUILD = Path("/workspace/macos-dev-test/work/fs-bld-phase2/cbuild")
CBUILD_CANDIDATES = (PHASE2_CBUILD,)
PHASE2_C_BIN = PHASE2_CBUILD / "mkclean" / "mkclean"
CTEST_REGEX = r"^(corec_parity_test|ebml2_parity_test)$"
MODES = (
    "--regression",
    "--regression --optimize",
    "--regression --remux",
    "--regression --keep-cues",
    "--regression --live",
    "--regression --unsafe",
)
STAGE_ORDER = (
    "blood-version",
    "blood-check",
    "blood-test-all",
    "ctest-parity",
    "side-by-side",
    "portability",
)

SCRIPT_DIR = Path(__file__).resolve().parent
PASSED_RE = re.compile(r"passed=(\d+)")
FAILED_RE = re.compile(r"failed=(\d+)")
VERSION_RE = re.compile(r"(?<![0-9])0\.0\.27(?![0-9])")


def prepend_blood_path() -> None:
    bindir = str(Path.home() / ".blood" / "bin")
    current = os.environ.get("PATH", "")
    parts = [part for part in current.split(os.pathsep) if part]
    if bindir not in parts:
        os.environ["PATH"] = bindir + (os.pathsep + current if current else "")
    # Bytecode caches are not source and would change the gate fingerprint.
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"


def run_argv(
    cmd: list[str],
    cwd: Path,
    timeout: float,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env if env is not None else os.environ.copy(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )


def as_text(data: object) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", "replace")
    return str(data)


def command_text(proc: subprocess.CompletedProcess[object]) -> str:
    return as_text(proc.stdout) + as_text(proc.stderr)


def git_dir(repo: Path) -> Path:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--git-dir"],
        capture_output=True,
        text=True,
        check=True,
    )
    path = Path(proc.stdout.strip())
    if not path.is_absolute():
        path = repo / path
    return path.resolve()


def receipt_path(repo: Path) -> Path:
    return git_dir(repo) / RECEIPT_NAME


def _git_text(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _porcelain_paths(status: str) -> list[str]:
    names: list[str] = []
    for line in status.splitlines():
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


def compute_fingerprint(repo: Path) -> str:
    head = _git_text(repo, "rev-parse", "HEAD").strip()
    status = _git_text(repo, "status", "--porcelain", "-uall")
    rows: list[str] = []
    seen: set[str] = set()
    for name in _porcelain_paths(status):
        if name in seen:
            continue
        seen.add(name)
        path = repo / name
        digest = _sha256_file(path) if path.is_file() else ""
        rows.append(f"{name}:{digest}")
    rows.sort()
    blob = head + "\n" + status + "\n" + "\n".join(rows)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def load_known_differences_from_obj(manifest: dict[str, object]) -> dict[str, object]:
    differences = manifest.get("differences") or []
    if not isinstance(differences, list):
        differences = []
    schema = manifest.get("schema_version", SCHEMA_VERSION)
    return {"schema_version": schema, "differences": list(differences)}


def load_known_differences(path: Path) -> dict[str, object]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"known differences manifest must be an object: {path}")
    return load_known_differences_from_obj(data)


def _subset(expected: object, actual: object) -> bool:
    if not isinstance(expected, dict) or not isinstance(actual, dict):
        return False
    return all(actual.get(key) == value for key, value in expected.items())


def is_known_difference(
    manifest: dict[str, object] | list[object],
    fixture_sha256: str,
    mode: str,
    c_result: dict[str, object],
    blood_result: dict[str, object],
) -> bool:
    if isinstance(manifest, dict):
        entries = manifest.get("differences") or []
    else:
        entries = manifest
    if not isinstance(entries, list):
        return False
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("fixture_sha256")) != str(fixture_sha256):
            continue
        if str(entry.get("mode")) != str(mode):
            continue
        if _subset(entry.get("c") or {}, c_result) and _subset(entry.get("blood") or {}, blood_result):
            return True
    return False


def resolve_repo(explicit: Path | None) -> Path:
    if explicit is not None:
        repo = explicit.resolve()
        if not repo.is_dir():
            raise SystemExit(2)
        return repo
    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        print(proc.stderr.strip() or "error: not a git repository", file=sys.stderr)
        raise SystemExit(2)
    return Path(proc.stdout.strip()).resolve()


def resolve_cbuild(repo: Path, explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit if explicit.is_dir() else None
    dev = repo / "build" / "dev"
    if dev.is_dir():
        return dev
    for candidate in CBUILD_CANDIDATES:
        path = Path(candidate)
        if path.is_dir():
            return path
    return None


def resolve_c_bin(explicit: Path | None, cbuild: Path | None) -> Path | None:
    if explicit is not None:
        return explicit if explicit.is_file() else None
    if cbuild is not None:
        candidate = cbuild / "mkclean" / "mkclean"
        if candidate.is_file():
            return candidate
    if PHASE2_C_BIN.is_file():
        return PHASE2_C_BIN
    return None


def _newer_sources(binary: Path, roots: list[Path]) -> bool:
    if not binary.is_file():
        return True
    stamp = binary.stat().st_mtime
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix not in {".blood", ".json"} and path.name != "package.blood":
                continue
            if path.stat().st_mtime > stamp:
                return True
    return False


def _remove_stray_app(package: Path, out: Path) -> None:
    stray = package / "app"
    if not stray.is_file():
        return
    try:
        if stray.resolve() == out.resolve():
            return
    except OSError:
        return
    stray.unlink()


def ensure_blood_bin(repo: Path, explicit: Path | None) -> tuple[Path | None, str]:
    if explicit is not None:
        if explicit.is_file():
            return explicit, ""
        return None, f"blood mkclean not found: {explicit}"
    out = repo / "build" / "blood-mkclean" / "mkclean"
    package = repo / "blood-mkclean"
    _remove_stray_app(package, out)
    sources = [
        repo / "blood-mkclean",
        repo / "blood-matroska2",
        repo / "blood-ebml2",
        repo / "blood-corec",
    ]
    if out.is_file() and not _newer_sources(out, sources):
        return out, ""
    if not package.is_dir():
        return None, f"blood-mkclean package not found: {package}"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = run_argv(["blood", "build", "-o", str(out)], package, 600, None)
    except FileNotFoundError:
        return None, "blood is not on PATH"
    except subprocess.TimeoutExpired:
        return None, "blood build timed out"
    if proc.returncode != 0 or not out.is_file():
        detail = command_text(proc).strip().splitlines()
        tail = detail[-1] if detail else f"exit {proc.returncode}"
        return None, f"blood build failed: {tail}"
    return out, ""


def _stage(name: str, status: str, started: float, summary: str, detail: str = "") -> dict[str, object]:
    return {
        "name": name,
        "status": status,
        "duration_s": round(time.perf_counter() - started, 3),
        "summary": summary,
        "detail": detail,
    }


def _parse_counts(text: str) -> tuple[int | None, int | None]:
    passed = PASSED_RE.search(text)
    failed = FAILED_RE.search(text)
    if passed is None or failed is None:
        return None, None
    return int(passed.group(1)), int(failed.group(1))


def judge_ctest(code: int, text: str) -> tuple[bool, str]:
    if "No tests were found" in text or "failed out of 0" in text:
        return False, "no tests matched"
    has_corec = "corec_parity_test" in text
    has_ebml = "ebml2_parity_test" in text
    if not has_corec or not has_ebml or ("Passed" not in text and "tests passed" not in text):
        return False, "malformed ctest output"
    if code != 0 or "tests FAILED" in text:
        return False, "ctest failed"
    return True, "corec_parity_test ebml2_parity_test"


def judge_test_all(code: int, text: str) -> tuple[bool, str]:
    if "passed=" not in text:
        return False, "malformed output"
    if code != 0:
        return False, "tests failed"
    return True, "passed"


def _results_differ(c_result: dict[str, object], blood_result: dict[str, object]) -> bool:
    if c_result.get("exit_code") != blood_result.get("exit_code"):
        return True
    if "sha256" in c_result or "sha256" in blood_result:
        if c_result.get("sha256") != blood_result.get("sha256"):
            return True
    if "size" in c_result or "size" in blood_result:
        if c_result.get("size") != blood_result.get("size"):
            return True
    return False


def judge_side_by_side(
    stdout: str,
    code: int,
    manifest: dict[str, object],
    mode: str,
) -> tuple[bool, str, bool]:
    text = stdout.strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            bad: list[str] = []
            cases = data.get("cases") or []
            if isinstance(cases, list):
                for case in cases:
                    if not isinstance(case, dict):
                        continue
                    c_result = case.get("c") if isinstance(case.get("c"), dict) else {}
                    blood_result = case.get("blood") if isinstance(case.get("blood"), dict) else {}
                    if not _results_differ(c_result, blood_result):
                        continue
                    fixture = str(case.get("fixture_sha256") or "")
                    case_mode = str(case.get("mode") or mode)
                    if is_known_difference(manifest, fixture, case_mode, c_result, blood_result):
                        continue
                    bad.append(str(case.get("fixture") or fixture or "fixture"))
            if bad:
                return False, "unlisted difference: " + ", ".join(bad), False
            if code not in (0, 1):
                return False, f"side-by-side exit {code}", code == 2
            label = "known difference" if cases else "matched"
            return True, label, False
    if code == 0:
        return True, "matched", False
    if code == 2:
        return False, "side-by-side setup error", True
    tail = text.splitlines()
    summary = tail[-1] if tail else f"exit {code}"
    return False, summary[:200], False


def _emit(report: dict[str, object], as_json: bool) -> None:
    if as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return
    stages = report.get("stages")
    if isinstance(stages, list):
        for stage in stages:
            if not isinstance(stage, dict):
                continue
            duration = stage.get("duration_s", 0)
            print(
                f"{stage.get('status')} {stage.get('name')} ({float(duration):.1f}s) {stage.get('summary')}"
            )
            detail = stage.get("detail") or ""
            if stage.get("status") == "FAIL" and detail:
                print(detail)
    print("VERIFY_GATE: PASS" if report.get("passed") else "VERIFY_GATE: FAIL")


def _write_receipt(repo: Path, report: dict[str, object]) -> None:
    path = receipt_path(repo)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _finish(repo: Path, stages: list[dict[str, object]], started: float, as_json: bool, setup: bool) -> int:
    passed = (not setup) and all(stage.get("status") == "PASS" for stage in stages)
    report: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "full_gate": True,
        "passed": passed,
        "fingerprint": compute_fingerprint(repo),
        "stages": stages,
        "duration_s": round(time.perf_counter() - started, 3),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    _write_receipt(repo, report)
    _emit(report, as_json)
    if setup:
        return 2
    return 0 if passed else 1


def run_focus(repo: Path, package: str, test_filter: str, as_json: bool) -> int:
    if not test_filter:
        print("error: --focus requires -k TEST", file=sys.stderr)
        return 2
    target = repo if package == "." else repo / package
    if not target.is_dir():
        print(f"error: package not found: {target}", file=sys.stderr)
        return 2
    started = time.perf_counter()
    try:
        proc = run_argv(["blood", "test", "-k", test_filter], target, 900, None)
    except FileNotFoundError:
        print("FAIL focus (0.0s) blood is not on PATH", file=sys.stderr)
        return 2
    except subprocess.TimeoutExpired:
        print("FAIL focus (900.0s) timed out")
        return 1
    text = command_text(proc)
    passed, failed = _parse_counts(text)
    duration = time.perf_counter() - started
    zero_match = proc.returncode == 2 or (passed == 0 and failed == 0)
    ok = proc.returncode == 0 and passed is not None and passed > 0 and failed == 0
    if zero_match:
        summary = "0 matches"
        ok = False
    elif ok:
        summary = f"passed={passed} failed={failed}"
    else:
        summary = "tests failed" if failed else f"exit {proc.returncode}"
    status = "PASS" if ok else "FAIL"
    line = f"{status} focus ({duration:.1f}s) {package} -k {test_filter} {summary}"
    if as_json:
        print(
            json.dumps(
                {
                    "full_gate": False,
                    "passed": ok,
                    "stages": [
                        {
                            "name": "focus",
                            "status": status,
                            "duration_s": round(duration, 3),
                            "summary": summary,
                        }
                    ],
                },
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(line)
    return 0 if ok else 1


def check_receipt(repo: Path) -> int:
    path = receipt_path(repo)
    if not path.is_file():
        print("receipt missing", file=sys.stderr)
        return 1
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        print("receipt is not valid JSON", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        return 1
    if data.get("schema_version") != SCHEMA_VERSION or not data.get("full_gate") or not data.get("passed"):
        print("receipt is not a passing full gate", file=sys.stderr)
        return 1
    current = compute_fingerprint(repo)
    if data.get("fingerprint") != current:
        print("receipt fingerprint does not match the worktree", file=sys.stderr)
        return 1
    print("VERIFY_RECEIPT: PASS")
    return 0


def _run_captured(cmd: list[str], cwd: Path, timeout: float) -> tuple[subprocess.CompletedProcess[object] | None, str]:
    try:
        return run_argv(cmd, cwd, timeout, None), ""
    except FileNotFoundError:
        return None, f"missing tool: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return None, "timed out"


def run_full_gate(repo: Path, args: argparse.Namespace) -> int:
    started = time.perf_counter()
    stages: list[dict[str, object]] = []
    setup = False
    manifest_path = repo / "docs" / "blood-known-differences.json"
    if manifest_path.is_file():
        try:
            manifest = load_known_differences(manifest_path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            manifest = {"schema_version": SCHEMA_VERSION, "differences": []}
            stages.append(
                _stage("blood-version", "FAIL", time.perf_counter(), "manifest unreadable", str(exc))
            )
            return _finish(repo, stages, started, args.json, True)
    else:
        manifest = {"schema_version": SCHEMA_VERSION, "differences": []}

    version_started = time.perf_counter()
    proc, problem = _run_captured(["blood", "version"], repo, 60)
    if proc is None:
        stages.append(_stage("blood-version", "FAIL", version_started, problem, problem))
        return _finish(repo, stages, started, args.json, True)
    version_text = command_text(proc)
    if proc.returncode != 0 or VERSION_RE.search(version_text) is None:
        stages.append(
            _stage("blood-version", "FAIL", version_started, f"wanted {PINNED_BLOOD}", version_text.strip()[:200])
        )
        return _finish(repo, stages, started, args.json, True)
    stages.append(_stage("blood-version", "PASS", version_started, PINNED_BLOOD))

    check_started = time.perf_counter()
    proc, problem = _run_captured(["blood", "check"], repo, 300)
    if proc is None:
        setup = problem.startswith("missing tool")
        stages.append(_stage("blood-check", "FAIL", check_started, problem, problem))
        if setup:
            return _finish(repo, stages, started, args.json, True)
    elif proc.returncode != 0:
        stages.append(_stage("blood-check", "FAIL", check_started, "blood check failed", command_text(proc).strip()[:400]))
    else:
        stages.append(_stage("blood-check", "PASS", check_started, "ok"))

    all_started = time.perf_counter()
    script = SCRIPT_DIR / "blood-test-all.sh"
    proc, problem = _run_captured(["bash", str(script)], repo, 1800)
    if proc is None:
        setup = setup or problem.startswith("missing tool")
        stages.append(_stage("blood-test-all", "FAIL", all_started, problem, problem))
    else:
        text = command_text(proc)
        ok, summary = judge_test_all(proc.returncode, text)
        detail = "" if ok else "\n".join(text.strip().splitlines()[-8:])
        stages.append(_stage("blood-test-all", "PASS" if ok else "FAIL", all_started, summary, detail))

    ctest_started = time.perf_counter()
    cbuild = resolve_cbuild(repo, args.c_build_dir)
    if cbuild is None:
        setup = True
        stages.append(_stage("ctest-parity", "FAIL", ctest_started, "cbuild directory not found", "cbuild directory not found"))
    else:
        proc, problem = _run_captured(
            [
                "ctest",
                "--test-dir",
                str(cbuild),
                "-R",
                CTEST_REGEX,
                "--output-on-failure",
            ],
            repo,
            300,
        )
        if proc is None:
            setup = setup or problem.startswith("missing tool")
            stages.append(_stage("ctest-parity", "FAIL", ctest_started, problem, problem))
        else:
            text = command_text(proc)
            ok, summary = judge_ctest(proc.returncode, text)
            detail = "" if ok else "\n".join(text.strip().splitlines()[-8:])
            stages.append(_stage("ctest-parity", "PASS" if ok else "FAIL", ctest_started, summary, detail))

    side_started = time.perf_counter()
    c_bin = resolve_c_bin(args.c_bin, cbuild)
    blood_bin, blood_problem = ensure_blood_bin(repo, args.blood_bin)
    if c_bin is None or blood_bin is None:
        setup = True
        summary = blood_problem or "C mkclean not found"
        stages.append(_stage("side-by-side", "FAIL", side_started, summary, summary))
    else:
        side_ok = True
        side_summary = "6 modes"
        side_detail = ""
        side_setup = False
        script_path = SCRIPT_DIR / "mkclean_side_by_side.py"
        for mode in MODES:
            proc, problem = _run_captured(
                [
                    sys.executable,
                    str(script_path),
                    "--c-bin",
                    str(c_bin),
                    "--blood-bin",
                    str(blood_bin),
                    f"--flags={mode}",
                ],
                repo,
                600,
            )
            if proc is None:
                side_ok = False
                side_setup = problem.startswith("missing tool")
                side_summary = f"{mode}: {problem}"
                side_detail = problem
                break
            ok, summary, mode_setup = judge_side_by_side(as_text(proc.stdout), proc.returncode, manifest, mode)
            if mode_setup:
                side_setup = True
            if not ok:
                side_ok = False
                side_summary = f"{mode}: {summary}"
                side_detail = command_text(proc).strip()[:400]
                break
            if summary == "known difference":
                side_summary = "known differences"
        if side_setup:
            setup = True
        stages.append(
            _stage(
                "side-by-side",
                "PASS" if side_ok else "FAIL",
                side_started,
                side_summary,
                "" if side_ok else side_detail,
            )
        )

    port_started = time.perf_counter()
    port_script = SCRIPT_DIR / "portability_check.py"
    proc, problem = _run_captured([sys.executable, str(port_script), "--all", "--root", str(repo)], repo, 180)
    if proc is None:
        setup = setup or problem.startswith("missing tool")
        stages.append(_stage("portability", "FAIL", port_started, problem, problem))
    elif proc.returncode == 2:
        setup = True
        detail = command_text(proc).strip()[:400]
        stages.append(_stage("portability", "FAIL", port_started, "usage error", detail))
    elif proc.returncode != 0:
        detail = command_text(proc).strip()[:400]
        stages.append(_stage("portability", "FAIL", port_started, "findings", detail))
    else:
        stages.append(_stage("portability", "PASS", port_started, "clean"))

    ordered = []
    by_name = {str(stage["name"]): stage for stage in stages}
    for name in STAGE_ORDER:
        if name in by_name:
            ordered.append(by_name[name])
    return _finish(repo, ordered, started, args.json, setup)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="fs-bld verification gate")
    parser.add_argument("--repo", type=Path, default=None, help="repository root")
    parser.add_argument("--focus", default=None, help="package directory for a focused Blood test")
    parser.add_argument("-k", dest="k", default=None, help="Blood test filter used with --focus")
    parser.add_argument("--c-build-dir", type=Path, default=None, help="CMake build directory for ctest")
    parser.add_argument("--c-bin", type=Path, default=None, help="C mkclean v0.10.0 binary")
    parser.add_argument("--blood-bin", type=Path, default=None, help="Blood mkclean binary")
    parser.add_argument("--json", action="store_true", help="print the JSON report")
    parser.add_argument("--check-receipt", action="store_true", help="check the full-gate receipt")
    return parser


def main(argv: list[str] | None = None) -> int:
    prepend_blood_path()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)
    try:
        repo = resolve_repo(args.repo)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)
    if args.check_receipt:
        return check_receipt(repo)
    if args.focus is not None:
        return run_focus(repo, args.focus, args.k or "", args.json)
    return run_full_gate(repo, args)


if __name__ == "__main__":
    sys.exit(main())
