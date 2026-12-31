#!/usr/bin/env python3
"""TDD guard for Blood packages. Flags code changes without corresponding tests."""
import json
import os
import sys

_DENY_MESSAGE = (
    "TDD GUARD: Blood code change without accompanying test. Write the test first."
)


def _watched(path):
    return (
        "blood/" in path
        or "blood-mkclean" in path
        or "blood-corec" in path
        or "blood-ebml2" in path
        or "blood-matroska2" in path
    )


def _has_test(text):
    return "test " in text


def _adds_fn(text):
    return "fn " in text


def _deny():
    print(_DENY_MESSAGE, file=sys.stderr)
    # PreToolUse denies on exit 2. Exit 1 is fail-open, so both file_path
    # and path must use 2 or the edit is not blocked.
    sys.exit(2)


def _read_disk(path):
    """Return file text, "" if missing, or None if the file cannot be read."""
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    if not isinstance(event, dict):
        sys.exit(0)
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        sys.exit(0)

    file_path = tool_input.get("file_path")
    path = tool_input.get("path")
    used_file_path = isinstance(file_path, str) and bool(file_path)
    if used_file_path:
        target = file_path
    elif isinstance(path, str) and path:
        target = path
    else:
        sys.exit(0)

    if not target.endswith(".blood") or not _watched(target):
        sys.exit(0)

    content = tool_input.get("content")
    new_string = tool_input.get("new_string")
    if not isinstance(new_string, str):
        new_string = ""

    # A write sends the resulting file in content. Judge that text.
    # An edit sends new_string; allow it when the edit or the file already
    # has a test declaration.
    if isinstance(content, str) and content:
        edit = content
        judge_disk = False
    else:
        edit = new_string
        judge_disk = True

    if not _adds_fn(edit) or _has_test(edit):
        sys.exit(0)

    if judge_disk:
        disk = _read_disk(target)
        if disk is None or _has_test(disk):
            sys.exit(0)

    _deny()


if __name__ == "__main__":
    main()
