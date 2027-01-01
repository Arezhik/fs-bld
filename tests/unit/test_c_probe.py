#!/usr/bin/env python3
"""CLI tests for scripts/c_probe.py."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "scripts" / "c_probe.py"
PHASE2_CBUILD = Path("/workspace/macos-dev-test/work/fs-bld-phase2/cbuild")

LISTED = {
    "StringToInt",
    "StringToInt64",
    "SplitPath",
    "AddPathDelimiter",
    "EBML_CodedSizeLength",
    "EBML_CodedSizeLengthSigned",
    "EBML_CodedValueLength",
    "EBML_DateToString",
}


def run_probe(args, stdin=None):
    return subprocess.run(
        [sys.executable, str(PROBE), *args],
        input=stdin,
        text=True,
        capture_output=True,
        check=False,
    )


def cbuild_ready():
    if not PHASE2_CBUILD.is_dir():
        return False
    return any(PHASE2_CBUILD.rglob("libcorec_str.a")) and any(
        PHASE2_CBUILD.rglob("libebml2.a")
    )


class CProbeTests(unittest.TestCase):
    def test_executable_bit(self):
        mode = PROBE.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR)

    def test_list_registered_functions(self):
        proc = run_probe(["--list"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        listed = {line.strip() for line in proc.stdout.splitlines() if line.strip()}
        self.assertEqual(listed, LISTED)

    def test_unknown_function_exits_nonzero(self):
        proc = run_probe(["--json", json.dumps([{"fn": "NotAFunction", "args": []}])])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("NotAFunction", proc.stderr)

    def test_corec_and_ebml_vectors(self):
        if not cbuild_ready():
            self.skipTest("cbuild with libcorec_str.a and libebml2.a is not available")
        cases = [
            {"fn": "StringToInt", "args": ["0x10", -1]},
            {"fn": "StringToInt", "args": ["", 0]},
            {"fn": "StringToInt", "args": ["", -1]},
            {"fn": "StringToInt64", "args": ["0x0000000100000002"]},
            {"fn": "StringToInt64", "args": [""]},
            {"fn": "StringToInt64", "args": ["1000000"]},
            {"fn": "SplitPath", "args": ["dir/file.mkv"]},
            {"fn": "AddPathDelimiter", "args": ["dir"]},
            {"fn": "AddPathDelimiter", "args": [""]},
            {"fn": "EBML_CodedSizeLength", "args": [127, 0, 1]},
            {"fn": "EBML_CodedSizeLength", "args": [126, 0, 1]},
            {"fn": "EBML_CodedSizeLengthSigned", "args": [63, 0]},
            {"fn": "EBML_CodedSizeLengthSigned", "args": [64, 0]},
            {"fn": "EBML_CodedValueLength", "args": [300, 2, 1]},
            {"fn": "EBML_DateToString", "args": [1]},
        ]
        proc = run_probe(
            ["--cbuild", str(PHASE2_CBUILD), "--json", json.dumps(cases)]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(len(payload), len(cases))
        by_fn = {}
        for item, case in zip(payload, cases):
            self.assertEqual(item["status"], "ok", item)
            self.assertEqual(item["rc"], 0)
            self.assertIsNone(item["signal"])
            self.assertEqual(item["fn"], case["fn"])
            self.assertEqual(item["args"], case["args"])
            self.assertIn("result", item)
            self.assertIsInstance(item["outputs"], dict)
            self.assertIsInstance(item["c_commit"], str)
            self.assertTrue(item["c_commit"])
            by_fn.setdefault(item["fn"], []).append(item)

        ints = by_fn["StringToInt"]
        self.assertEqual(ints[0]["result"], 16)
        self.assertEqual(ints[1]["result"], 0)
        self.assertEqual(ints[2]["result"], 0)
        i64 = by_fn["StringToInt64"]
        self.assertEqual(i64[0]["result"], 4294967298)
        self.assertEqual(i64[1]["result"], 0)
        self.assertEqual(i64[2]["result"], 0)
        split = by_fn["SplitPath"][0]["outputs"]
        self.assertEqual(split["dir"], "dir")
        self.assertEqual(split["name"], "file")
        self.assertEqual(split["ext"], "mkv")
        added = by_fn["AddPathDelimiter"]
        if sys.platform.startswith("win"):
            self.assertEqual(added[0]["result"], "dir\\")
            self.assertEqual(added[1]["result"], "\\")
        else:
            self.assertEqual(added[0]["result"], "dir/")
            self.assertEqual(added[1]["result"], "/")
        coded = by_fn["EBML_CodedSizeLength"]
        self.assertEqual(coded[0]["result"], 2)
        self.assertEqual(coded[1]["result"], 1)
        signed = by_fn["EBML_CodedSizeLengthSigned"]
        self.assertEqual(signed[0]["result"], 1)
        self.assertEqual(signed[1]["result"], 2)
        value = by_fn["EBML_CodedValueLength"][0]
        self.assertEqual(value["result"], 2)
        self.assertEqual(value["outputs"]["hex"].lower(), "412c")
        date = by_fn["EBML_DateToString"][0]
        self.assertEqual(date["outputs"]["datetime"], 1)
        self.assertEqual(date["outputs"]["nanos"], 1000000000)
        self.assertIsInstance(date["result"], str)
        self.assertIn("2001", date["result"])

    def test_default_cbuild_discovery(self):
        if not cbuild_ready():
            self.skipTest("cbuild with libcorec_str.a and libebml2.a is not available")
        proc = run_probe(
            ["--json", json.dumps({"fn": "StringToInt", "args": ["12abc", 0]})]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        item = json.loads(proc.stdout)
        self.assertEqual(item["status"], "ok")
        self.assertEqual(item["result"], 12)

    def test_custom_adapter_crash_and_timeout(self):
        crash_src = "#include <signal.h>\nint main(void) { raise(SIGSEGV); return 0; }\n"
        sleep_src = "#include <unistd.h>\nint main(void) { sleep(30); return 0; }\n"
        with tempfile.TemporaryDirectory(prefix="cprobe-adapter-") as tmp:
            crash = Path(tmp) / "crash.c"
            crash.write_text(crash_src, encoding="utf-8")
            proc = run_probe(
                [
                    "--adapter",
                    str(crash),
                    "--json",
                    json.dumps([{"fn": "boom", "args": []}]),
                ]
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload[0]["status"], "crash")
            self.assertEqual(payload[0]["fn"], "boom")
            self.assertIn(payload[0]["signal"], (11, "SIGSEGV"))
            sleeper = Path(tmp) / "sleep.c"
            sleeper.write_text(sleep_src, encoding="utf-8")
            timed = run_probe(
                [
                    "--adapter",
                    str(sleeper),
                    "--timeout",
                    "1",
                    "--json",
                    json.dumps([{"fn": "slow", "args": []}]),
                ]
            )
            self.assertEqual(timed.returncode, 0, timed.stderr)
            slow = json.loads(timed.stdout)[0]
            self.assertEqual(slow["status"], "timeout")
            self.assertEqual(slow["fn"], "slow")


if __name__ == "__main__":
    unittest.main()
