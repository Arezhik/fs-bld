---
name: blood-locate
description: Locate Blood and C symbols with scripts/sym.py before reading a large file.
---

# Locate Blood and C symbols

Use `scripts/sym.py` from the repo root or a package directory before opening a large `.blood`, `.c`, or `.h` file.

`list FILE [--filter TEXT] [--kind KIND]` prints `path:start-end kind name`. `show NAME [--file FILE] [--pair]` prints `LINE: text` bodies (250-line cap, then `scripts/sym.py slice PATH NEXT END`). `at FILE LINE`, `callers NAME`, and `slice FILE START END` resolve one span. `api KEYWORD` prints Blood 0.0.27 signatures.
