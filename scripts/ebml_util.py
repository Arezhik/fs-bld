#!/usr/bin/env python3
"""Pure-Python EBML VINT, element id, and tree helpers.

The walker recognizes the Matroska master elements used by mkclean parity
diffs. Truncated and malformed input becomes elements with flags set; it does
not raise. `decode_vint` and `decode_id` still raise `EbmlError` for a buffer
that ends inside a header.
"""

from __future__ import annotations

from dataclasses import dataclass, field


class EbmlError(Exception):
    """Base error for a VINT or element-id header that cannot be decoded."""


class TruncatedEbml(EbmlError):
    """The buffer ended before a VINT or element id was complete."""


class MalformedEbml(EbmlError):
    """The leading byte is not a valid EBML width marker."""


@dataclass(frozen=True)
class Vint:
    value: int | None
    width: int
    unknown: bool


@dataclass
class Element:
    id: int
    name: str
    offset: int
    size: int | None
    unknown_size: bool
    data_offset: int
    end: int
    payload: bytes
    children: list[Element] = field(default_factory=list)
    truncated: bool = False
    malformed: bool = False


# Names and tree levels for the masters the parity probe has to explain.
# Level 0 is a file-level element. An unknown-size master stops before the
# next element whose level is less than or equal to its own.
NAMES = {
    0x1A45DFA3: "EBML",
    0x18538067: "Segment",
    0x114D9B74: "SeekHead",
    0x1549A966: "Info",
    0x1654AE6B: "Tracks",
    0xAE: "TrackEntry",
    0x1F43B675: "Cluster",
    0x1C53BB6B: "Cues",
    0xBB: "CuePoint",
    0x1043A770: "Chapters",
    0x1254C367: "Tags",
    0x4282: "DocType",
    0x4286: "EBMLVersion",
    0x4287: "EBMLReadVersion",
    0x42F7: "EBMLMaxIDLength",
    0x42F2: "EBMLMaxSizeLength",
    0x4285: "DocTypeVersion",
    0x4281: "DocTypeReadVersion",
    0xEC: "Void",
    0xBF: "CRC32",
    0xA3: "SimpleBlock",
    0xA1: "Block",
    0xA0: "BlockGroup",
    0xE7: "Timestamp",
    0xD7: "TrackNumber",
    0x73C5: "TrackUID",
    0x83: "TrackType",
    0x86: "CodecID",
    0x2AD7B1: "TimestampScale",
    0x4DBB: "Seek",
    0x53AB: "SeekID",
    0x53AC: "SeekPosition",
    0xB7: "CueTrackPositions",
    0xB3: "CueTime",
    0xF7: "CueTrack",
    0xF1: "CueClusterPosition",
}

MASTERS = {
    0x1A45DFA3,
    0x18538067,
    0x114D9B74,
    0x1549A966,
    0x1654AE6B,
    0xAE,
    0x1F43B675,
    0x1C53BB6B,
    0xBB,
    0x1043A770,
    0x1254C367,
}

LEVELS = {
    0x1A45DFA3: 0,
    0x18538067: 0,
    0x114D9B74: 1,
    0x1549A966: 1,
    0x1654AE6B: 1,
    0x1F43B675: 1,
    0x1C53BB6B: 1,
    0x1043A770: 1,
    0x1254C367: 1,
    0xAE: 2,
    0xBB: 2,
}


def vint_width(first: int) -> int | None:
    mask = 0x80
    for width in range(1, 9):
        if first & mask:
            return width
        mask >>= 1
    return None


def encode_size(value: int, width: int | None = None) -> bytes:
    """Encode a finite EBML size. All-ones values stay reserved for unknown."""
    if value < 0:
        raise ValueError("negative size")
    if width is None:
        width = 1
        while width < 8 and value > (1 << (7 * width)) - 2:
            width += 1
    if width < 1 or width > 8:
        raise ValueError("bad vint width")
    if value > (1 << (7 * width)) - 2:
        raise ValueError("size does not fit")
    marker = 1 << (7 * width)
    return (value | marker).to_bytes(width, "big")


