---
name: blood-verify
description: Run scripts/verify.sh, the fs-bld full gate and focused Blood loop.
---

# Blood verify

`scripts/verify.sh` runs the full gate from the repo root. `scripts/verify.sh --focus <pkg> -k <filter>` is the focused loop and does not write a full-gate receipt.

The gate checks Blood 0.0.27, blood check, Blood and Python tests, parity ctests, six mkclean modes, and the portability pre-check. Exit 0 passes, 1 is a gate failure, and 2 is a missing tool.

`scripts/windows_check.py` and `scripts/windows_check.ps1` run CENCOM Windows verification (`blood test` per package, optional unit tests, `WINDOWS_CHECK: PASS|FAIL`).
