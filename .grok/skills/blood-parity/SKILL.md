---
name: blood-parity
description: Compare C and Blood mkclean and build EBML fixtures for parity tests.
---

# Blood parity

Run `scripts/parity_probe.py` to diff C and Blood mkclean (exit codes, lengths, first byte, EBML path). Build fixtures with `scripts/ebml_fixture.py`. VINT helpers live in `scripts/ebml_util.py`.
