"""Capture the Profile's isolated X11 display, including browser chrome."""

from __future__ import annotations

import asyncio
import io
import logging
import re
import sys
from collections.abc import Callable
from pathlib import Path

from cbrowser.preview import (
    CAPTURE_INTERVAL_SEC,
    JPEG_QUALITY,
    PREVIEW_WIDTH,
    PreviewMeta,
    PreviewPolicy,
    commit_preview,
    read_policy,
)
from cbrowser.runtime_agent.protocol import utc_now_iso
from PIL import Image, ImageGrab

logger = logging.getLogger("cbrowser.runtime_agent.preview_capture")
PREVIEW_MOUNT_DIR = Path("/data/preview")
Capture = Callable[[str], tuple[bytes, tuple[int, int]]]


def capture_display(display: str) -> tuple[bytes, tuple[int, int]]:
    # Explicit X display disables Pillow's desktop-helper fallback. Never
    # allow an absent display to fall through to a macOS host screenshot.
    if not isinstance(display, str) or re.fullmatch(r":\d+(?:\.\d+)?", display) is None:
        raise ValueError("Preview requires an explicit local X11 display")
    if sys.platform != "linux":
        raise RuntimeError("Preview capture requires the isolated Linux display")
    with ImageGrab.grab(xdisplay=display) as image:
        size = (
            PREVIEW_WIDTH,
            max(1, round(image.height * PREVIEW_WIDTH / image.width)),
        )
        with (
            image.convert("RGB").resize(size, Image.Resampling.BILINEAR) as thumbnail,
            io.BytesIO() as output,
        ):
            thumbnail.save(output, "JPEG", quality=JPEG_QUALITY)
            return output.getvalue(), size


class _BitStream:
    """JPEG entropy-coded segment bit reader with FF00 byte unstuffing."""

    def __init__(self, data: bytes, pos: int) -> None:
        self.data = data
        self.pos = pos
        self.length = len(data)
        self.buf = 0
        self.cnt = 0
        self.marker: int | None = None

    def _next_raw_byte(self) -> int:
        if self.pos >= self.length:
            raise EOFError("Truncated JPEG bitstream")
        b = self.data[self.pos]
        self.pos += 1
        return b

    def _next_entropy_byte(self) -> int:
        if self.marker is not None:
            raise EOFError("Marker encountered inside entropy data")
        b = self._next_raw_byte()
        if b != 0xFF:
            return b
        nxt = self._next_raw_byte()
        while nxt == 0xFF:
            nxt = self._next_raw_byte()
        if nxt == 0x00:
            return 0xFF
        self.marker = nxt
        raise EOFError(f"Marker 0x{nxt:02x} encountered before expected MCU end")

    def read_bit(self) -> int:
        if self.cnt == 0:
            self.buf = self._next_entropy_byte()
            self.cnt = 8
        self.cnt -= 1
        return (self.buf >> self.cnt) & 1

    def read_bits(self, count: int) -> int:
        val = 0
        for _ in range(count):
            val = (val << 1) | self.read_bit()
        return val

    def decode_huffman(self, table: dict[tuple[int, int], int]) -> int:
        code = 0
        for bits in range(1, 17):
            code = (code << 1) | self.read_bit()
            sym = table.get((bits, code))
            if sym is not None:
                return sym
        raise ValueError("Invalid Huffman code in JPEG scan")

    def consume_restart_marker(self, expected_idx: int) -> None:
        # Discard unused padding bits in the current byte, then match RSTm.
        self.cnt = 0
        self.buf = 0
        expected_marker = 0xD0 + (expected_idx % 8)
        if self.marker is not None:
            found = self.marker
            self.marker = None
            if found != expected_marker:
                raise ValueError("Missing/mismatched JPEG restart marker")
            return
        b = self._next_raw_byte()
        while b == 0xFF:
            b = self._next_raw_byte()
        # Note: loop above guarantees b != 0xFF when preceded by 0xFF;
        # wait for exact 0xFF 0xDm when first byte wasn't 0xFF:
        raise ValueError("Expected JPEG restart marker not found")

    def consume_restart_marker_strict(self, expected_idx: int) -> None:
        self.cnt = 0
        self.buf = 0
        expected_marker = 0xD0 + (expected_idx % 8)
        if self.marker is not None:
            found = self.marker
            self.marker = None
            if found != expected_marker:
                raise ValueError("Mismatched JPEG restart marker")
            return
        if self._next_raw_byte() != 0xFF:
            raise ValueError("Missing 0xFF prefix for JPEG restart marker")
        nxt = self._next_raw_byte()
        while nxt == 0xFF:
            nxt = self._next_raw_byte()
        if nxt != expected_marker:
            raise ValueError("Mismatched JPEG restart marker")

    def finish_scan(self) -> int:
        """Align to byte boundary after all MCUs and return the trailing marker."""
        if self.cnt > 0:
            pad_mask = (1 << self.cnt) - 1
            if (self.buf & pad_mask) != pad_mask:
                # Non-1 padding can happen in valid encoders; don't reject on pad bits
                pass
        self.cnt = 0
        self.buf = 0
        if self.marker is not None:
            found = self.marker
            self.marker = None
            return found
        b = self._next_raw_byte()
        if b != 0xFF:
            raise ValueError("Unexpected trailing entropy data past expected MCUs")
        nxt = self._next_raw_byte()
        while nxt == 0xFF:
            nxt = self._next_raw_byte()
        return nxt


