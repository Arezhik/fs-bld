#!/usr/bin/env python3
"""TDD guard for Blood packages. Flags code changes without corresponding tests."""
import json, sys, os

def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    # Simple check: if writing to .blood files outside test blocks, warn
    tool = event.get("tool_name", "")
    path = ""
    if "path" in event.get("tool_input", {}):
        path = event["tool_input"]["path"]
    watched = (
        "blood/" in path
        or "blood-mkclean" in path
        or "blood-corec" in path
        or "blood-ebml2" in path
        or "blood-matroska2" in path
    )
    if path.endswith(".blood") and watched:
        content = event.get("tool_input", {}).get("content", "") or event.get("tool_input", {}).get("new_string", "")
        if "fn " in content and "test " not in content:
            print("TDD GUARD: Blood code change without accompanying test. Write the test first.", file=sys.stderr)
            sys.exit(1)
    sys.exit(0)

if __name__ == "__main__":
    main()