def encode_unknown_size(width: int = 1) -> bytes:
    """Unknown-size VINT. Width 1, 2, and 8 are 0xFF, 0x7FFF, and 0x01FFFFFFFFFFFFFF."""
    if width < 1 or width > 8:
        raise ValueError("bad vint width")
    marker = 1 << (7 * width)
    mask = (1 << (7 * width)) - 1
    return (marker | mask).to_bytes(width, "big")


def decode_vint(data: bytes, offset: int = 0) -> Vint:
    if offset < 0 or offset >= len(data):
        raise TruncatedEbml("truncated vint")
    width = vint_width(data[offset])
    if width is None:
        raise MalformedEbml("invalid vint")
    if offset + width > len(data):
        raise TruncatedEbml("truncated vint")
    mask = (1 << (7 * width)) - 1
    number = int.from_bytes(data[offset : offset + width], "big") & mask
    if number == mask:
        return Vint(None, width, True)
    return Vint(number, width, False)


def encode_id(element_id: int) -> bytes:
    """Encode a canonical EBML id, marker bit included."""
    if element_id <= 0 or element_id > 0x1FFFFFFF:
        raise ValueError(f"bad element id {element_id}")
    for width in range(1, 5):
        if element_id >= (1 << (8 * width)):
            continue
        first = element_id >> (8 * (width - 1))
        marker = 1 << (8 - width)
        above = (0xFF << (9 - width)) & 0xFF
        if (first & marker) and not (first & above):
            return element_id.to_bytes(width, "big")
    raise ValueError(f"id 0x{element_id:X} is not a canonical EBML id")


def decode_id(data: bytes, offset: int = 0) -> tuple[int, int]:
    if offset < 0 or offset >= len(data):
        raise TruncatedEbml("truncated id")
    width = vint_width(data[offset])
    if width is None or width > 4:
        raise MalformedEbml("invalid id")
    if offset + width > len(data):
        raise TruncatedEbml("truncated id")
    return int.from_bytes(data[offset : offset + width], "big"), width


