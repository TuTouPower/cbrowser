"""Pure stdlib image header dimension parser shared across site adapters."""

from __future__ import annotations

import struct

_SOF_MARKERS = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)


def _positive_dims(width: int, height: int) -> tuple[int, int] | None:
    return (width, height) if width > 0 and height > 0 else None


def _parse_webp_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 25:
        return None
    chunk = data[12:16]
    if chunk == b"VP8X" and len(data) >= 30:
        w = 1 + int.from_bytes(data[24:27], "little")
        h = 1 + int.from_bytes(data[27:30], "little")
        return _positive_dims(w, h)
    if chunk == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
        w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
        h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
        return _positive_dims(w, h)
    if chunk == b"VP8L" and data[20] == 0x2F:
        bits = struct.unpack("<I", data[21:25])[0]
        return _positive_dims((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
    return None


def _next_jpeg_marker(data: bytes, idx: int) -> tuple[int, int] | None:
    n = len(data)
    while idx < n and data[idx] != 0xFF:
        idx += 1
    while idx < n and data[idx] == 0xFF:
        idx += 1
    if idx >= n:
        return None
    return (data[idx], idx + 1)


def _parse_jpeg_dimensions(data: bytes) -> tuple[int, int] | None:
    idx, n = 2, len(data)
    while idx + 1 < n:
        found = _next_jpeg_marker(data, idx)
        if found is None:
            return None
        marker, idx = found
        if marker in (0xD9, 0xDA):
            return None
        if marker in (0xD8, 0x00, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if idx + 2 > n:
            return None
        seg_len = struct.unpack(">H", data[idx : idx + 2])[0]
        if seg_len < 2 or idx + seg_len > n:
            return None
        if marker in _SOF_MARKERS and idx + 7 <= n:
            h, w = struct.unpack(">HH", data[idx + 3 : idx + 7])
            return _positive_dims(w, h)
        idx += seg_len
    return None


def looks_like_image(data: bytes) -> bool:
    """Return True when ``data`` starts with PNG, JPEG, GIF, or WebP magic bytes."""
    webp = len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return (
        data.startswith(b"\x89PNG\r\n\x1a\n")
        or data.startswith(b"\xff\xd8\xff")
        or data.startswith((b"GIF87a", b"GIF89a"))
        or webp
    )


def parse_image_dimensions(data: bytes) -> tuple[int, int] | None:
    """Parse ``(width, height)`` from PNG, JPEG, GIF, or WebP headers."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24 and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        return _positive_dims(w, h)
    if data.startswith((b"GIF87a", b"GIF89a")) and len(data) >= 10:
        w, h = struct.unpack("<HH", data[6:10])
        return _positive_dims(w, h)
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _parse_webp_dimensions(data)
    if data.startswith(b"\xff\xd8\xff"):
        return _parse_jpeg_dimensions(data)
    return None
