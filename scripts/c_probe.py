#!/usr/bin/env python3
"""Query corec and libebml2 through small C adapters and emit JSON vectors.

Each case runs in its own process. A crash or timeout is a JSON result, not a
traceback. Build products stay in the system temp cache, never in the repo.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBES = ROOT / "tests" / "probes"
PHASE2_CBUILD = Path("/workspace/macos-dev-test/work/fs-bld-phase2/cbuild")

ADAPTERS = {
    "StringToInt": PROBES / "corec_probe.c",
    "StringToInt64": PROBES / "corec_probe.c",
    "SplitPath": PROBES / "corec_probe.c",
    "AddPathDelimiter": PROBES / "corec_probe.c",
    "EBML_CodedSizeLength": PROBES / "ebml2_probe.c",
    "EBML_CodedSizeLengthSigned": PROBES / "ebml2_probe.c",
    "EBML_CodedValueLength": PROBES / "ebml2_probe.c",
    "EBML_DateToString": PROBES / "ebml2_probe.c",
}

COREC_LIBS = (
    "libcorec_parser.a",
    "libcorec_file.a",
    "libcorec_date.a",
    "libcorec_charconvert.a",
    "libcorec_node.a",
    "libcorec_array.a",
    "libcorec_str.a",
)
EBML_LIBS = ("libebml2.a",) + COREC_LIBS
FLAG_SOURCES = ("ebmldate.c", "strtypes.c", "tools.c", "date_libc.c")


def die(message: str, code: int = 2) -> int:
    print(f"c_probe.py: {message}", file=sys.stderr)
    return code


def git_head(root: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def discover_cbuild(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit if explicit.is_dir() else None
    candidates = [
        Path.cwd() / "build",
        Path.cwd() / "cbuild",
        ROOT / "build",
        ROOT / "cbuild",
        PHASE2_CBUILD,
    ]
    for candidate in candidates:
        if candidate.is_dir() and _has_lib(candidate, "libcorec_str.a"):
            return candidate
    return None


def _has_lib(cbuild: Path, name: str) -> bool:
    return any(cbuild.rglob(name))


def _find_lib(cbuild: Path, name: str) -> Path | None:
    for path in cbuild.rglob(name):
        if path.is_file():
            return path
    return None


def _split_flags(command: str) -> tuple[list[str], list[str], str | None]:
    parts = shlex.split(command)
    includes: list[str] = []
    defines: list[str] = []
    compiler = parts[0] if parts else None
    index = 0
    while index < len(parts):
        part = parts[index]
        if part == "-I" and index + 1 < len(parts):
            includes.append(parts[index + 1])
            index += 2
            continue
        if part.startswith("-I") and len(part) > 2:
            includes.append(part[2:])
        elif part.startswith("-D"):
            defines.append(part)
        index += 1
    return includes, defines, compiler


def compile_flags(cbuild: Path) -> tuple[list[str], list[str], str]:
    commands = cbuild / "compile_commands.json"
    includes: list[str] = []
    defines: list[str] = []
    compiler = "cc"
    seen_inc: set[str] = set()
    seen_def: set[str] = set()
    if commands.is_file():
        try:
            rows = json.loads(commands.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            rows = []
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                filename = str(row.get("file") or "")
                if not filename.endswith(FLAG_SOURCES):
                    continue
                command = row.get("command")
                if not isinstance(command, str):
                    args = row.get("arguments")
                    command = " ".join(args) if isinstance(args, list) else ""
                incs, defs, cc = _split_flags(command)
                if cc and compiler == "cc":
                    compiler = cc
                for inc in incs:
                    if inc not in seen_inc and Path(inc).is_dir():
                        seen_inc.add(inc)
                        includes.append(inc)
                for define in defs:
                    if define not in seen_def:
                        seen_def.add(define)
                        defines.append(define)
    if not includes:
        for path in (
            cbuild / "libebml2",
            cbuild / "corec" / "corec",
            ROOT / "libebml2",
            ROOT / "corec" / "corec",
            ROOT / "corec" / "corec" / "helpers",
            ROOT / "corec",
        ):
            if path.is_dir() and str(path) not in seen_inc:
                includes.append(str(path))
        for define in ("-DHAS_EBML2", "-DEBML2_UGLY_HACKS_API"):
            if define not in seen_def:
                defines.append(define)
    return includes, defines, compiler


def libs_for(source: Path, cbuild: Path) -> list[Path]:
    names = EBML_LIBS if source.name.startswith("ebml") else COREC_LIBS
    found: list[Path] = []
    missing: list[str] = []
    for name in names:
        path = _find_lib(cbuild, name)
        if path is None:
            missing.append(name)
        else:
            found.append(path)
    if missing:
        raise FileNotFoundError("missing libraries: " + ", ".join(missing))
    return found


def _link_args(libs: list[Path]) -> list[str]:
    archives = [str(path) for path in libs]
    if sys.platform.startswith("linux"):
        return ["-Wl,--start-group", *archives, "-Wl,--end-group", "-lm", "-lpthread", "-ldl"]
    return [*archives, "-lm"]


def _cache_path(source: Path, libs: list[Path], flags: list[str]) -> Path:
    digest = hashlib.sha256()
    digest.update(source.read_bytes())
    header = source.parent / "probe_protocol.h"
    if header.is_file():
        stat = header.stat()
        digest.update(header.read_bytes())
        digest.update(str(stat.st_mtime_ns).encode("ascii"))
    for lib in libs:
        stat = lib.stat()
        digest.update(str(lib).encode("utf-8"))
        digest.update(str(stat.st_mtime_ns).encode("ascii"))
        digest.update(str(stat.st_size).encode("ascii"))
    digest.update("\0".join(flags).encode("utf-8"))
    cache = Path(tempfile.gettempdir()) / "fs-bld-cprobe"
    cache.mkdir(parents=True, exist_ok=True)
    return cache / f"{source.stem}-{digest.hexdigest()}"


def compile_adapter(
    source: Path,
    cbuild: Path | None,
    standalone: bool,
) -> tuple[Path | None, str]:
    if standalone or cbuild is None:
        directory = Path(tempfile.mkdtemp(prefix="cprobe-adapter-"))
        binary = directory / "adapter"
        proc = subprocess.run(
            ["cc", "-std=c17", "-Wall", "-Wextra", str(source), "-o", str(binary)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0 or not binary.is_file():
            return None, (proc.stderr or proc.stdout or "compile failed").strip()
        return binary, ""
    includes, defines, compiler = compile_flags(cbuild)
    try:
        libs = libs_for(source, cbuild)
    except FileNotFoundError as exc:
        return None, str(exc)
    flags = ["-std=c17", "-Wall", "-Wextra", "-Wpedantic", *defines]
    for include in includes:
        flags.extend(["-I", include])
    flags.extend(["-I", str(source.parent)])
    binary = _cache_path(source, libs, flags)
    if binary.is_file():
        return binary, ""
    command = [compiler, *flags, str(source), "-o", str(binary), *_link_args(libs)]
    proc = subprocess.run(command, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not binary.is_file():
        binary.unlink(missing_ok=True)
        detail = (proc.stderr or proc.stdout or "compile failed").strip()
        return None, detail
    return binary, ""


def encode_request(fn: str, args: list[object]) -> bytes:
    chunks = [fn.encode("utf-8") + b"\n", str(len(args)).encode("ascii") + b"\n"]
    for arg in args:
        if isinstance(arg, bool):
            chunks.append(b"b\n")
            chunks.append(b"1\n" if arg else b"0\n")
        elif isinstance(arg, int):
            chunks.append(b"i\n")
            chunks.append(str(arg).encode("ascii") + b"\n")
        elif isinstance(arg, str):
            raw = arg.encode("utf-8")
            if len(raw) > 4096:
                raise ValueError("string argument is longer than 4096 bytes")
            chunks.append(b"s\n")
            chunks.append(str(len(raw)).encode("ascii") + b"\n")
            chunks.append(raw + b"\n")
        else:
            raise ValueError(f"unsupported argument type: {type(arg).__name__}")
    return b"".join(chunks)


def _blank(fn: str, args: list[object], commit: str, status: str, signal: int | None, rc: int | None) -> dict[str, object]:
    return {
        "status": status,
        "signal": signal,
        "rc": rc,
        "fn": fn,
        "args": args,
        "result": None,
        "outputs": {},
        "c_commit": commit,
    }


def run_case(
    binary: Path,
    fn: str,
    args: list[object],
    timeout: float,
    commit: str,
) -> dict[str, object]:
    try:
        payload = encode_request(fn, args)
    except ValueError as exc:
        row = _blank(fn, args, commit, "crash", None, 1)
        row["result"] = str(exc)
        return row
    try:
        proc = subprocess.run(
            [str(binary)],
            input=payload,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _blank(fn, args, commit, "timeout", None, None)
    if proc.returncode < 0:
        return _blank(fn, args, commit, "crash", -proc.returncode, proc.returncode)
    if proc.returncode != 0:
        return _blank(fn, args, commit, "crash", None, proc.returncode)
    try:
        body = json.loads(proc.stdout.decode("utf-8"))
    except json.JSONDecodeError:
        return _blank(fn, args, commit, "crash", None, proc.returncode)
    if not isinstance(body, dict):
        return _blank(fn, args, commit, "crash", None, proc.returncode)
    outputs = body.get("outputs")
    if not isinstance(outputs, dict):
        outputs = {}
    return {
        "status": "ok",
        "signal": None,
        "rc": 0,
        "fn": fn,
        "args": args,
        "result": body.get("result"),
        "outputs": outputs,
        "c_commit": commit,
    }


def load_cases(args: argparse.Namespace) -> tuple[list[dict[str, object]], bool]:
    selected = sum(bool(item) for item in (args.cases, args.json_text is not None, args.stdin))
    if selected != 1:
        raise ValueError("pass exactly one of --cases, --json, or --stdin")
    if args.cases is not None:
        raw = args.cases.read_text(encoding="utf-8")
    elif args.json_text is not None:
        raw = args.json_text
    else:
        raw = sys.stdin.read()
    data = json.loads(raw)
    many = isinstance(data, list)
    rows = data if many else [data]
    cases: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("fn"), str):
            raise ValueError("each case needs a string fn")
        arg_list = row.get("args") if row.get("args") is not None else []
        if not isinstance(arg_list, list):
            raise ValueError(f"{row['fn']}: args must be an array")
        cases.append({"fn": row["fn"], "args": arg_list})
    return cases, many


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run corec and libebml2 probe cases")
    parser.add_argument("--list", action="store_true", help="list registered functions")
    parser.add_argument("--cases", type=Path, help="JSON file of cases")
    parser.add_argument("--json", dest="json_text", help="JSON cases as a string")
    parser.add_argument("--stdin", action="store_true", help="read JSON cases from stdin")
    parser.add_argument("--adapter", type=Path, help="compile and run a custom C adapter")
    parser.add_argument("--cbuild", type=Path, help="CMake build directory")
    parser.add_argument("--timeout", type=float, default=5, help="seconds per case")
    parser.add_argument("--out", type=Path, help="also write the JSON document here")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list:
        for name in ADAPTERS:
            print(name)
        return 0
    try:
        cases, many = load_cases(args)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return die(str(exc))
    if args.adapter is None:
        for case in cases:
            if case["fn"] not in ADAPTERS:
                return die(f"unknown function: {case['fn']}")
    cbuild = discover_cbuild(args.cbuild)
    commit = git_head(ROOT)
    binaries: dict[Path, Path] = {}
    cleanup: list[Path] = []
    sources: list[Path] = []
    if args.adapter is not None:
        sources.append(args.adapter)
    else:
        for case in cases:
            source = ADAPTERS[str(case["fn"])]
            if source not in sources:
                sources.append(source)
    try:
        for source in sources:
            if not source.is_file():
                return die(f"adapter not found: {source}")
            standalone = args.adapter is not None
            if not standalone and cbuild is None:
                return die("C build directory not found (pass --cbuild)")
            binary, detail = compile_adapter(source, cbuild, standalone)
            if binary is None:
                return die(detail or "compile failed", 1)
            binaries[source] = binary
            if standalone:
                cleanup.append(binary.parent)
        results = []
        for case in cases:
            source = args.adapter if args.adapter is not None else ADAPTERS[str(case["fn"])]
            fn = str(case["fn"])
            arg_list = case["args"]
            if not isinstance(arg_list, list):
                return die(f"{fn}: args must be an array")
            results.append(run_case(binaries[source], fn, arg_list, args.timeout, commit))
    finally:
        for directory in cleanup:
            shutil.rmtree(directory, ignore_errors=True)
    payload: object = results if many else (results[0] if results else [])
    text = json.dumps(payload)
    print(text)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
