# Phase 0 CLI Test Corpus

Expected C `mkclean` behavior (from `mkclean/mkclean.c` ~1762+):

## no-args / --help / -h / --version
- Stream: stderr
- Exit code: -1
- First line: `mkclean v0.10.0, Copyright (c) 2010-2020 Matroska Foundation\r\n`
- Then full help text (see source HELP_TEXT in mkclean.blood)

## Notes
- Blood skeleton currently hardcodes this exact output and exit.
- Real MKV fixtures + side-by-side file comparison deferred to later phases.
- Run tools on separate copies of inputs to avoid output collision.