def _parse_dht(
    payload: bytes, tables: dict[tuple[int, int], dict[tuple[int, int], int]]
) -> None:
    off = 0
    total = len(payload)
    while off < total:
        if off + 17 > total:
            raise ValueError("Truncated DHT segment")
        tc_th = payload[off]
        tc = (tc_th >> 4) & 0x0F
        th = tc_th & 0x0F
        off += 1
        lengths = payload[off : off + 16]
        off += 16
        sym_count = sum(lengths)
        if off + sym_count > total:
            raise ValueError("Truncated DHT symbols")
        symbols = payload[off : off + sym_count]
        off += sym_count
        lut: dict[tuple[int, int], int] = {}
        code = 0
        idx = 0
        for bit_len in range(1, 17):
            for _ in range(lengths[bit_len - 1]):
                lut[(bit_len, code)] = symbols[idx]
                idx += 1
                code += 1
            code <<= 1
        tables[(tc, th)] = lut


def _verify_jpeg_bitstream(jpeg: bytes, expected_size: tuple[int, int]) -> bool:
    """Verify JPEG marker chain and exact Huffman/MCU completeness in-process."""
    if len(jpeg) < 128 or not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
        return False
    pos = 2
    n = len(jpeg)
    huff_tables: dict[tuple[int, int], dict[tuple[int, int], int]] = {}
    sof_kind: int | None = None
    width = 0
    height = 0
    components: dict[int, tuple[int, int]] = {}
    restart_interval = 0
    seen_scan = False
    while pos < n:
        if jpeg[pos] != 0xFF:
            return False
        while pos < n and jpeg[pos] == 0xFF:
            pos += 1
        if pos >= n:
            return False
        marker = jpeg[pos]
        pos += 1
        if marker == 0xD9:
            return seen_scan and pos == n
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0xD8 or pos + 2 > n:
            return False
        seg_len = int.from_bytes(jpeg[pos : pos + 2], "big")
        if seg_len < 2 or pos + seg_len > n:
            return False
        seg = jpeg[pos + 2 : pos + seg_len]
        pos += seg_len
        if marker == 0xC4:
            try:
                _parse_dht(seg, huff_tables)
            except ValueError:
                return False
        elif marker == 0xDD:
            if len(seg) != 2:
                return False
            restart_interval = int.from_bytes(seg, "big")
        elif marker in (0xC0, 0xC1, 0xC2):
            if len(seg) < 6:
                return False
            precision = seg[0]
            height = int.from_bytes(seg[1:3], "big")
            width = int.from_bytes(seg[3:5], "big")
            nf = seg[5]
            if precision != 8 or (width, height) != expected_size or len(seg) != 6 + 3 * nf:
                return False
            components.clear()
            for i in range(nf):
                cid = seg[6 + 3 * i]
                hv = seg[6 + 3 * i + 1]
                components[cid] = ((hv >> 4) & 0x0F, hv & 0x0F)
                if components[cid][0] <= 0 or components[cid][1] <= 0:
                    return False
            sof_kind = marker
        elif marker == 0xDA:
            if sof_kind is None or not components or len(seg) < 1:
                return False
            ns = seg[0]
            if ns == 0 or len(seg) != 1 + 2 * ns + 3:
                return False
            scan_comps: list[tuple[int, int, int]] = []
            for i in range(ns):
                cs = seg[1 + 2 * i]
                td_ta = seg[1 + 2 * i + 1]
                if cs not in components:
                    return False
                scan_comps.append((cs, (td_ta >> 4) & 0x0F, td_ta & 0x0F))
            ss, se, ah_al = seg[1 + 2 * ns], seg[2 + 2 * ns], seg[3 + 2 * ns]
            seen_scan = True
            if sof_kind in (0xC0, 0xC1) and ss == 0 and se == 63 and ah_al == 0:
                max_h = max(h for h, _ in components.values())
                max_v = max(v for _, v in components.values())
                if ns == 1:
                    cs, td, ta = scan_comps[0]
                    h_c, v_c = components[cs]
                    cw = (width * h_c + max_h - 1) // max_h
                    ch = (height * v_c + max_v - 1) // max_v
                    total_mcus = ((cw + 7) // 8) * ((ch + 7) // 8)
                    mcu_blocks = [(td, ta)]
                else:
                    mcus_x = (width + 8 * max_h - 1) // (8 * max_h)
                    mcus_y = (height + 8 * max_v - 1) // (8 * max_v)
                    total_mcus = mcus_x * mcus_y
                    mcu_blocks = []
                    for cs, td, ta in scan_comps:
                        h_c, v_c = components[cs]
                        for _ in range(h_c * v_c):
                            mcu_blocks.append((td, ta))
                bs = _BitStream(jpeg, pos)
                try:
                    for mcu_idx in range(total_mcus):
                        for td, ta in mcu_blocks:
                            dc_tbl = huff_tables.get((0, td))
                            ac_tbl = huff_tables.get((1, ta))
                            if dc_tbl is None or ac_tbl is None:
                                return False
                            cat = bs.decode_huffman(dc_tbl)
                            if cat > 11:
                                return False
                            if cat:
                                bs.read_bits(cat)
                            k = 1
                            while k < 64:
                                rs = bs.decode_huffman(ac_tbl)
                                if rs == 0x00:
                                    break
                                run = rs >> 4
                                size = rs & 0x0F
                                if size == 0:
                                    if run != 15:
                                        return False
                                    k += 16
                                    continue
                                k += run + 1
                                if k > 64 or size > 10:
                                    return False
                                bs.read_bits(size)
                        if (
                            restart_interval > 0
                            and (mcu_idx + 1) % restart_interval == 0
                            and mcu_idx + 1 < total_mcus
                        ):
                            bs.consume_restart_marker_strict(mcu_idx // restart_interval)
                    next_marker = bs.finish_scan()
                except (EOFError, ValueError):
                    return False
                if next_marker == 0xD9:
                    return bs.pos == n
                # Multi-scan baseline: rewind 2 bytes to parse the next marker.
                pos = bs.pos - 2
            else:
                # Progressive scan: advance to next real non-stuffing non-RST marker.
                idx = pos
                found_marker = None
                while idx < n - 1:
                    if jpeg[idx] == 0xFF:
                        nxt = jpeg[idx + 1]
                        if nxt == 0x00 or (0xD0 <= nxt <= 0xD7):
                            idx += 2
                            continue
                        if nxt == 0xFF:
                            idx += 1
                            continue
                        found_marker = nxt
                        break
                    idx += 1
                if found_marker is None:
                    return False
                pos = idx
    return False


def valid_frame(jpeg: bytes, size: tuple[int, int]) -> bool:
    if size[0] != PREVIEW_WIDTH or size[1] <= 0 or not _verify_jpeg_bitstream(jpeg, size):
        return False
    try:
        with Image.open(io.BytesIO(jpeg)) as image:
            if image.format != "JPEG" or image.size != size:
                return False
            image.load()
            return True
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


class PreviewCaptureLoop:
    def __init__(
        self,
        data_root: Path | str,
        display: str,
        instance_id: str,
        *,
        capture: Capture = capture_display,
        require_interest: bool = False,
    ) -> None:
        self.directory = Path(data_root)
        self.display = display
        self.capture = capture
        self.instance_id = instance_id
        self._policy: PreviewPolicy | None = None
        self._require_interest = require_interest
        self._interest_active = not require_interest
        self.last_captured_at: str | None = None
        self.error_count = 0
        self._wake = asyncio.Event()

    @property
    def policy(self) -> PreviewPolicy | None:
        return self._policy

    @property
    def interest_active(self) -> bool:
        return self._interest_active

    def set_interest(self, active: bool) -> None:
        """t113 AC-003: toggle per-Profile preview interest without mutating DB policy."""
        self._interest_active = bool(active)
        if self._interest_active:
            self._wake.set()

    def set_policy(
        self,
        *,
        enabled: bool,
        epoch: int,
        runtime_instance_id: str | None,
    ) -> None:
        if self._policy is not None and epoch < self._policy.epoch:
            return
        self._policy = PreviewPolicy(
            enabled=enabled,
            epoch=epoch,
            runtime_instance_id=runtime_instance_id,
        )
        self._wake.set()

    async def capture_once(self) -> None:
        current = read_policy(self.directory)
        # The instance-bound policy file is durable, but an explicit control
        # message can be newer (e.g. capture_preview=False before a file
        # rewrite) or a file can be newer after a lost control delivery.
        # Select by epoch; on an equal epoch prefer the explicit control
        # message so an operator disable always wins.
        if self._policy is None:
            policy = current
        elif current is None or self._policy.epoch > current.epoch:
            policy = self._policy
        elif current.epoch > self._policy.epoch:
            # A newer durable epoch, including an enable after an older
            # in-memory revoke, is the current authority.
            policy = current
        elif not current.enabled:
            # Equal epoch: disable is fail-closed from either source.
            policy = current
        else:
            policy = self._policy
        if (
            self._policy is not None
            and policy is self._policy
            and (current is None or current.epoch < self._policy.epoch)
        ):
            # commit_preview verifies the instance-bound file. A newer control
            # message whose file has not landed cannot be committed; wait for
            # the authority to catch up instead of capturing and dropping.
            logger.warning(
                "Preview policy file lags control epoch: memory=%s file=%s",
                self._policy.epoch,
                None if current is None else current.epoch,
            )
            return
        # Explicit disable (`capture_preview=False` -> policy.enabled=False)
        # ALWAYS overrides preview interest. When `require_interest` is set,
        # live capture also requires active per-Profile preview interest.
        if (
            policy is None
            or not policy.enabled
            or policy.runtime_instance_id != self.instance_id
            or (self._require_interest and not self._interest_active)
        ):
            return
        jpeg, size = await asyncio.to_thread(self.capture, self.display)
        if not await asyncio.to_thread(valid_frame, jpeg, size):
            logger.warning("Preview frame rejected: error_type=invalid_jpeg")
            return
        meta = PreviewMeta(
            captured_at=utc_now_iso(),
            runtime_instance_id=self.instance_id,
            policy_epoch=policy.epoch,
        )
        if commit_preview(self.directory, jpeg, meta, policy):
            self.last_captured_at = meta.captured_at

    async def run(self) -> None:
        while True:
            try:
                await self.capture_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep the capture loop alive with redacted diagnostics
                self.error_count += 1
                logger.debug(
                    "Preview capture failed: error_type=%s failures=%d",
                    type(exc).__name__,
                    self.error_count,
                )
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=CAPTURE_INTERVAL_SEC)
                self._wake.clear()
            except TimeoutError:
                pass
