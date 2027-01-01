#!/usr/bin/env python3
"""Build and walk small EBML and Matroska fixtures for parity tests."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import ebml_util

PRESETS = ("minimal", "unknown-size-cluster", "truncated-cluster")


def _parse_id(value: object) -> int:
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text.lower().startswith("0x"):
        return int(text, 16)
    return int(text, 16)


def _node_bytes(spec: dict[str, object]) -> bytes:
    unknown = bool(spec.get("unknown_size"))
    if "children" in spec:
        children = spec["children"]
        if not isinstance(children, list):
            raise ValueError("children must be a list")
        payload = b"".join(_node_bytes(child) for child in children)
    elif "str" in spec:
        payload = str(spec["str"]).encode("utf-8")
    elif "uint" in spec:
        payload = ebml_util.encode_uint(int(spec["uint"]))  # type: ignore[arg-type]
    elif "bytes" in spec:
        raw = spec["bytes"]
        if not isinstance(raw, list):
            raise ValueError("bytes must be a list of integers")
        payload = bytes(int(item) & 0xFF for item in raw)
    elif "hex" in spec:
        payload = bytes.fromhex("".join(str(spec["hex"]).split()))
    else:
        payload = b""
    return ebml_util.encode_element(_parse_id(spec["id"]), payload, unknown_size=unknown)


def build_spec(spec: object) -> bytes:
    """Encode a JSON-like element list. A dict may set `truncate_bytes`."""
    truncate = None
    if isinstance(spec, dict) and "elements" in spec:
        truncate = spec.get("truncate_bytes")
        nodes = spec["elements"]
    elif isinstance(spec, dict) and "id" in spec:
        truncate = spec.get("truncate_bytes")
        nodes = [spec]
    elif isinstance(spec, list):
        nodes = spec
    else:
        raise ValueError("spec must be an element list or an object")
    if not isinstance(nodes, list):
        raise ValueError("elements must be a list")
    data = b"".join(_node_bytes(node) for node in nodes)
    if truncate is not None:
        data = data[: int(truncate)]
    return data


def format_walk(data: bytes) -> str:
    """Render `offset id name size` lines. Children are indented two spaces."""
    lines: list[str] = []

    def walk(elements: list[ebml_util.Element], depth: int) -> None:
        for element in elements:
            if element.unknown_size:
                size = "unknown"
            elif element.size is None:
                size = "0"
            else:
                size = str(element.size)
            flag = ""
            if element.truncated:
                flag = " truncated"
            elif element.malformed:
                flag = " malformed"
            ident = f"{element.id:X}" if element.id else "0"
            indent = "  " * depth
            lines.append(f"{indent}{element.offset} {ident} {element.name} {size}{flag}")
            walk(element.children, depth + 1)

    walk(ebml_util.parse(data), 0)
    if not lines:
        return ""
    return "\n".join(lines) + "\n"


def _ebml_head() -> dict[str, object]:
    return {
        "id": "0x1A45DFA3",
        "children": [
            {"id": "0x4286", "uint": 1},
            {"id": "0x4287", "uint": 1},
            {"id": "0x42F7", "uint": 4},
            {"id": "0x42F2", "uint": 8},
            {"id": "0x4282", "str": "matroska"},
            {"id": "0x4285", "uint": 4},
            {"id": "0x4281", "uint": 2},
        ],
    }


def _segment(*, unknown_cluster: bool, big_block: bool) -> dict[str, object]:
    block = "00" * 64 if big_block else "81000080"
    return {
        "id": "0x18538067",
        "children": [
            {
                "id": "0x1549A966",
                "children": [{"id": "0x2AD7B1", "uint": 1000000}],
            },
            {
                "id": "0x1654AE6B",
                "children": [
                    {
                        "id": "0xAE",
                        "children": [
                            {"id": "0xD7", "uint": 1},
                            {"id": "0x73C5", "uint": 1},
                            {"id": "0x83", "uint": 1},
                            {"id": "0x86", "str": "V_UNCOMPRESSED"},
                        ],
                    }
                ],
            },
            {
                "id": "0x1F43B675",
                "unknown_size": unknown_cluster,
                "children": [
                    {"id": "0xE7", "uint": 0},
                    {"id": "0xA3", "hex": block},
                ],
            },
        ],
    }


def _find_cluster(elements: list[ebml_util.Element]) -> ebml_util.Element | None:
    for element in elements:
        if element.id == 0x1F43B675:
            return element
        found = _find_cluster(element.children)
        if found is not None:
            return found
    return None


def preset_bytes(name: str) -> bytes:
    if name == "minimal":
        return build_spec([_ebml_head(), _segment(unknown_cluster=False, big_block=False)])
    if name == "unknown-size-cluster":
        return build_spec([_ebml_head(), _segment(unknown_cluster=True, big_block=False)])
    if name == "truncated-cluster":
        full = build_spec([_ebml_head(), _segment(unknown_cluster=False, big_block=True)])
        cluster = _find_cluster(ebml_util.parse(full))
        if cluster is None:
            return full[:1]
        cut = min(len(full) - 1, cluster.data_offset + 4)
        return full[: max(cut, 1)]
    raise ValueError(f"unknown preset: {name}")


def _read_spec(spec: str) -> object:
    if spec == "-":
        text = sys.stdin.read()
    else:
        path = Path(spec)
        if not path.is_file():
            raise FileNotFoundError(spec)
        text = path.read_text(encoding="utf-8")
    return json.loads(text)


def _emit(data: bytes, out: str | None, as_hex: bool) -> int:
    if out is None and not as_hex:
        print("error: pass --out or --hex", file=sys.stderr)
        return 2
    if out is not None:
        path = Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if as_hex:
        print(data.hex())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build and walk EBML fixtures")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="encode a JSON element spec")
    build.add_argument("--spec", required=True, help="JSON file, or - for stdin")
    build.add_argument("--out", help="write the fixture here")
    build.add_argument("--hex", action="store_true", help="print lowercase hex")
    preset = sub.add_parser("preset", help="emit a named fixture")
    preset.add_argument("name", choices=None)
    preset.add_argument("--out", help="write the fixture here")
    preset.add_argument("--hex", action="store_true", help="print lowercase hex")
    walk = sub.add_parser("walk", help="print the element tree")
    walk.add_argument("file")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)
    try:
        if args.command == "build":
            data = build_spec(_read_spec(args.spec))
            return _emit(data, args.out, args.hex)
        if args.command == "preset":
            data = preset_bytes(args.name)
            return _emit(data, args.out, args.hex)
        path = Path(args.file)
        if not path.is_file():
            print(f"error: file not found: {path}", file=sys.stderr)
            return 2
        sys.stdout.write(format_walk(path.read_bytes()))
        return 0
    except FileNotFoundError as exc:
        print(f"error: spec not found: {exc}", file=sys.stderr)
        return 2
    except (json.JSONDecodeError, ValueError, KeyError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
