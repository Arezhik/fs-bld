#!/usr/bin/env python3
"""Locate Blood and C symbols without a generated index.

Run from the repo root or a package directory. The root is the nearest
parent of the working directory that contains ``.git`` or ``workspace.blood``.
``--root PATH`` overrides that search. Nothing is written to disk.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path


SOURCE_SUFFIXES = {".blood", ".c", ".h"}
C_KEYWORDS = {
    "if",
    "else",
    "for",
    "while",
    "do",
    "switch",
    "case",
    "return",
    "sizeof",
    "typeof",
    "alignof",
    "_Alignof",
    "_Generic",
    "defined",
    "static_assert",
    "_Static_assert",
    "catch",
    "struct",
    "enum",
    "union",
    "typedef",
}
C_TYPE_WORDS = {
    "typedef",
    "struct",
    "enum",
    "union",
    "const",
    "volatile",
    "unsigned",
    "signed",
    "long",
    "short",
    "int",
    "char",
    "void",
    "float",
    "double",
    "bool",
    "_Bool",
    "static",
    "extern",
    "inline",
    "restrict",
}

BLOOD_FN_RE = re.compile(
    r"(?m)^[ \t]*(?:pub(?:[ \t]*\([^)\n]*\))?[ \t]+)?"
    r"(?:(?:async|unsafe|extern)[ \t]+)*"
    r"fn[ \t]+"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_]*(?:[ \t]*\.[ \t]*[A-Za-z_][A-Za-z0-9_]*)*)"
)
BLOOD_CONST_RE = re.compile(
    r"(?m)^[ \t]*(?:pub(?:[ \t]*\([^)\n]*\))?[ \t]+)?"
    r"const[ \t]+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
)
BLOOD_TYPE_RE = re.compile(
    r"(?m)^[ \t]*(?:pub(?:[ \t]*\([^)\n]*\))?[ \t]+)?"
    r"type[ \t]+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
)
BLOOD_KIND_RE = re.compile(
    r"(?m)^[ \t]*(?:pub(?:[ \t]*\([^)\n]*\))?[ \t]+)?"
    r"(?P<kind>struct|enum|trait|impl|effect|handler)[ \t]+"
    r"(?P<rest>[^{\n;]+)"
)
BLOOD_TEST_RE = re.compile(
    r'(?m)^[ \t]*test[ \t]+"(?P<name>(?:\\.|[^"\\\n])*)"'
)
C_DEFINE_RE = re.compile(
    r"(?m)^[ \t]*#[ \t]*define[ \t]+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
)
C_TYPEDEF_RE = re.compile(r"(?m)^[ \t]*typedef\b")
C_TAG_RE = re.compile(
    r"(?m)^[ \t]*(?:typedef[ \t]+)?"
    r"(?:(?:static|const|volatile|inline|extern)[ \t]+)*"
    r"(?P<kind>struct|enum|union)[ \t]+(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
)


class Symbol:
    def __init__(self, path, start, end, kind, name, lang):
        self.path = path
        self.start = start
        self.end = end if end >= start else start
        self.kind = kind
        self.name = name
        self.lang = lang

    def key(self):
        return (self.path, self.start, self.end, self.kind, self.name)


def die(message, code=2):
    print(f"sym.py: {message}", file=sys.stderr)
    return code


def find_root(start):
    cur = start.resolve()
    if cur.is_file():
        cur = cur.parent
    for cand in [cur, *cur.parents]:
        if (cand / ".git").exists() or (cand / "workspace.blood").is_file():
            return cand
    return cur


def discover_root(cwd):
    found = find_root(cwd)
    if (found / ".git").exists() or (found / "workspace.blood").is_file():
        return found
    return find_root(Path(__file__).resolve())


def rel_posix(root, path):
    resolved = path.resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def should_skip_dir(name):
    if name in {".git", "target", "bzip2", "tremor"}:
        return True
    return name.startswith("build")


def read_text(path):
    data = path.read_bytes()
    text = data.decode("utf-8", errors="replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    return text


def line_of(text, index):
    if not text:
        return 1
    if index < 0:
        index = 0
    if index >= len(text):
        index = len(text) - 1
    return text.count("\n", 0, index) + 1


def skip_ws(text, index):
    n = len(text)
    while index < n and text[index].isspace():
        index += 1
    return index


def read_ident(text, index):
    n = len(text)
    j = index + 1
    while j < n and (text[j].isalnum() or text[j] == "_"):
        j += 1
    return text[index:j], j


def previous_ident(text, index):
    j = index - 1
    while j >= 0 and text[j].isspace():
        j -= 1
    if j < 0 or not (text[j].isalnum() or text[j] == "_"):
        return ""
    end = j + 1
    while j >= 0 and (text[j].isalnum() or text[j] == "_"):
        j -= 1
    return text[j + 1 : end]


def match_pair(text, open_index, open_ch, close_ch):
    depth = 0
    i = open_index
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def match_angle(text, open_index):
    depth = 0
    i = open_index
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
            if depth == 0:
                return i
        elif ch in "{;":
            return None
        i += 1
    return None


def _blank_string(text, out, mask, index):
    out[index] = " "
    mask[index] = 0
    i = index + 1
    n = len(text)
    while i < n:
        if text[i] == "\\" and i + 1 < n:
            if text[i] != "\n":
                out[i] = " "
                mask[i] = 0
            if text[i + 1] != "\n":
                out[i + 1] = " "
                mask[i + 1] = 0
            i += 2
            continue
        if text[i] == '"':
            out[i] = " "
            mask[i] = 0
            return i + 1
        if text[i] != "\n":
            out[i] = " "
            mask[i] = 0
        i += 1
    return i


def _blank_char(text, out, mask, index):
    out[index] = " "
    mask[index] = 0
    i = index + 1
    n = len(text)
    while i < n and text[i] != "\n":
        if text[i] == "\\" and i + 1 < n and text[i + 1] != "\n":
            out[i] = " "
            mask[i] = 0
            out[i + 1] = " "
            mask[i + 1] = 0
            i += 2
            continue
        if text[i] == "'":
            out[i] = " "
            mask[i] = 0
            return i + 1
        out[i] = " "
        mask[i] = 0
        i += 1
    return i


def blank_non_code(text):
    """Replace comments, strings, and char literals with spaces.

    Newlines stay put so indexes still point at the original line.
    """
    n = len(text)
    out = list(text)
    mask = bytearray(b"\x01") * n
    i = 0
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            while i < n and text[i] != "\n":
                out[i] = " "
                mask[i] = 0
                i += 1
            continue
        if ch == "/" and nxt == "*":
            out[i] = " "
            mask[i] = 0
            out[i + 1] = " "
            mask[i + 1] = 0
            i += 2
            while i < n and not (text[i] == "*" and i + 1 < n and text[i + 1] == "/"):
                if text[i] != "\n":
                    out[i] = " "
                    mask[i] = 0
                i += 1
            if i < n:
                out[i] = " "
                mask[i] = 0
                i += 1
            if i < n and text[i] == "/":
                out[i] = " "
                mask[i] = 0
                i += 1
            continue
        if ch == '"':
            i = _blank_string(text, out, mask, i)
            continue
        if ch == "'":
            i = _blank_char(text, out, mask, i)
            continue
        i += 1
    return "".join(out), mask


def scope_depths(blank):
    """Brace depth, treating ``extern "C" {`` as transparent."""
    n = len(blank)
    depths = bytearray(n)
    depth = 0
    extern_open = 0
    for i, ch in enumerate(blank):
        depths[i] = depth if depth < 255 else 255
        if ch == "{":
            if depth == 0 and previous_ident(blank, i) == "extern":
                extern_open += 1
            else:
                depth += 1
        elif ch == "}":
            if depth == 0 and extern_open > 0:
                extern_open -= 1
            else:
                depth = max(0, depth - 1)
    return depths


def statement_end(blank, start):
    paren = brace = brack = 0
    i = start
    n = len(blank)
    while i < n:
        ch = blank[i]
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren -= 1
        elif ch == "{":
            brace += 1
        elif ch == "}":
            brace -= 1
        elif ch == "[":
            brack += 1
        elif ch == "]":
            brack -= 1
        elif ch == "\n" and paren <= 0 and brace <= 0 and brack <= 0:
            return i
        i += 1
    return max(0, n - 1)


def find_param_paren(blank, name_end):
    i = skip_ws(blank, name_end)
    if i < len(blank) and blank[i] == "<":
        end = match_angle(blank, i)
        if end is None:
            return None
        i = skip_ws(blank, end + 1)
    if i < len(blank) and blank[i] == "(":
        return i
    return None


def find_fn_body(blank, paren_end):
    """Return the index of the function body ``{``.

    ``needs { ... }`` and ``fails { ... }`` are signature clauses, not the body.
    """
    i = paren_end + 1
    n = len(blank)
    while i < n:
        ch = blank[i]
        if ch.isspace() or ch in "->*&:,.[]()":
            i += 1
            continue
        if ch.isalpha() or ch == "_":
            word, j = read_ident(blank, i)
            if word in {"needs", "fails", "where"}:
                i = j
                while i < n and blank[i] not in "{;\n":
                    i += 1
                if i < n and blank[i] == "{":
                    close = match_pair(blank, i, "{", "}")
                    i = (close + 1) if close is not None else i + 1
                continue
            i = j
            continue
        if ch == "<":
            end = match_angle(blank, i)
            i = (end + 1) if end is not None else i + 1
            continue
        if ch == "{":
            return i
        if ch == ";":
            return None
        i += 1
    return None


def opening_brace(blank, start):
    paren = 0
    i = start
    n = len(blank)
    while i < n:
        ch = blank[i]
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren = max(0, paren - 1)
        elif ch == "{" and paren == 0:
            return i
        elif ch == ";" and paren == 0:
            return None
        i += 1
    return None


def unescape_blood(text):
    out = []
    i = 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            out.append(text[i + 1])
            i += 2
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def normalize_fn_name(name):
    return re.sub(r"[ \t]*\.[ \t]*", ".", name)


def add_symbol(symbols, path, text, start_index, end_index, kind, name, lang):
    if not name:
        return
    start = line_of(text, start_index)
    end = line_of(text, end_index)
    symbols.append(Symbol(path, start, end, kind, name, lang))


def parse_blood(text, path):
    blank, mask = blank_non_code(text)
    symbols = []
    for match in BLOOD_FN_RE.finditer(blank):
        if mask[match.start()] == 0:
            continue
        paren = find_param_paren(blank, match.end("name"))
        if paren is None:
            continue
        close_paren = match_pair(blank, paren, "(", ")")
        if close_paren is None:
            continue
        body = find_fn_body(blank, close_paren)
        if body is None:
            end_index = statement_end(blank, match.start())
        else:
            close = match_pair(blank, body, "{", "}")
            end_index = close if close is not None else body
        add_symbol(
            symbols,
            path,
            text,
            match.start(),
            end_index,
            "fn",
            normalize_fn_name(match.group("name")),
            "blood",
        )
    for match in BLOOD_CONST_RE.finditer(blank):
        if mask[match.start()] == 0:
            continue
        end_index = statement_end(blank, match.start())
        add_symbol(
            symbols, path, text, match.start(), end_index, "const", match.group("name"), "blood"
        )
    for match in BLOOD_TYPE_RE.finditer(blank):
        if mask[match.start()] == 0:
            continue
        end_index = statement_end(blank, match.start())
        add_symbol(
            symbols, path, text, match.start(), end_index, "type", match.group("name"), "blood"
        )
    for match in BLOOD_KIND_RE.finditer(blank):
        if mask[match.start()] == 0:
            continue
        name = " ".join(match.group("rest").split())
        brace = opening_brace(blank, match.start())
        if brace is None:
            end_index = statement_end(blank, match.start())
        else:
            close = match_pair(blank, brace, "{", "}")
            end_index = close if close is not None else brace
        add_symbol(symbols, path, text, match.start(), end_index, match.group("kind"), name, "blood")
    for match in BLOOD_TEST_RE.finditer(text):
        if mask[match.start()] == 0:
            continue
        brace = opening_brace(blank, match.end())
        if brace is None:
            end_index = statement_end(blank, match.start())
        else:
            close = match_pair(blank, brace, "{", "}")
            end_index = close if close is not None else brace
        add_symbol(
            symbols,
            path,
            text,
            match.start(),
            end_index,
            "test",
            unescape_blood(match.group("name")),
            "blood",
        )
    symbols.sort(key=lambda item: (item.start, item.end, item.kind, item.name))
    return symbols


def macro_end_index(text, start_index):
    lines = text.splitlines(keepends=True)
    offset = 0
    end_index = start_index
    for line in lines:
        next_offset = offset + len(line)
        if next_offset <= start_index:
            offset = next_offset
            continue
        end_index = next_offset - 1
        if not line.rstrip("\r\n").endswith("\\"):
            break
        offset = next_offset
    return max(start_index, end_index)


def find_semi(blank, start):
    brace = paren = 0
    i = start
    n = len(blank)
    while i < n:
        ch = blank[i]
        if ch == "{":
            brace += 1
        elif ch == "}":
            brace -= 1
        elif ch == "(":
            paren += 1
        elif ch == ")":
            paren -= 1
        elif ch == ";" and brace <= 0 and paren <= 0:
            return i
        i += 1
    return None


def last_ident(blank, start, end, skip_words):
    found = None
    i = start
    while i < end:
        ch = blank[i]
        if ch.isalpha() or ch == "_":
            word, j = read_ident(blank, i)
            if word not in skip_words:
                found = word
            i = j
            continue
        i += 1
    return found


def parse_c(text, path):
    blank, _mask = blank_non_code(text)
    depths = scope_depths(blank)
    symbols = []
    for match in C_DEFINE_RE.finditer(blank):
        if depths[match.start()] != 0:
            continue
        end_index = macro_end_index(text, match.start())
        add_symbol(symbols, path, text, match.start(), end_index, "macro", match.group("name"), "c")
    for match in C_TYPEDEF_RE.finditer(blank):
        if depths[match.start()] != 0:
            continue
        semi = find_semi(blank, match.start())
        if semi is None:
            continue
        last_brace = blank.rfind("}", match.start(), semi)
        region = last_brace + 1 if last_brace != -1 else match.end()
        name = last_ident(blank, region, semi, C_TYPE_WORDS)
        add_symbol(symbols, path, text, match.start(), semi, "typedef", name or "", "c")
    for match in C_TAG_RE.finditer(blank):
        if depths[match.start()] != 0:
            continue
        brace = opening_brace(blank, match.end("name"))
        if brace is None:
            semi = find_semi(blank, match.start())
            end_index = semi if semi is not None else statement_end(blank, match.start())
        else:
            close = match_pair(blank, brace, "{", "}")
            end_index = close if close is not None else brace
            if close is not None:
                semi = skip_ws(blank, close + 1)
                if semi < len(blank) and blank[semi] == ";":
                    end_index = semi
        add_symbol(
            symbols,
            path,
            text,
            match.start(),
            end_index,
            match.group("kind"),
            match.group("name"),
            "c",
        )
    i = 0
    n = len(blank)
    paren = 0
    while i < n:
        ch = blank[i]
        if ch == "(":
            paren += 1
            i += 1
            continue
        if ch == ")":
            paren = max(0, paren - 1)
            i += 1
            continue
        if paren == 0 and depths[i] == 0 and (ch.isalpha() or ch == "_"):
            name, j = read_ident(blank, i)
            prev = i - 1
            while prev >= 0 and blank[prev].isspace():
                prev -= 1
            if prev >= 0 and blank[prev] in ".:#>":
                i = j
                continue
            k = skip_ws(blank, j)
            if name not in C_KEYWORDS and k < n and blank[k] == "(":
                end_paren = match_pair(blank, k, "(", ")")
                if end_paren is not None:
                    m = skip_ws(blank, end_paren + 1)
                    if m < n and blank[m] in "{;":
                        if blank[m] == "{":
                            close = match_pair(blank, m, "{", "}")
                            end_index = close if close is not None else m
                        else:
                            end_index = m
                        add_symbol(symbols, path, text, i, end_index, "fn", name, "c")
                        i = end_index + 1
                        paren = 0
                        continue
            i = j
            continue
        i += 1
    symbols.sort(key=lambda item: (item.start, item.end, item.kind, item.name))
    deduped = []
    seen = set()
    for item in symbols:
        if item.key() in seen:
            continue
        seen.add(item.key())
        deduped.append(item)
    return deduped


def parse_file(path, rel):
    text = read_text(path)
    suffix = path.suffix.lower()
    if suffix == ".blood":
        symbols = parse_blood(text, rel)
    elif suffix in {".c", ".h"}:
        symbols = parse_c(text, rel)
    else:
        symbols = []
    return symbols, text


def resolve_user_path(root, cwd, arg):
    raw = Path(arg)
    if raw.is_absolute():
        return raw.resolve()
    from_cwd = (cwd / raw).resolve()
    if from_cwd.exists():
        return from_cwd
    return (root / raw).resolve()


def iter_sources(root, explicit, cwd):
    if explicit:
        for arg in explicit:
            path = resolve_user_path(root, cwd, arg)
            if path.is_file():
                if path.suffix.lower() in SOURCE_SUFFIXES or True:
                    yield path
                continue
            if path.is_dir():
                yield from _walk_sources(path)
                continue
            yield path
        return
    yield from _walk_sources(root)


def _walk_sources(base):
    if not base.exists():
        return
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [name for name in dirnames if not should_skip_dir(name)]
        for filename in filenames:
            if Path(filename).suffix.lower() in SOURCE_SUFFIXES:
                yield Path(dirpath) / filename


class Index:
    def __init__(self, root):
        self.root = root
        self.files = {}

    def load(self, path):
        rel = rel_posix(self.root, path)
        if rel in self.files:
            return self.files[rel]
        symbols, text = parse_file(path, rel)
        cached = (symbols, text.splitlines())
        self.files[rel] = cached
        return cached

    def symbols(self):
        for items, _lines in self.files.values():
            for item in items:
                yield item


def require_file(path):
    if path.is_file():
        return None
    return die(f"not found: {path}")


def cmd_list(root, cwd, file_arg, text_filter, kind):
    path = resolve_user_path(root, cwd, file_arg)
    missing = require_file(path)
    if missing is not None:
        return missing
    symbols, _text = parse_file(path, rel_posix(root, path))
    if text_filter:
        symbols = [item for item in symbols if text_filter in item.name]
    if kind:
        symbols = [item for item in symbols if item.kind == kind]
    if not symbols:
        return 1
    for item in symbols:
        print(f"{item.path}:{item.start}-{item.end} {item.kind} {item.name}")
    return 0


def load_links(path):
    links = {}
    text = read_text(path)
    for line in text.splitlines():
        raw = line.split("#", 1)[0].strip()
        if not raw:
            continue
        if "->" in raw:
            left, right = raw.split("->", 1)
        elif "=" in raw:
            left, right = raw.split("=", 1)
        else:
            parts = raw.split()
            if len(parts) != 2:
                continue
            left, right = parts
        left = left.strip()
        right = right.strip()
        if not left or not right:
            continue
        links.setdefault(left, []).append(right)
        links.setdefault(right, []).append(left)
    return links


def snake_to_pascal(name):
    parts = [part for part in name.split("_") if part]
    return "".join(part[0].upper() + part[1:] for part in parts)


def pascal_to_snake(name):
    step = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", step).lower()


def similar_names(name):
    found = [name]
    if "_" in name:
        found.append(snake_to_pascal(name))
    else:
        snake = pascal_to_snake(name)
        found.append(snake)
        if "_" in snake:
            found.append(snake_to_pascal(snake))
    prefixes = ("mkclean_", "mkv_", "ebml_")
    for base in list(found):
        for prefix in prefixes:
            if base.startswith(prefix):
                rest = base[len(prefix) :]
                found.append(rest)
                if "_" in rest:
                    found.append(snake_to_pascal(rest))
            else:
                found.append(prefix + base)
        if base[:1].islower() and "_" in base:
            found.append("Mkclean" + snake_to_pascal(base))
        if base[:1].isupper():
            found.append("mkclean_" + pascal_to_snake(base))
    unique = []
    seen = set()
    for item in found:
        if item and item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def find_pair(sym, index, links):
    candidates = []
    candidates.extend(links.get(sym.name, []))
    candidates.extend(similar_names(sym.name))
    seen = set()
    fallback = None
    for cand in candidates:
        if cand in seen:
            continue
        seen.add(cand)
        for other in index.symbols():
            if other.name != cand:
                continue
            if other.path == sym.path and other.start == sym.start and other.kind == sym.kind:
                continue
            if other.lang != sym.lang:
                return other
            if fallback is None:
                fallback = other
    return fallback


def cmd_show(root, cwd, names, file_arg, pair, max_lines, offset, map_path):
    if max_lines < 0 or offset < 0:
        return die("--max-lines and --offset must be >= 0")
    index = Index(root)
    if file_arg:
        path = resolve_user_path(root, cwd, file_arg)
        missing = require_file(path)
        if missing is not None:
            return missing
        index.load(path)
    else:
        for path in iter_sources(root, None, cwd):
            index.load(path)
    if pair and file_arg:
        for path in iter_sources(root, None, cwd):
            index.load(path)
    wanted = set(names)
    selected = [item for item in index.symbols() if item.name in wanted]
    selected.sort(key=lambda item: (item.path, item.start, item.kind, item.name))
    if not selected:
        return 1
    links = {}
    if pair and map_path:
        map_file = resolve_user_path(root, cwd, map_path)
        if not map_file.is_file():
            return die(f"not found: {map_file}")
        links = load_links(map_file)
    if pair:
        seen = {item.key() for item in selected}
        extra = []
        for item in selected:
            other = find_pair(item, index, links)
            if other is not None and other.key() not in seen:
                seen.add(other.key())
                extra.append(other)
        selected.extend(extra)
    return print_symbols(index, selected, max_lines, offset)


def print_symbols(index, symbols, max_lines, offset):
    remaining_skip = offset
    budget = max_lines
    printed_any = False
    for sym in symbols:
        _items, lines = index.files[sym.path]
        body_start = sym.start
        body_end = min(sym.end, len(lines))
        if body_start > len(lines):
            continue
        count = body_end - body_start + 1
        if remaining_skip >= count:
            remaining_skip -= count
            continue
        first = body_start + remaining_skip
        remaining_skip = 0
        header = f"== {sym.path}:{sym.start}-{sym.end} {sym.kind} {sym.name} =="
        print(header)
        printed_any = True
        line_no = first
        while line_no <= body_end:
            if budget <= 0:
                print(f"scripts/sym.py slice {sym.path} {line_no} {sym.end}")
                return 0
            print(f"{line_no}: {lines[line_no - 1]}")
            budget -= 1
            line_no += 1
        if budget <= 0 and sym is not symbols[-1]:
            nxt = symbols[symbols.index(sym) + 1]
            print(f"scripts/sym.py slice {nxt.path} {nxt.start} {nxt.end}")
            return 0
    return 0 if printed_any else 1


def cmd_at(root, cwd, file_arg, line):
    if line < 1:
        return 1
    path = resolve_user_path(root, cwd, file_arg)
    missing = require_file(path)
    if missing is not None:
        return missing
    symbols, _text = parse_file(path, rel_posix(root, path))
    hits = [item for item in symbols if item.start <= line <= item.end]
    if not hits:
        return 1
    hits.sort(key=lambda item: (item.end - item.start, -item.start))
    item = hits[0]
    print(f"{item.path}:{item.start}-{item.end} {item.kind} {item.name}")
    return 0


def call_pattern(name):
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"\s*\(")


def cmd_callers(root, cwd, name, paths):
    pattern = call_pattern(name)
    rows = []
    explicit = paths or None
    found_file = False
    for path in iter_sources(root, explicit, cwd):
        if not path.is_file():
            return die(f"not found: {path}")
        if path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        found_file = True
        rel = rel_posix(root, path)
        symbols, text = parse_file(path, rel)
        _blank, mask = blank_non_code(text)
        def_lines = {item.start for item in symbols if item.name == name}
        starts = [0]
        for index, ch in enumerate(text):
            if ch == "\n":
                starts.append(index + 1)
        for lineno, line in enumerate(text.splitlines(), 1):
            offset = starts[lineno - 1]
            is_def = lineno in def_lines
            is_call = False
            if not is_def:
                for match in pattern.finditer(line):
                    pos = offset + match.start()
                    if pos < len(mask) and mask[pos] != 0:
                        is_call = True
                        break
            if is_def or is_call:
                mark = "[def] " if is_def else ""
                rows.append((rel, lineno, f"{rel}:{lineno}: {mark}{line}"))
    if explicit and not found_file:
        return 1
    if not rows:
        return 1
    rows.sort(key=lambda item: (item[0], item[1]))
    for _rel, _lineno, rendered in rows:
        print(rendered)
    return 0


def cmd_slice(root, cwd, args):
    if not args or len(args) % 3 != 0:
        return die("usage: sym.py slice FILE START END [FILE START END ...]")
    chunks = []
    for index in range(0, len(args), 3):
        file_arg, start_text, end_text = args[index : index + 3]
        if not start_text.isdigit() or not end_text.isdigit():
            return die(f"invalid range: {start_text} {end_text}")
        start = int(start_text)
        end = int(end_text)
        if start < 1 or end < start:
            return die(f"invalid range: {start} {end}")
        path = resolve_user_path(root, cwd, file_arg)
        missing = require_file(path)
        if missing is not None:
            return missing
        lines = read_text(path).splitlines()
        total = len(lines)
        if start > total:
            return die(f"range starts past end of {path} ({total} lines)")
        stop = end if end <= total else total
        chunks.append((rel_posix(root, path), start, stop, total, lines))
    for rel, start, stop, total, lines in chunks:
        print(f"== {rel} {start}-{stop} of {total} ==")
        for lineno in range(start, stop + 1):
            print(f"{lineno}: {lines[lineno - 1]}")
    return 0


def blood_env():
    env = os.environ.copy()
    home = env.get("HOME", "")
    bindir = os.path.join(home, ".blood", "bin") if home else ""
    if bindir and os.path.isdir(bindir):
        env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
    return env


def run_blood(args, env):
    try:
        return subprocess.run(
            ["blood", *args],
            capture_output=True,
            text=True,
            env=env,
        )
    except (FileNotFoundError, OSError):
        return None


def cmd_api(keywords):
    env = blood_env()
    mapped = run_blood(["map"], env)
    if mapped is None:
        return die("blood is not available")
    if mapped.returncode != 0 and not mapped.stdout.strip():
        detail = (mapped.stderr or "blood map failed").strip()
        return die(detail)
    hits = []
    for line in mapped.stdout.splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        haystack = raw.lower()
        if all(word.lower() in haystack for word in keywords):
            hits.append(raw)
    if not hits:
        return 1
    printed = 0
    for hit in hits:
        if " fn " in f" {hit} " or hit.startswith("fn ") or "->" in hit:
            print(hit)
            printed += 1
            continue
        shown = run_blood(["show", hit], env)
        if shown is None:
            return die("blood is not available")
        text = (shown.stdout or "").strip()
        if not text:
            continue
        for sig_line in text.splitlines():
            cleaned = sig_line.strip()
            if cleaned:
                print(cleaned)
                printed += 1
                break
    return 0 if printed else 1


def build_parser():
    parser = argparse.ArgumentParser(prog="sym.py")
    parser.add_argument("--root", help="repository root (default: discover .git or workspace.blood)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    list_cmd = sub.add_parser("list", help="list symbols in one file")
    list_cmd.add_argument("file")
    list_cmd.add_argument("--filter", default="")
    list_cmd.add_argument("--kind", default="")

    show_cmd = sub.add_parser("show", help="print symbol bodies")
    show_cmd.add_argument("names", nargs="+")
    show_cmd.add_argument("--file", default="")
    show_cmd.add_argument("--pair", action="store_true")
    show_cmd.add_argument("--max-lines", type=int, default=250)
    show_cmd.add_argument("--offset", type=int, default=0)
    show_cmd.add_argument("--map", default="")

    at_cmd = sub.add_parser("at", help="symbol enclosing a line")
    at_cmd.add_argument("file")
    at_cmd.add_argument("line", type=int)

    callers_cmd = sub.add_parser("callers", help="lines that call NAME(")
    callers_cmd.add_argument("name")
    callers_cmd.add_argument("--path", action="append", default=[])

    slice_cmd = sub.add_parser("slice", help="print numbered line ranges")
    slice_cmd.add_argument("args", nargs=argparse.REMAINDER)

    api_cmd = sub.add_parser("api", help="Blood stdlib and workspace signatures")
    api_cmd.add_argument("keywords", nargs="+")
    return parser


def extract_root(argv):
    root = None
    out = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--root" and i + 1 < len(argv):
            root = argv[i + 1]
            i += 2
            continue
        if arg.startswith("--root="):
            root = arg.split("=", 1)[1]
            i += 1
            continue
        out.append(arg)
        i += 1
    return root, out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root_arg, argv = extract_root(argv)
    # Drop a leading "--" left by some callers. argparse remainder keeps it.
    parser = build_parser()
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else 2
    cwd = Path.cwd()
    if root_arg or ns.root:
        root = Path(root_arg or ns.root).expanduser()
        if not root.is_absolute():
            root = (cwd / root).resolve()
        else:
            root = root.resolve()
    else:
        root = discover_root(cwd)
    if ns.cmd == "list":
        return cmd_list(root, cwd, ns.file, ns.filter, ns.kind)
    if ns.cmd == "show":
        return cmd_show(
            root,
            cwd,
            ns.names,
            ns.file,
            ns.pair,
            ns.max_lines,
            ns.offset,
            ns.map,
        )
    if ns.cmd == "at":
        return cmd_at(root, cwd, ns.file, ns.line)
    if ns.cmd == "callers":
        return cmd_callers(root, cwd, ns.name, ns.path)
    if ns.cmd == "slice":
        args = list(ns.args)
        if args and args[0] == "--":
            args = args[1:]
        return cmd_slice(root, cwd, args)
    if ns.cmd == "api":
        return cmd_api(ns.keywords)
    return die(f"unknown command: {ns.cmd}")


if __name__ == "__main__":
    sys.exit(main())
