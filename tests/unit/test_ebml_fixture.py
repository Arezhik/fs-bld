#!/usr/bin/env python3
"""Tests for the shared EBML helpers and the fixture builder."""

from __future__ import annotations

import json
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))

import ebml_fixture  # noqa: E402
import ebml_util  # noqa: E402

FIXTURE = SCRIPTS / "ebml_fixture.py"
PROBE = SCRIPTS / "parity_probe.py"

MASTERS = {
    0x1A45DFA3: "EBML",
    0x18538067: "Segment",
    0x114D9B74: "SeekHead",
    0x1549A966: "Info",
    0x1654AE6B: "Tracks",
    0xAE: "TrackEntry",
    0x1F43B675: "Cluster",
    0x1C53BB6B: "Cues",
    0xBB: "CuePoint",
    0x1043A770: "Chapters",
    0x1254C367: "Tags",
}


def _run(args: list[str], data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, str(FIXTURE), *args],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def _has(elements: list[ebml_util.Element], pred) -> bool:
    for element in elements:
        if pred(element) or _has(element.children, pred):
            return True
    return False


class EbmlUtilTest(unittest.TestCase):
    def test_size_roundtrip_and_reserved_all_ones(self) -> None:
        for value in (0, 1, 126, 127, 128, 16382, 16383, 1000000):
            raw = ebml_util.encode_size(value)
            decoded = ebml_util.decode_vint(raw)
            self.assertFalse(decoded.unknown)
            self.assertEqual(decoded.value, value)
            self.assertEqual(decoded.width, len(raw))
        self.assertEqual(ebml_util.encode_size(0), bytes.fromhex("80"))
        self.assertEqual(ebml_util.encode_size(126), bytes.fromhex("fe"))
        self.assertEqual(ebml_util.encode_size(127), bytes.fromhex("407f"))
        self.assertEqual(ebml_util.encode_size(16383), bytes.fromhex("203fff"))

    def test_unknown_sizes(self) -> None:
        expected = {
            1: "ff",
            2: "7fff",
            8: "01ffffffffffffff",
        }
        for width, hex_text in expected.items():
            raw = ebml_util.encode_unknown_size(width)
            self.assertEqual(raw, bytes.fromhex(hex_text))
            decoded = ebml_util.decode_vint(raw)
            self.assertTrue(decoded.unknown)
            self.assertIsNone(decoded.value)
            self.assertEqual(decoded.width, width)

    def test_element_ids_roundtrip(self) -> None:
        for ident in list(MASTERS) + [0xA3, 0xEC, 0x4282]:
            raw = ebml_util.encode_id(ident)
            got, width = ebml_util.decode_id(raw)
            self.assertEqual(got, ident)
            self.assertEqual(width, len(raw))

    def test_masters_are_walked(self) -> None:
        void = ebml_util.encode_element(0xEC, b"\x00")
        for ident, name in MASTERS.items():
            data = ebml_util.encode_element(ident, void)
            tree = ebml_util.parse(data)
            self.assertEqual(len(tree), 1)
            self.assertEqual(tree[0].name, name)
            self.assertEqual(tree[0].id, ident)
            self.assertEqual(len(tree[0].children), 1)
            self.assertEqual(tree[0].children[0].id, 0xEC)
            self.assertEqual(tree[0].children[0].name, "Void")
            self.assertEqual(tree[0].children[0].payload, b"\x00")

    def test_unknown_size_cluster_stops_before_the_next_cluster(self) -> None:
        block = ebml_util.encode_element(0xA3, bytes.fromhex("81000080"))
        first = bytes.fromhex("1f43b675ff") + block
        second = ebml_util.encode_element(0x1F43B675, block)
        segment = bytes.fromhex("18538067ff") + first + second
        tree = ebml_util.parse(segment)
        self.assertEqual(len(tree), 1)
        self.assertEqual(tree[0].name, "Segment")
        self.assertTrue(tree[0].unknown_size)
        clusters = tree[0].children
        self.assertEqual(len(clusters), 2)
        self.assertTrue(clusters[0].unknown_size)
        self.assertFalse(clusters[1].unknown_size)
        self.assertEqual(clusters[0].children[0].name, "SimpleBlock")
        self.assertEqual(clusters[1].children[0].name, "SimpleBlock")

    def test_truncated_and_malformed_do_not_raise(self) -> None:
        short_id = ebml_util.parse(bytes.fromhex("1a45"))
        self.assertEqual(len(short_id), 1)
        self.assertTrue(short_id[0].truncated)
        self.assertEqual(short_id[0].offset, 0)
        # Void declares 10 payload bytes and only two are present.
        short_payload = ebml_util.parse(bytes.fromhex("ec8a0102"))
        self.assertEqual(short_payload[0].id, 0xEC)
        self.assertTrue(short_payload[0].truncated)
        self.assertEqual(short_payload[0].size, 10)
        malformed = ebml_util.parse(b"\x00\x01")
        self.assertTrue(malformed[0].malformed)
        self.assertEqual(ebml_util.parse(b""), [])
        with self.assertRaises(ebml_util.EbmlError):
            ebml_util.decode_vint(b"")

    def test_element_path_matches_the_documented_example(self) -> None:
        gap = ebml_util.encode_element(0xEC, b"\x00" * 280)
        self.assertEqual(len(gap), 0x120 - 5)
        inner = ebml_util.encode_element(0xEC, b"\x00" * 13)
        self.assertEqual(len(inner), 15)
        block = ebml_util.encode_element(0xA3, bytes.fromhex("8100008011"))
        cluster = ebml_util.encode_element(0x1F43B675, inner + block)
        data = bytes.fromhex("18538067ff") + gap + cluster
        self.assertEqual(data[0x120:0x124], bytes.fromhex("1f43b675"))
        self.assertEqual(data[0x134], 0xA3)
        path = ebml_util.element_path(data, 0x136)
        self.assertEqual(path, "Segment > Cluster@0x120 > SimpleBlock@0x134")
        self.assertEqual(ebml_util.element_path(data, 0), "Segment")
        self.assertEqual(ebml_util.element_path(data, len(data)), "EOF")
        window = ebml_util.hex_context(data, 0x134, radius=1)
        self.assertIn("[a3]", window)

    def test_nested_string_and_uint_payloads(self) -> None:
        spec = [
            {
                "id": "0x1A45DFA3",
                "children": [
                    {"id": "0x4282", "str": "matroska"},
                    {"id": "0x4286", "uint": 1},
                    {"id": "0xEC", "bytes": [1, 2, 3]},
                    {"id": "0xA3", "hex": "81 00"},
                ],
            }
        ]
        data = ebml_fixture.build_spec(spec)
        tree = ebml_util.parse(data)
        by_id = {child.id: child for child in tree[0].children}
        self.assertEqual(tree[0].name, "EBML")
        self.assertEqual(by_id[0x4282].payload, b"matroska")
        self.assertEqual(by_id[0x4286].payload, ebml_util.encode_uint(1))
        self.assertEqual(by_id[0xEC].payload, bytes([1, 2, 3]))
        self.assertEqual(by_id[0xA3].payload, bytes.fromhex("8100"))


