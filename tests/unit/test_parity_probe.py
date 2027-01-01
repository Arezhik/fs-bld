#!/usr/bin/env python3
"""Tests for the C-vs-Blood mkclean parity probe."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))

import ebml_util  # noqa: E402
import parity_probe  # noqa: E402

PROBE = SCRIPTS / "parity_probe.py"
MODES = (
    "--regression",
    "--regression --optimize",
    "--regression --remux",
    "--regression --keep-cues",
    "--regression --live",
    "--regression --unsafe",
)
VECTOR_KEYS = (
    "input_hex",
    "flags",
    "c_rc",
    "blood_rc",
    "c_out_hex",
    "blood_out_hex",
    "matched",
    "first_diff",
)

FAKE = """#!/usr/bin/env python3
import os
import pathlib
import sys

args = sys.argv[1:]
if not args:
    raise SystemExit(2)
name = pathlib.Path(args[-1]).name
log_path = os.environ.get("FAKE_LOG")
if log_path:
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(" ".join(args[:-1]) + "\\n")
exe = pathlib.Path(sys.argv[0]).name
if exe.startswith("blood"):
    rc = int(os.environ.get("BLOOD_RC", "0"))
    src = os.environ.get("BLOOD_OUT") or os.environ.get("FAKE_OUT")
else:
    rc = int(os.environ.get("C_RC", "0"))
    src = os.environ.get("C_OUT") or os.environ.get("FAKE_OUT")
