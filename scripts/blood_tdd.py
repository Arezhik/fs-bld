#!/usr/bin/env python3
"""Scaffold Blood 0.0.27 tests from probe vectors and record red/green runs.

Generated tests use `test "test_<name>_<i>"` and never a `needs` clause.
Blood 0.0.27 rejects `#[test]` and rejects `needs` on a test.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def die(message: str, code: int = 2) -> int:
    print(f"blood_tdd.py: {message}", file=sys.stderr)
    return code


def git_head() -> str:
    proc = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def slug_name(name: str) -> str:
    chars: list[str] = []
    for char in name.lower():
        if char.isascii() and char.isalnum():
            chars.append(char)
        else:
            chars.append("_")
    text = "".join(chars).strip("_")
    while "__" in text:
        text = text.replace("__", "_")
    return text or "case"


def _comment(text: str) -> str:
    flat = text.replace("\r", " ").replace("\n", " ")
    return f"    // {flat}"


def _int_type(value: int) -> str:
    if -2147483648 <= value <= 2147483647:
        return "i32"
    return "i64"


def _expect_block(type_name: str, expect: str, got: str) -> list[str]:
    return [
        f"    let got: {type_name} = {got}",
        f"    let expect: {type_name} = {expect}",
        "    assert got == expect",
    ]


def _result_lines(result: object) -> list[str]:
    if isinstance(result, bool):
        expect = "true" if result else "false"
        got = "false" if result else "true"
        return _expect_block("bool", expect, got)
    if isinstance(result, int) and not isinstance(result, bool):
        type_name = _int_type(result)
        got = "1" if result == 0 else "0"
        return _expect_block(type_name, str(result), got)
    if isinstance(result, str):
        got = '"x"' if result == "" else '""'
        return _expect_block("str", json.dumps(result), got)
    return ["    assert false"]


def _c_probe_test(name: str, index: int, row: dict[str, object]) -> str:
    fn = str(row.get("fn") or "")
    args = row.get("args") if isinstance(row.get("args"), list) else []
    lines = [
        f'test "test_{name}_{index}" {{',
        _comment(f"fn: {fn}"),
        _comment("args: " + json.dumps(args)),
    ]
    if "result" in row:
        lines.append(_comment("result: " + json.dumps(row.get("result"))))
        lines.extend(_result_lines(row.get("result")))
    else:
        lines.append("    assert false")
    lines.append("}")
    return "\n".join(lines)


def _parity_test(name: str, index: int, row: dict[str, object]) -> str:
    c_rc = row.get("c_rc")
    rc_value = c_rc if isinstance(c_rc, int) and not isinstance(c_rc, bool) else 0
    got = "0" if rc_value == -1 else "-1"
    lines = [
        f'test "test_{name}_{index}" {{',
        _comment("input_hex: " + str(row.get("input_hex") or "")),
        _comment("flags: " + str(row.get("flags") or "")),
        _comment("c_rc: " + str(rc_value)),
        _comment("c_out_hex: " + str(row.get("c_out_hex") or "")),
    ]
    lines.extend(_expect_block(_int_type(rc_value), str(rc_value), got))
    lines.append("}")
    return "\n".join(lines)


def render_tests(rows: list[dict[str, object]], name: str | None) -> str:
    blocks: list[str] = []
    for index, row in enumerate(rows):
        if "fn" in row and "args" in row:
            label = slug_name(name or str(row.get("fn") or "case"))
            blocks.append(_c_probe_test(label, index, row))
        elif "input_hex" in row or "c_rc" in row or "c_out_hex" in row:
            label = slug_name(name or "parity")
            blocks.append(_parity_test(label, index, row))
        else:
            label = slug_name(name or "case")
            blocks.append(
                "\n".join(
                    [
                        f'test "test_{label}_{index}" {{',
                        _comment("unrecognized vector"),
                        "    assert false",
                        "}",
                    ]
                )
            )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def load_vectors(path: Path) -> list[dict[str, object]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data if isinstance(data, list) else [data]
    parsed: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("each vector must be a JSON object")
        parsed.append(row)
    return parsed


def cmd_scaffold(args: argparse.Namespace) -> int:
    try:
        rows = load_vectors(args.vectors)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return die(str(exc))
    text = render_tests(rows, args.name)
    if args.out is not None:
        args.out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


def _command(remainder: list[str]) -> list[str]:
    command = list(remainder)
    if command and command[0] == "--":
        command = command[1:]
    return command


def cmd_record(args: argparse.Namespace) -> int:
    command = _command(args.command)
    if not command:
        return die("record needs a command after --")
    proc = subprocess.run(command, check=False)
    passed = proc.returncode == 0
    entry = {
        "phase": args.phase,
        "test": args.test,
        "exit_code": proc.returncode,
        "pass": passed,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "commit": git_head(),
        "cmd": command,
    }
    args.log.parent.mkdir(parents=True, exist_ok=True)
    with args.log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")
    if args.phase == "red":
        print("TDD_RED: FAIL (expected)" if not passed else "TDD_RED: PASS (unexpected)")
    else:
        print("TDD_GREEN: PASS" if passed else "TDD_GREEN: FAIL")
    return 0


def _classify(events: list[dict[str, object]]) -> str:
    red_at = None
    green_at = None
    for index, event in enumerate(events):
        phase = event.get("phase")
        ok = bool(event.get("pass"))
        if red_at is None and phase == "red" and not ok:
            red_at = index
        if green_at is None and phase == "green" and ok:
            green_at = index
    if red_at is not None and green_at is not None and red_at < green_at:
        return "red-before-green"
    if green_at is not None and red_at is None:
        return "missing-red"
    if red_at is not None and green_at is None:
        return "awaiting-green"
    return "incomplete"


def cmd_status(args: argparse.Namespace) -> int:
    try:
        text = args.log.read_text(encoding="utf-8")
    except OSError as exc:
        return die(str(exc))
    grouped: dict[str, list[dict[str, object]]] = {}
    order: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            return die(f"bad log line: {exc}")
        if not isinstance(row, dict):
            return die("log entries must be JSON objects")
        name = str(row.get("test") or "")
        if name not in grouped:
            grouped[name] = []
            order.append(name)
        grouped[name].append(row)
    for name in order:
        print(f"{name}: {_classify(grouped[name])}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Blood TDD scaffold and red/green log")
    sub = parser.add_subparsers(dest="command_name", required=True)
    scaffold = sub.add_parser("scaffold", help="emit Blood 0.0.27 tests")
    scaffold.add_argument("--vectors", type=Path, required=True)
    scaffold.add_argument("--name", default=None)
    scaffold.add_argument("--out", type=Path)
    record = sub.add_parser("record", help="run a command and append a JSONL row")
    record.add_argument("--phase", required=True, choices=("red", "green"))
    record.add_argument("--test", required=True)
    record.add_argument("--log", type=Path, required=True)
    record.add_argument("command", nargs=argparse.REMAINDER)
    status = sub.add_parser("status", help="summarize a JSONL log")
    status.add_argument("--log", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command_name == "scaffold":
        return cmd_scaffold(args)
    if args.command_name == "record":
        return cmd_record(args)
    if args.command_name == "status":
        return cmd_status(args)
    return die("unknown command")


if __name__ == "__main__":
    sys.exit(main())