def encode_uint(value: int) -> bytes:
    """Shortest big-endian EBML unsigned integer. Zero is a single 0x00."""
    if value < 0:
        raise ValueError("negative uint")
    if value == 0:
        return b"\x00"
    return value.to_bytes((value.bit_length() + 7) // 8, "big")


def encode_element(
    element_id: int,
    payload: bytes,
    *,
    unknown_size: bool = False,
    size_width: int | None = None,
) -> bytes:
    header = encode_id(element_id)
    if unknown_size:
        size = encode_unknown_size(1 if size_width is None else size_width)
    else:
        size = encode_size(len(payload), size_width)
    return header + size + payload


def name_of(element_id: int, *, truncated: bool = False, malformed: bool = False) -> str:
    if element_id == 0 and malformed:
        return "malformed"
    if element_id == 0 and truncated:
        return "truncated"
    return NAMES.get(element_id, f"0x{element_id:X}")


def _bad(
    data: bytes,
    pos: int,
    end: int,
    *,
    truncated: bool,
    malformed: bool,
    element_id: int = 0,
    advance: int = 1,
) -> tuple[Element, int]:
    stop = end if truncated else min(end, pos + max(advance, 1))
    if stop <= pos:
        stop = min(end, pos + 1)
    payload = data[pos:stop]
    element = Element(
        id=element_id,
        name=name_of(element_id, truncated=truncated, malformed=malformed),
        offset=pos,
        size=None,
        unknown_size=False,
        data_offset=pos,
        end=stop,
        payload=payload,
        truncated=truncated,
        malformed=malformed,
    )
    return element, stop


def _parse_range(
    data: bytes,
    start: int,
    end: int,
    parent_level: int,
    *,
    stop_for_level: bool,
) -> tuple[list[Element], int]:
    elements: list[Element] = []
    pos = start
    while pos < end:
        if stop_for_level and pos < end:
            try:
                peeked, _width = decode_id(data, pos)
            except EbmlError:
                peeked = None
            if peeked is not None:
                level = LEVELS.get(peeked)
                if level is not None and level <= parent_level:
                    break
        element, new_pos = _read_element(data, pos, end)
        elements.append(element)
        if new_pos <= pos:
            break
        pos = new_pos
        if element.malformed and not element.truncated:
            break
    return elements, pos


def _read_element(data: bytes, pos: int, end: int) -> tuple[Element, int]:
    try:
        element_id, id_width = decode_id(data, pos)
    except TruncatedEbml:
        return _bad(data, pos, end, truncated=True, malformed=False)
    except MalformedEbml:
        return _bad(data, pos, end, truncated=False, malformed=True)
    size_at = pos + id_width
    try:
        size = decode_vint(data, size_at)
    except TruncatedEbml:
        element, stop = _bad(
            data,
            pos,
            end,
            truncated=True,
            malformed=False,
            element_id=element_id,
        )
        return element, stop
    except MalformedEbml:
        return _bad(
            data,
            pos,
            end,
            truncated=False,
            malformed=True,
            element_id=element_id,
            advance=id_width + 1,
        )
    data_offset = size_at + size.width
    if size.unknown:
        if element_id in MASTERS:
            level = LEVELS.get(element_id, 1)
            children, child_end = _parse_range(
                data,
                data_offset,
                end,
                level,
                stop_for_level=True,
            )
        else:
            children = []
            child_end = end
        payload = data[data_offset:child_end]
        element = Element(
            id=element_id,
            name=name_of(element_id),
            offset=pos,
            size=None,
            unknown_size=True,
            data_offset=data_offset,
            end=max(child_end, data_offset),
            payload=payload,
            children=children,
        )
        return element, element.end
    declared = data_offset + (size.value or 0)
    actual = declared if declared <= end else end
    truncated = declared > end
    payload = data[data_offset:actual]
    children: list[Element] = []
    if element_id in MASTERS and data_offset < actual:
        children, _child_end = _parse_range(
            data,
            data_offset,
            actual,
            LEVELS.get(element_id, 1),
            stop_for_level=False,
        )
    element = Element(
        id=element_id,
        name=name_of(element_id),
        offset=pos,
        size=size.value,
        unknown_size=False,
        data_offset=data_offset,
        end=actual if actual > pos else min(end, pos + 1),
        payload=payload,
        children=children,
        truncated=truncated,
    )
    return element, element.end


def parse(data: bytes) -> list[Element]:
    """Walk every top-level element. Masters are expanded in place."""
    if not data:
        return []
    elements, _pos = _parse_range(data, 0, len(data), -1, stop_for_level=False)
    return elements


def _chain(elements: list[Element], offset: int) -> list[Element]:
    for element in elements:
        if element.offset <= offset < element.end:
            return [element, *_chain(element.children, offset)]
    return []


def element_path(data: bytes, offset: int) -> str:
    """Path of the element containing `offset`.

    The outermost name has no suffix. Nested elements use `@0x` offsets,
    for example `Segment > Cluster@0x120 > SimpleBlock@0x134`.
    """
    if not data or offset < 0 or offset >= len(data):
        return "EOF"
    chain = _chain(parse(data), offset)
    if not chain:
        return "EOF"
    parts = [chain[0].name]
    for element in chain[1:]:
        parts.append(f"{element.name}@0x{element.offset:x}")
    return " > ".join(parts)


def hex_context(data: bytes, offset: int, radius: int = 8) -> str:
    """Hex window around `offset`. The focused byte is wrapped in brackets."""
    if not data:
        return ""
    if offset < 0:
        offset = 0
    if offset >= len(data):
        start = max(0, len(data) - radius)
        end = len(data)
        focus = None
    else:
        start = max(0, offset - radius)
        end = min(len(data), offset + radius + 1)
        focus = offset
    parts: list[str] = []
    for index in range(start, end):
        token = f"{data[index]:02x}"
        if index == focus:
            token = f"[{token}]"
        parts.append(token)
    return " ".join(parts)