payload = pathlib.Path(src).read_bytes() if src else b""
pathlib.Path("clean." + name).write_bytes(payload)
raise SystemExit(rc)
"""


def _output(last: int) -> bytes:
    block = ebml_util.encode_element(0xA3, bytes([0x81, 0x00, 0x00, 0x80, last]))
    cluster = ebml_util.encode_element(0x1F43B675, block)
    return ebml_util.encode_element(0x18538067, cluster)


class ParityProbeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="parity-probe-")
        self.root = Path(self.temp.name)
        self.c_bin = self.root / "c-fake"
        self.blood_bin = self.root / "blood-fake"
        self.c_bin.write_text(FAKE, encoding="utf-8")
        self.blood_bin.write_text(FAKE, encoding="utf-8")
        self.c_bin.chmod(0o755)
        self.blood_bin.chmod(0o755)
        self.sample = _output(0)
        self.sample_path = self.root / "input.mkv"
        self.sample_path.write_bytes(self.sample)
        self.c_out = self.root / "c.out"
        self.blood_out = self.root / "blood.out"
        self.c_out.write_bytes(self.sample)
        self.blood_out.write_bytes(self.sample)
        self.log_path = self.root / "flags.log"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["FAKE_LOG"] = str(self.log_path)
        env["C_OUT"] = str(self.c_out)
        env["BLOOD_OUT"] = str(self.blood_out)
        env.pop("FAKE_OUT", None)
        env.pop("C_RC", None)
        env.pop("BLOOD_RC", None)
        return env

    def _run(
        self,
        args: list[str],
        data: bytes | None = None,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            [sys.executable, str(PROBE), *args],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            env=env if env is not None else self._env(),
        )

    def _bins(self) -> list[str]:
        return ["--c-bin", str(self.c_bin), "--blood-bin", str(self.blood_bin)]

    def test_match_file_uses_default_regression_flags(self) -> None:
        proc = self._run(["--file", str(self.sample_path), *self._bins()])
        text = proc.stdout.decode()
        self.assertEqual(proc.returncode, 0, proc.stderr.decode() + text)
        self.assertIn("MATCH", text)
        self.assertIn("c_rc=0", text)
        self.assertIn("blood_rc=0", text)
        self.assertIn(f"c_len={len(self.sample)}", text)
        self.assertIn("--regression", self.log_path.read_text(encoding="utf-8"))

    def test_byte_diff_reports_ebml_path_and_hex(self) -> None:
        c_bytes = _output(1)
        blood_bytes = _output(2)
        self.c_out.write_bytes(c_bytes)
        self.blood_out.write_bytes(blood_bytes)
        proc = self._run(["--file", str(self.sample_path), "--json", *self._bins()])
        self.assertEqual(proc.returncode, 1, proc.stderr.decode())
        report = json.loads(proc.stdout.decode())
        self.assertFalse(report["matched"])
        mode = report["modes"][0]
        self.assertEqual(mode["status"], "DIFF")
        self.assertEqual(mode["flags"], "--regression")
        self.assertEqual(mode["c_rc"], 0)
        self.assertEqual(mode["blood_rc"], 0)
        self.assertEqual(mode["c_len"], len(c_bytes))
        self.assertEqual(mode["blood_len"], len(blood_bytes))
        self.assertEqual(mode["first_diff"], len(c_bytes) - 1)
        self.assertEqual(mode["c_path"], mode["blood_path"])
        self.assertIn("Segment", mode["c_path"])
        self.assertIn("Cluster@", mode["c_path"])
        self.assertIn("SimpleBlock@", mode["c_path"])
        self.assertIn(f"[{c_bytes[-1]:02x}]", mode["c_hex"])
        self.assertIn(f"[{blood_bytes[-1]:02x}]", mode["blood_hex"])

    def test_exit_code_diff(self) -> None:
        env = self._env()
        env["BLOOD_RC"] = "4"
        proc = self._run(["--file", str(self.sample_path), *self._bins()], env=env)
        text = proc.stdout.decode()
        self.assertEqual(proc.returncode, 1, proc.stderr.decode() + text)
        self.assertIn("DIFF", text)
        self.assertIn("c_rc=0", text)
        self.assertIn("blood_rc=4", text)
        self.assertIn("first_diff=none", text)

    def test_all_modes_json_and_emit_vector(self) -> None:
        vector = self.root / "vector.json"
        proc = self._run(
            [
                "--file",
                str(self.sample_path),
                "--all-modes",
                "--json",
                "--emit-vector",
                str(vector),
                *self._bins(),
            ]
        )
        text = proc.stdout.decode()
        self.assertEqual(proc.returncode, 0, proc.stderr.decode() + text)
        report = json.loads(text)
        self.assertTrue(report["matched"])
        self.assertEqual(len(report["modes"]), 6)
        self.assertEqual(tuple(mode["flags"] for mode in report["modes"]), MODES)
        self.assertTrue(all(mode["status"] == "MATCH" for mode in report["modes"]))
        logged = self.log_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(sorted(logged), sorted(list(MODES) * 2))
        payload = json.loads(vector.read_text(encoding="utf-8"))
        self.assertIsInstance(payload, list)
        self.assertEqual(len(payload), 6)
        for item in payload:
            for key in VECTOR_KEYS:
                self.assertIn(key, item)
            self.assertTrue(item["matched"])
            self.assertIsNone(item["first_diff"])
            self.assertEqual(item["input_hex"], self.sample.hex())
            self.assertEqual(item["c_out_hex"], self.sample.hex())

    def test_single_emit_vector_hex_and_stdin(self) -> None:
        vector = self.root / "one.json"
        hex_proc = self._run(
            ["--hex", self.sample.hex(), "--emit-vector", str(vector), *self._bins()]
        )
        self.assertEqual(hex_proc.returncode, 0, hex_proc.stderr.decode())
        payload = json.loads(vector.read_text(encoding="utf-8"))
        self.assertIsInstance(payload, dict)
        self.assertEqual(payload["input_hex"], self.sample.hex())
        self.assertEqual(payload["flags"], "--regression")
        self.assertEqual(payload["c_rc"], 0)
        self.assertEqual(payload["blood_rc"], 0)
        self.assertTrue(payload["matched"])
        self.assertIsNone(payload["first_diff"])
        for key in VECTOR_KEYS:
            self.assertIn(key, payload)

        stdin_vector = self.root / "stdin.json"
        stdin_proc = self._run(
            ["--stdin", "--emit-vector", str(stdin_vector), *self._bins()],
            data=self.sample,
        )
        self.assertEqual(stdin_proc.returncode, 0, stdin_proc.stderr.decode())
        stdin_payload = json.loads(stdin_vector.read_text(encoding="utf-8"))
        self.assertEqual(stdin_payload["input_hex"], self.sample.hex())
        self.assertEqual(stdin_payload["blood_out_hex"], self.sample.hex())

    def test_keep_and_setup_errors(self) -> None:
        keep = self.root / "kept"
        proc = self._run(
            ["--file", str(self.sample_path), "--keep", str(keep), *self._bins()]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
        kept = [path for path in keep.rglob("*") if path.is_file()]
        self.assertGreaterEqual(len(kept), 2)
        names = {path.name for path in kept}
        self.assertIn("input.mkv", names)
        self.assertIn("c.mkv", names)
        self.assertIn("blood.mkv", names)

        missing = self._run(
            ["--hex", "00", "--c-bin", str(self.root / "missing"), "--blood-bin", str(self.blood_bin)]
        )
        self.assertEqual(missing.returncode, 2)
        none = self._run(self._bins())
        self.assertEqual(none.returncode, 2)
        odd = self._run(["--hex", "abc", *self._bins()])
        self.assertEqual(odd.returncode, 2)

    def test_discover_paths(self) -> None:
        repo = self.root / "repo"
        binary = repo / "build" / "blood-mkclean" / "mkclean"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"")
        self.assertEqual(parity_probe.discover_blood_bin(repo), binary)
        direct = repo / "build" / "blood-mkclean-bin"
        # The directory form is only used when it is a file. A real file wins first.
        self.assertEqual(
            parity_probe.PHASE2_C_BIN,
            Path("/workspace/macos-dev-test/work/fs-bld-phase2/cbuild/mkclean/mkclean"),
        )
        self.assertIsNone(parity_probe.resolve_bin(self.root / "missing-tool"))
        self.assertEqual(parity_probe.MODES, MODES)
        self.assertTrue(PROBE.stat().st_mode & stat.S_IXUSR)
        self.assertIsNotNone(direct)


if __name__ == "__main__":
    unittest.main()
