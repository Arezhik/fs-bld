---
name: blood-tdd
description: Probe C oracles and scaffold Blood 0.0.27 tests with c_probe.py, blood_tdd.py, and blood_snippet.py.
---
# Blood TDD
- `python3 scripts/c_probe.py --list` prints StringToInt, StringToInt64, SplitPath, AddPathDelimiter, EBML_CodedSizeLength, EBML_CodedSizeLengthSigned, EBML_CodedValueLength, and EBML_DateToString.
- `python3 scripts/c_probe.py --json '[{"fn":"StringToInt","args":["0x10",-1]}]'` prints `"status": "ok"` and `"result": 16`.
- `python3 scripts/blood_tdd.py scaffold --vectors v.json` prints `test "test_<name>_<i>"` with no `needs` clause.
- `python3 scripts/blood_tdd.py record --phase red --test t --log t.jsonl -- cmd` prints `TDD_RED: FAIL (expected)`; green prints `TDD_GREEN: PASS`.
- `python3 scripts/blood_snippet.py --mode test` checks a temp package and rejects a test `needs` clause on Blood 0.0.27.