class EbmlFixtureTest(unittest.TestCase):
    def test_truncate_and_unknown_size_spec(self) -> None:
        spec = {
            "truncate_bytes": 2,
            "elements": [{"id": "0xEC", "hex": "0000"}],
        }
        data = ebml_fixture.build_spec(spec)
        self.assertEqual(len(data), 2)
        line = ebml_fixture.format_walk(data).splitlines()[0]
        self.assertEqual(line, "0 EC Void 2 truncated")
        unknown = ebml_fixture.build_spec(
            [{"id": "0x1F43B675", "unknown_size": True, "children": []}]
        )
        self.assertEqual(
            ebml_fixture.format_walk(unknown).splitlines()[0],
            "0 1F43B675 Cluster unknown",
        )
        nested = ebml_fixture.build_spec(
            [{"id": "0x18538067", "children": [{"id": "0xEC", "hex": "00"}]}]
        )
        lines = ebml_fixture.format_walk(nested).splitlines()
        self.assertTrue(lines[0].startswith("0 18538067 Segment "))
        self.assertEqual(lines[1], "  5 EC Void 1")

    def test_presets(self) -> None:
        minimal = ebml_fixture.preset_bytes("minimal")
        self.assertIn(b"matroska", minimal)
        tree = ebml_util.parse(minimal)
        names = [element.name for element in tree]
        self.assertIn("EBML", names)
        self.assertIn("Segment", names)
        self.assertTrue(_has(tree, lambda element: element.name == "Cluster"))
        self.assertFalse(_has(tree, lambda element: element.truncated))

        unknown = ebml_fixture.preset_bytes("unknown-size-cluster")
        unknown_tree = ebml_util.parse(unknown)
        self.assertTrue(
            _has(
                unknown_tree,
                lambda element: element.name == "Cluster" and element.unknown_size,
            )
        )
        self.assertIn(bytes.fromhex("1f43b675ff"), unknown)

        truncated = ebml_fixture.preset_bytes("truncated-cluster")
        truncated_tree = ebml_util.parse(truncated)
        self.assertTrue(_has(truncated_tree, lambda element: element.truncated))
        self.assertLess(len(truncated), len(minimal))
        with self.assertRaises(ValueError):
            ebml_fixture.preset_bytes("not-a-preset")

    def test_cli_build_preset_and_walk(self) -> None:
        spec = json.dumps([{"id": "0x4282", "str": "matroska"}])
        with tempfile.TemporaryDirectory(prefix="ebml-fixture-") as temp:
            root = Path(temp)
            spec_path = root / "spec.json"
            spec_path.write_text(spec, encoding="utf-8")
            out = root / "out.mkv"
            built = _run(["build", "--spec", str(spec_path), "--out", str(out)])
            self.assertEqual(built.returncode, 0, built.stderr.decode())
            self.assertTrue(out.read_bytes().startswith(bytes.fromhex("4282")))
            walked = _run(["walk", str(out)])
            self.assertEqual(walked.returncode, 0, walked.stderr.decode())
            self.assertEqual(walked.stdout.decode().splitlines()[0], "0 4282 DocType 8")
        hex_out = _run(["build", "--spec", "-", "--hex"], spec.encode("utf-8"))
        self.assertEqual(hex_out.returncode, 0, hex_out.stderr.decode())
        self.assertIn(b"matroska", bytes.fromhex(hex_out.stdout.decode()))
        preset = _run(["preset", "minimal", "--hex"])
        self.assertEqual(preset.returncode, 0, preset.stderr.decode())
        self.assertIn(b"matroska", bytes.fromhex(preset.stdout.decode()))
        missing = _run(["preset", "not-a-preset", "--hex"])
        self.assertEqual(missing.returncode, 2)
        absent = _run(["walk", str(REPO / "no-such-fixture.mkv")])
        self.assertEqual(absent.returncode, 2)

    def test_scripts_are_executable(self) -> None:
        for path in (FIXTURE, PROBE):
            mode = path.stat().st_mode
            self.assertTrue(mode & stat.S_IXUSR, msg=f"{path} is not executable")


if __name__ == "__main__":
    unittest.main()
