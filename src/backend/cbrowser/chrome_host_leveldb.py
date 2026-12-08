"""Pure-Python read-only LevelDB (WAL + SSTable/Snappy), LocalStorage, and IndexedDB parser."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .next_core.chrome_import_bundle import (
    REASON_INVALID_SOURCE,
    REASON_UNSUPPORTED_TYPE,
)

_SSTABLE_FOOTER_MAGIC = b"\x57\xfb\x80\x8b\x24\x75\x47\xdb"
_LOG_BLOCK_SIZE = 32768
_LOG_HEADER_SIZE = 7
_KTYPE_DELETION = 0
_KTYPE_VALUE = 1


class LevelDbParseError(ValueError):
    """Raised when a LevelDB file or record fails structural validation."""

    def __init__(self, message: str, *, reason: str = REASON_INVALID_SOURCE) -> None:
        super().__init__(message)
        self.reason = reason


def _read_varint(buf: bytes, offset: int) -> tuple[int, int]:
    shift = 0
    result = 0
    pos = offset
    while pos < len(buf):
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7
        if shift > 70:
            raise LevelDbParseError("varint overflow", reason=REASON_INVALID_SOURCE)
    raise LevelDbParseError("truncated varint", reason=REASON_INVALID_SOURCE)


def _read_length_prefixed(buf: bytes, offset: int) -> tuple[bytes, int]:
    length, pos = _read_varint(buf, offset)
    end = pos + length
    if end > len(buf):
        raise LevelDbParseError("truncated length-prefixed slice", reason=REASON_INVALID_SOURCE)
    return buf[pos:end], end


def snappy_decompress(data: bytes) -> bytes:
    """Decompress raw Snappy block bytes (LevelDB SSTable compression format)."""
    if not data:
        return b""
    expected_len, pos = _read_varint(data, 0)
    out = bytearray()
    n = len(data)
    while pos < n:
        tag = data[pos]
        pos += 1
        kind = tag & 0x03
        if kind == 0:
            lit_len = (tag >> 2) + 1
            if lit_len > 60:
                extra_bytes = lit_len - 60
                if pos + extra_bytes > n:
                    raise LevelDbParseError("truncated snappy literal length")
                lit_len = int.from_bytes(data[pos : pos + extra_bytes], "little") + 1
                pos += extra_bytes
            if pos + lit_len > n:
                raise LevelDbParseError("truncated snappy literal payload")
            out.extend(data[pos : pos + lit_len])
            pos += lit_len
        elif kind == 1:
            if pos >= n:
                raise LevelDbParseError("truncated snappy 1-byte copy")
            copy_len = 4 + ((tag >> 2) & 0x07)
            offset = ((tag & 0xE0) << 3) | data[pos]
            pos += 1
            _snappy_copy(out, offset, copy_len)
        elif kind == 2:
            if pos + 2 > n:
                raise LevelDbParseError("truncated snappy 2-byte copy")
            copy_len = 1 + (tag >> 2)
            offset = int.from_bytes(data[pos : pos + 2], "little")
            pos += 2
            _snappy_copy(out, offset, copy_len)
        else:
            if pos + 4 > n:
                raise LevelDbParseError("truncated snappy 4-byte copy")
            copy_len = 1 + (tag >> 2)
            offset = int.from_bytes(data[pos : pos + 4], "little")
            pos += 4
            _snappy_copy(out, offset, copy_len)
    if len(out) != expected_len:
        raise LevelDbParseError("snappy uncompressed length mismatch")
    return bytes(out)


def _snappy_copy(out: bytearray, offset: int, length: int) -> None:
    if offset <= 0 or offset > len(out):
        raise LevelDbParseError("invalid snappy copy offset")
    if offset >= length:
        start = len(out) - offset
        out.extend(out[start : start + length])
    else:
        for _ in range(length):
            out.append(out[-offset])


def _read_sstable_block(raw_file: bytes, offset: int, size: int) -> bytes:
    if offset < 0 or offset + size + 5 > len(raw_file):
        raise LevelDbParseError("sstable block out of bounds")
    payload = raw_file[offset : offset + size]
    compression = raw_file[offset + size]
    if compression == 0:
        return payload
    if compression == 1:
        return snappy_decompress(payload)
    raise LevelDbParseError(
        f"unsupported sstable block compression={compression}",
        reason=REASON_UNSUPPORTED_TYPE,
    )


def _iter_sstable_block_entries(block: bytes) -> list[tuple[bytes, bytes]]:
    if len(block) < 4:
        raise LevelDbParseError("truncated sstable data block")
    num_restarts = struct.unpack_from("<I", block, len(block) - 4)[0]
    restarts_offset = len(block) - 4 - num_restarts * 4
    if restarts_offset < 0:
        raise LevelDbParseError("corrupt sstable restart array")
    pos = 0
    prev_key = b""
    entries: list[tuple[bytes, bytes]] = []
    while pos < restarts_offset:
        shared, pos = _read_varint(block, pos)
        non_shared, pos = _read_varint(block, pos)
        val_len, pos = _read_varint(block, pos)
        if shared > len(prev_key) or pos + non_shared + val_len > restarts_offset:
            raise LevelDbParseError("corrupt sstable block entry")
        key = prev_key[:shared] + block[pos : pos + non_shared]
        pos += non_shared
        val = block[pos : pos + val_len]
        pos += val_len
        prev_key = key
        entries.append((key, val))
    return entries


def _read_ldb_file(path: Path) -> list[tuple[bytes, int, int, bytes]]:
    raw = path.read_bytes()
    if len(raw) < 48:
        raise LevelDbParseError(f"{path.name}: sstable smaller than 48-byte footer")
    footer = raw[-48:]
    if footer[-8:] != _SSTABLE_FOOTER_MAGIC:
        raise LevelDbParseError(f"{path.name}: invalid sstable footer magic")
    pos = 0
    _meta_off, pos = _read_varint(footer, pos)
    _meta_sz, pos = _read_varint(footer, pos)
    idx_off, pos = _read_varint(footer, pos)
    idx_sz, _ = _read_varint(footer, pos)
    index_block = _read_sstable_block(raw, idx_off, idx_sz)
    out: list[tuple[bytes, int, int, bytes]] = []
    for _sep_key, handle in _iter_sstable_block_entries(index_block):
        b_off, hpos = _read_varint(handle, 0)
        b_sz, _ = _read_varint(handle, hpos)
        data_block = _read_sstable_block(raw, b_off, b_sz)
        for internal_key, val in _iter_sstable_block_entries(data_block):
            if len(internal_key) < 8:
                raise LevelDbParseError("corrupt sstable internal key")
            trailer = struct.unpack_from("<Q", internal_key, len(internal_key) - 8)[0]
            val_type = trailer & 0xFF
            seq = trailer >> 8
            out.append((internal_key[:-8], seq, val_type, val))
    return out


def _collect_wal_batches(raw: bytes, filename: str) -> list[bytes]:
    batches: list[bytes] = []
    pending = bytearray()
    block_off = 0
    n = len(raw)
    while block_off < n:
        block_end = min(block_off + _LOG_BLOCK_SIZE, n)
        pos = block_off
        while pos + _LOG_HEADER_SIZE <= block_end:
            length = struct.unpack_from("<H", raw, pos + 4)[0]
            rec_type = raw[pos + 6]
            pos += _LOG_HEADER_SIZE
            if rec_type == 0 and length == 0:
                break
            if pos + length > block_end:
                raise LevelDbParseError(f"{filename}: truncated WAL physical record")
            chunk = raw[pos : pos + length]
            pos += length
            if rec_type == 1:
                pending.clear()
                batches.append(chunk)
            elif rec_type == 2:
                pending = bytearray(chunk)
            elif rec_type == 3:
                pending.extend(chunk)
            elif rec_type == 4:
                pending.extend(chunk)
                batches.append(bytes(pending))
                pending.clear()
            else:
                raise LevelDbParseError(f"{filename}: unknown WAL record type {rec_type}")
        block_off += _LOG_BLOCK_SIZE
    return batches


def _decode_write_batch(batch: bytes, filename: str) -> list[tuple[bytes, int, int, bytes]]:
    if len(batch) < 12:
        raise LevelDbParseError(f"{filename}: truncated WriteBatch header")
    base_seq, count = struct.unpack_from("<QI", batch, 0)
    bpos = 12
    entries: list[tuple[bytes, int, int, bytes]] = []
    for idx in range(count):
        if bpos >= len(batch):
            raise LevelDbParseError(f"{filename}: truncated WriteBatch op")
        op = batch[bpos]
        bpos += 1
        key, bpos = _read_length_prefixed(batch, bpos)
        if op == _KTYPE_VALUE:
            val, bpos = _read_length_prefixed(batch, bpos)
            entries.append((key, base_seq + idx, _KTYPE_VALUE, val))
        elif op == _KTYPE_DELETION:
            entries.append((key, base_seq + idx, _KTYPE_DELETION, b""))
        else:
            raise LevelDbParseError(f"{filename}: unknown WriteBatch op {op}")
    return entries


def _read_wal_log_file(path: Path) -> list[tuple[bytes, int, int, bytes]]:
    entries: list[tuple[bytes, int, int, bytes]] = []
    for batch in _collect_wal_batches(path.read_bytes(), path.name):
        entries.extend(_decode_write_batch(batch, path.name))
    return entries


def read_leveldb_live_entries(leveldb_dir: Path) -> dict[bytes, bytes]:
    """Read live key/value pairs from a LevelDB directory snapshot (.ldb + .log)."""
    all_ops: list[tuple[bytes, int, int, bytes]] = []
    files = sorted(leveldb_dir.iterdir())
    for item in files:
        if item.suffix == ".ldb" or item.suffix == ".sst":
            all_ops.extend(_read_ldb_file(item))
        elif item.suffix == ".log":
            all_ops.extend(_read_wal_log_file(item))
    latest: dict[bytes, tuple[int, int, bytes]] = {}
    for key, seq, val_type, val in all_ops:
        prev = latest.get(key)
        if prev is None or seq >= prev[0]:
            latest[key] = (seq, val_type, val)
    return {
        key: val
        for key, (_seq, val_type, val) in latest.items()
        if val_type == _KTYPE_VALUE
    }


def _decode_ls_text(raw: bytes, *, context: str) -> str:
    if not raw:
        return ""
    enc_tag = raw[0]
    payload = raw[1:]
    if enc_tag == 0:
        try:
            return payload.decode("utf-16-le")
        except UnicodeDecodeError as exc:
            raise LevelDbParseError(f"invalid UTF-16LE in {context}") from exc
    if enc_tag == 1:
        try:
            return payload.decode("utf-8")
        except UnicodeDecodeError:
            return payload.decode("latin-1")
    raise LevelDbParseError(f"unsupported LocalStorage string encoding {enc_tag}", reason=REASON_UNSUPPORTED_TYPE)


def extract_local_storage(leveldb_dir: Path) -> tuple[list[dict[str, str]], list[str]]:
    """Extract LocalStorage key/value items from a snapshotted LevelDB directory."""
    if not leveldb_dir.is_dir():
        return [], []
    try:
        live = read_leveldb_live_entries(leveldb_dir)
    except LevelDbParseError as exc:
        return [], [exc.reason]
    records: list[dict[str, str]] = []
    failures: list[str] = []
    for raw_key, raw_val in sorted(live.items()):
        if not raw_key.startswith(b"_"):
            continue
        sep = raw_key.find(b"\x00", 1)
        if sep <= 1:
            failures.append(REASON_INVALID_SOURCE)
            continue
        try:
            origin = raw_key[1:sep].decode("utf-8").rstrip("/")
            if "^" in origin or not origin.startswith(("http://", "https://")):
                continue
            item_key = _decode_ls_text(raw_key[sep + 1 :], context="localStorage key")
            item_val = _decode_ls_text(raw_val, context="localStorage value")
            records.append({"origin": origin, "key": item_key, "value": item_val})
        except LevelDbParseError as exc:
            failures.append(exc.reason)
        except UnicodeDecodeError:
            failures.append(REASON_INVALID_SOURCE)
    return records, failures


def origin_from_idb_dir_name(dir_name: str) -> str | None:
    """Convert ``https_example.com_0.indexeddb.leveldb`` -> ``https://example.com``."""
    stem = dir_name
    for suffix in (".indexeddb.leveldb", ".leveldb"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    first = stem.find("_")
    last = stem.rfind("_")
    if first <= 0 or last <= first:
        return None
    scheme = stem[:first].lower()
    host = stem[first + 1 : last]
    port_text = stem[last + 1 :]
    if scheme not in {"http", "https"} or not host or not port_text.isdigit():
        return None
    port = int(port_text)
    if port == 0:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def _decode_utf16be_len(buf: bytes, pos: int) -> tuple[str, int]:
    char_len, pos = _read_varint(buf, pos)
    byte_len = char_len * 2
    if pos + byte_len > len(buf):
        raise LevelDbParseError("truncated UTF-16BE string")
    return buf[pos : pos + byte_len].decode("utf-16-be"), pos + byte_len


def _decode_idb_key_prefix(buf: bytes) -> tuple[int, int, int, int]:
    if not buf:
        raise LevelDbParseError("empty IndexedDB key")
    hdr = buf[0]
    db_len = ((hdr >> 5) & 0x07) + 1
    os_len = ((hdr >> 2) & 0x07) + 1
    idx_len = (hdr & 0x03) + 1
    pos = 1
    if pos + db_len + os_len + idx_len > len(buf):
        raise LevelDbParseError("truncated IndexedDB KeyPrefix")
    db_id = int.from_bytes(buf[pos : pos + db_len], "little", signed=True)
    pos += db_len
    os_id = int.from_bytes(buf[pos : pos + os_len], "little", signed=True)
    pos += os_len
    idx_id = int.from_bytes(buf[pos : pos + idx_len], "little", signed=True)
    pos += idx_len
    return db_id, os_id, idx_id, pos


def _decode_idb_key_path(raw: bytes) -> str | None:
    if len(raw) < 3 or raw[0] != 0:
        return None
    if raw[1] == 0 and raw[2] == 1:
        pos = 3
    elif raw[1] == 1:
        pos = 2
    else:
        return None
    text, _ = _decode_utf16be_len(raw, pos)
    return text or None


@dataclass
class _V8Cursor:
    buf: bytes
    pos: int = 0

    def u8(self) -> int:
        if self.pos >= len(self.buf):
            raise LevelDbParseError("unexpected EOF in V8 value", reason=REASON_INVALID_SOURCE)
        b = self.buf[self.pos]
        self.pos += 1
        return b

    def read(self, n: int) -> bytes:
        if self.pos + n > len(self.buf):
            raise LevelDbParseError("unexpected EOF reading V8 bytes", reason=REASON_INVALID_SOURCE)
        out = self.buf[self.pos : self.pos + n]
        self.pos += n
        return out

    def varint(self) -> int:
        val, self.pos = _read_varint(self.buf, self.pos)
        return val

    def zigzag32(self) -> int:
        u = self.varint()
        return (u >> 1) ^ -(u & 1)


def decode_blink_v8_value(raw: bytes) -> Any:
    """Decode Chromium Blink/V8 SerializedScriptValue into JSON-compatible Python data."""
    if not raw:
        raise LevelDbParseError("empty IndexedDB record payload")
    # Chromium IndexedDB prefixes each record value with a varint record version.
    _rec_ver, start = _read_varint(raw, 0)
    cur = _V8Cursor(raw, start)
    # V8 version tag: 0xFF <varint v8_version>
    if cur.u8() != 0xFF:
        raise LevelDbParseError("missing V8 serialization header", reason=REASON_UNSUPPORTED_TYPE)
    _v8_ver = cur.varint()
    # Blink trailer offset header (Chrome 110+): 0xFE <uint64 offset> <uint32 size>
    if cur.pos < len(cur.buf) and cur.buf[cur.pos] == 0xFE:
        cur.u8()
        cur.read(12)
    # Optional Blink wire version tag: 0xFF <varint blink_version>
    if cur.pos + 1 < len(cur.buf) and cur.buf[cur.pos] == 0xFF:
        cur.u8()
        _blink_ver = cur.varint()
    return _read_v8_item(cur)


_V8_CONST_TAGS: dict[int, Any] = {
    ord("_"): None,
    ord("0"): None,
    ord("T"): True,
    ord("F"): False,
}


def _read_v8_object(cur: _V8Cursor) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    while True:
        peek = cur.buf[cur.pos] if cur.pos < len(cur.buf) else -1
        if peek == 0x00:
            cur.u8()
            continue
        if peek == ord("{"):
            cur.u8()
            expected_props = cur.varint()
            if len(obj) != expected_props:
                raise LevelDbParseError("object property count mismatch")
            return obj
        key = _read_v8_item(cur)
        val = _read_v8_item(cur)
        obj[str(key)] = val


def _read_v8_array(cur: _V8Cursor) -> list[Any]:
    length = cur.varint()
    items: list[Any] = [_read_v8_item(cur) for _ in range(length)]
    while True:
        peek = cur.buf[cur.pos] if cur.pos < len(cur.buf) else -1
        if peek == 0x00:
            cur.u8()
            continue
        if peek == ord("$"):
            cur.u8()
            _num_props = cur.varint()
            _expected_len = cur.varint()
            return items
        # Extra own named properties on arrays are unsupported for JSON list transport.
        raise LevelDbParseError("unsupported property on IndexedDB array", reason=REASON_UNSUPPORTED_TYPE)


def _read_v8_item(cur: _V8Cursor) -> Any:
    tag = cur.u8()
    while tag == 0x00:
        tag = cur.u8()
    if tag in _V8_CONST_TAGS:
        return _V8_CONST_TAGS[tag]
    if tag == ord("I"):
        return cur.zigzag32()
    if tag == ord("U"):
        return cur.varint()
    if tag == ord("N"):
        val = struct.unpack("<d", cur.read(8))[0]
        if not math.isfinite(val):
            raise LevelDbParseError("non-finite float in IndexedDB", reason=REASON_UNSUPPORTED_TYPE)
        return val
    if tag in (ord('"'), ord("c"), ord("S")):
        enc = {ord('"'): "latin-1", ord("c"): "utf-16-le", ord("S"): "utf-8"}[tag]
        return cur.read(cur.varint()).decode(enc)
    if tag == ord("o"):
        return _read_v8_object(cur)
    if tag == ord("A"):
        return _read_v8_array(cur)
    raise LevelDbParseError(
        f"unsupported V8 serialization tag 0x{tag:02x}",
        reason=REASON_UNSUPPORTED_TYPE,
    )


@dataclass
class _IndexedDbMeta:
    name: str
    stores: dict[int, str] = field(default_factory=dict)
    key_paths: dict[int, str] = field(default_factory=dict)
    rows: dict[int, list[Any]] = field(default_factory=dict)


def _apply_store_metadata(
    dbs: dict[int, _IndexedDbMeta],
    db_id: int,
    pos: int,
    key: bytes,
    val: bytes,
    failures: list[str],
) -> None:
    if pos + 2 >= len(key) or key[pos] != 0x32:
        return
    try:
        store_id, mpos = _read_varint(key, pos + 1)
        if mpos >= len(key):
            return
        if key[mpos] == 0:
            dbs[db_id].stores[store_id] = val.decode("utf-16-be")
        elif key[mpos] == 1:
            kp = _decode_idb_key_path(val)
            if kp:
                dbs[db_id].key_paths[store_id] = kp
    except (LevelDbParseError, UnicodeDecodeError):
        failures.append(REASON_INVALID_SOURCE)


def _register_idb_name(
    dbs: dict[int, _IndexedDbMeta],
    pos: int,
    key: bytes,
    val: bytes,
    failures: list[str],
) -> None:
    if pos >= len(key) or key[pos] != 0xC9:
        return
    try:
        _orig, npos = _decode_utf16be_len(key, pos + 1)
        db_name, _ = _decode_utf16be_len(key, npos)
        target_db_id, _ = _read_varint(val, 0)
        dbs.setdefault(target_db_id, _IndexedDbMeta(name=db_name))
    except (LevelDbParseError, UnicodeDecodeError):
        failures.append(REASON_INVALID_SOURCE)


def _collect_idb_metadata(
    live: dict[bytes, bytes],
) -> tuple[dict[int, _IndexedDbMeta], list[str]]:
    dbs: dict[int, _IndexedDbMeta] = {}
    failures: list[str] = []
    meta_entries: list[tuple[int, int, int, int, bytes, bytes]] = []
    for key, val in sorted(live.items()):
        try:
            db_id, os_id, idx_id, pos = _decode_idb_key_prefix(key)
        except LevelDbParseError:
            continue
        meta_entries.append((db_id, os_id, idx_id, pos, key, val))

    for db_id, os_id, idx_id, pos, key, val in meta_entries:
        if db_id == 0 and os_id == 0 and idx_id == 0:
            _register_idb_name(dbs, pos, key, val, failures)

    for db_id, os_id, idx_id, pos, key, val in meta_entries:
        if db_id > 0 and db_id in dbs and os_id == 0 and idx_id == 0:
            _apply_store_metadata(dbs, db_id, pos, key, val, failures)
    return dbs, failures


def _collect_idb_records(
    live: dict[bytes, bytes],
    dbs: dict[int, _IndexedDbMeta],
) -> list[str]:
    failures: list[str] = []
    for key, val in sorted(live.items()):
        try:
            db_id, os_id, idx_id, _pos = _decode_idb_key_prefix(key)
        except LevelDbParseError:
            continue
        if db_id <= 0 or os_id <= 0 or idx_id != 1:
            continue
        db = dbs.get(db_id)
        if db is None or os_id not in db.stores:
            failures.append(REASON_INVALID_SOURCE)
            continue
        try:
            db.rows.setdefault(os_id, []).append(decode_blink_v8_value(val))
        except LevelDbParseError as exc:
            failures.append(exc.reason)
    return failures


def extract_indexed_db_dir(idb_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Extract IndexedDB databases/stores/records from one *.indexeddb.leveldb snapshot."""
    origin = origin_from_idb_dir_name(idb_dir.name)
    if origin is None:
        return [], [REASON_INVALID_SOURCE]
    try:
        live = read_leveldb_live_entries(idb_dir)
    except LevelDbParseError as exc:
        return [], [exc.reason]
    dbs, failures = _collect_idb_metadata(live)
    failures.extend(_collect_idb_records(live, dbs))

    records: list[dict[str, Any]] = []
    for db in dbs.values():
        for store_id, store_name in sorted(db.stores.items()):
            rows = db.rows.get(store_id)
            if not rows:
                continue
            key_path = db.key_paths.get(store_id)
            if not key_path and not (isinstance(rows[0], dict) and "id" in rows[0]):
                failures.extend([REASON_UNSUPPORTED_TYPE] * len(rows))
                continue
            records.append(
                {
                    "origin": origin,
                    "name": db.name,
                    "store": store_name,
                    "key_path": key_path or "id",
                    "records": rows,
                }
            )
    return records, failures


def extract_indexed_db_root(indexed_db_root: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Extract all IndexedDB origins under a Chrome profile's ``IndexedDB`` folder."""
    if not indexed_db_root.is_dir():
        return [], []
    all_records: list[dict[str, Any]] = []
    all_failures: list[str] = []
    for child in sorted(indexed_db_root.iterdir()):
        if not child.is_dir() or not child.name.endswith(".indexeddb.leveldb"):
            continue
        if origin_from_idb_dir_name(child.name) is None:
            continue
        recs, fails = extract_indexed_db_dir(child)
        all_records.extend(recs)
        all_failures.extend(fails)
    return all_records, all_failures
