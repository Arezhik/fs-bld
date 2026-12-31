#!/usr/bin/env python3
"""Peak RSS of mkclean stays bounded as the input grows.

Stage 5a (#69): default / --keep-cues / --unsafe / --live stream cluster
payloads. Stage 5b: --optimize and --remux do too. This test builds two
Matroska files at runtime (nothing is committed) and compares Maximum resident
set size. The in-memory remux grows with the file; the streaming remux does not.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "blood-mkclean" / "app"
PIPELINE = REPO / "blood-mkclean" / "pipeline.blood"
TIME = Path("/usr/bin/time")


def ebml_size(n: int) -> bytes:
    if n < 0:
        raise ValueError("negative size")
    if n < 127:
        return bytes([0x80 | n])
    if n < 16383:
        return (0x4000 | n).to_bytes(2, "big")
    if n < 2097151:
        return (0x200000 | n).to_bytes(3, "big")
    if n < 268435455:
        return (0x10000000 | n).to_bytes(4, "big")
    if n < 34359738367:
        return (0x0800000000 | n).to_bytes(5, "big")
    raise ValueError("size does not fit in 5 bytes")


def element(element_id: bytes, payload: bytes) -> bytes:
    return element_id + ebml_size(len(payload)) + payload


def uint_payload(value: int) -> bytes:
    if value < 0:
        raise ValueError("negative uint")
    if value == 0:
        return b"\x00"
    width = (value.bit_length() + 7) // 8
    return value.to_bytes(width, "big")


def cluster(timestamp: int, frame: bytes) -> bytes:
    stamp = element(bytes.fromhex("e7"), uint_payload(timestamp))
    block_payload = bytes([0x81, 0x00, 0x00, 0x80]) + frame
    block = element(bytes.fromhex("a3"), block_payload)
    return element(bytes.fromhex("1f43b675"), stamp + block)


def make_mkv(payload: int) -> bytes:
    """Two clusters so cue generation runs. Payloads are the frame bytes."""
    first = payload // 2
    second = payload - first
    info = element(
        bytes.fromhex("1549a966"),
        bytes.fromhex("2ad7b1830f42404d80844c6176665741844c617666"),
    )
    tracks = element(
        bytes.fromhex("1654ae6b"),
        bytes.fromhex("ae92d7810173c581018381028686415f4f505553"),
    )
    body = info + tracks + cluster(0, b"\x11" * first) + cluster(2000, b"\x22" * second)
    segment = element(bytes.fromhex("18538067"), body)
    head = element(
        bytes.fromhex("1a45dfa3"),
        bytes.fromhex("4282886d6174726f736b614287810242858102"),
    )
    return head + segment


def ensure_app() -> None:
    if not APP.exists() or PIPELINE.stat().st_mtime > APP.stat().st_mtime:
        subprocess.run(["blood", "build"], cwd=REPO / "blood-mkclean", check=True)


def peak_rss_kb(src: Path, dst: Path, extra: list[str] | None = None) -> tuple[int, int]:
    """Return (exit code, maximum resident set size in KiB)."""
    cmd = [
        str(TIME),
        "-v",
        str(APP),
        "--regression",
        "--quiet",
        "--read-buffer",
        "64",
        "--write-buffer",
        "64",
    ]
    if extra:
        cmd.extend(extra)
    cmd.extend([str(src), str(dst)])
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    text = proc.stderr.decode("utf-8", "replace")
    rss = None
    for line in text.splitlines():
        if "Maximum resident set size" in line:
            rss = int(line.rsplit(":", 1)[1].strip())
    if rss is None:
        raise AssertionError("time -v did not report RSS\n" + text[-1500:])
    return proc.returncode, rss


class StreamingRssTest(unittest.TestCase):
    def _assert_bounded(self, extra: list[str] | None) -> None:
        if not sys.platform.startswith("linux"):
            self.skipTest("peak RSS is measured with GNU time on Linux")
        if not TIME.is_file():
            self.skipTest("/usr/bin/time is not installed")
        ensure_app()
        small = 8 * 1024 * 1024
        big = 24 * 1024 * 1024
        with tempfile.TemporaryDirectory(prefix="mkclean-rss-") as tmp:
            root = Path(tmp)
            small_in = root / "small.mkv"
            big_in = root / "big.mkv"
            small_out = root / "small-out.mkv"
            big_out = root / "big-out.mkv"
            small_in.write_bytes(make_mkv(small))
            big_in.write_bytes(make_mkv(big))
            code_small, rss_small = peak_rss_kb(small_in, small_out, extra)
            code_big, rss_big = peak_rss_kb(big_in, big_out, extra)
            self.assertEqual(code_small, 0, extra)
            self.assertEqual(code_big, 0, extra)
            self.assertTrue(small_out.is_file())
            self.assertTrue(big_out.is_file())
            file_delta_kb = (big_in.stat().st_size - small_in.stat().st_size) / 1024
            rss_delta = rss_big - rss_small
            # A streaming remux copies one buffer at a time. Holding both files
            # in RAM grows by about two to three times the extra payload.
            self.assertLess(
                rss_delta,
                0.75 * file_delta_kb,
                f"rss {rss_small} -> {rss_big} KiB (delta {rss_delta}) "
                f"for a {file_delta_kb:.0f} KiB file increase flags={extra}",
            )

    def test_rss_growth_stays_below_file_growth(self) -> None:
        self._assert_bounded(None)

    def test_optimize_rss_growth_stays_below_file_growth(self) -> None:
        self._assert_bounded(["--optimize"])

    def test_remux_rss_growth_stays_below_file_growth(self) -> None:
        self._assert_bounded(["--remux"])


if __name__ == "__main__":
    unittest.main()
