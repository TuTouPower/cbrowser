"""Guest sandbox daemon running inside the pre-warmed Zygote container.

Provides the real Linux execution primitives for the clean-slate single-sandbox architecture:
- Pre-warmed Xvfb + Openbox display initialization (eliminating per-profile X11 cold boot)
- Pure ctypes X11 framebuffer capture with 128x128 CRC32 dirty-tile diffing (0 frames when static)
- Zero-dependency RGBA->PNG thumbnail encoder for 15s live previews
- Real `/proc/<pid>/io` write_bytes monitoring for write-quiescence graceful stop (#14)
- Atomic `nft -f -` kernel egress seal & live hot-refresh (#06)
- GTK3 `/exchange/uploads` bookmark injection & Chromium `Default/Preferences` theme sync
- Length-prefixed Unix Domain Socket protocol streaming binary `CBSF` frames and receiving
  structured CDP input commands (`Input.insertText` / `Input.dispatchKeyEvent` / mouse / wheel)
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import ctypes
import ctypes.util
import json
import logging
import os
import select
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import zlib
from contextlib import suppress
from pathlib import Path
from typing import Any

from .cdp_rpc import open_cdp_websocket, ws_cdp_call
from .linux_sandbox_driver import (
    dom_button_to_x11_button,
    dom_code_to_x11_keysym,
    render_nftables_atomic_ruleset,
    render_openbox_rc_xml,
    render_profile_fontconfig_xml,
    sync_chromium_theme_preferences,
    translate_structured_input_to_cdp,
    unicode_char_to_x11_keysym,
)
from .sandbox_types import EgressRuleSet
from .surface_stream import (
    DirtyRect,
    SurfaceSessionController,
    encode_audio_packet,
    encode_surface_packet,
)

logger = logging.getLogger("cbrowser.next_core.guest_daemon")

_FRAME_LEN_STRUCT = struct.Struct("!BI")  # kind (1=JSON, 2=CBSF, 3=CBAU), length
KIND_JSON = 1
KIND_CBSF = 2
KIND_CBAU = 3


def encode_rgba_to_png(rgba: bytes, width: int, height: int) -> bytes:
    """Zero-dependency pure-Python RGBA -> PNG encoder for live profile thumbnails."""
    if len(rgba) != width * height * 4:
        raise ValueError(f"RGBA length mismatch: expected {width * height * 4}, got {len(rgba)}")

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + ctype + data + struct.pack("!I", crc)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 6, 0, 0, 0)
    stride = width * 4
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter type 0 (None)
        start = y * stride
        rows.extend(rgba[start : start + stride])
    idat = zlib.compress(bytes(rows), level=3)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


_CHROMIUM_SINGLETON_FILES = ("SingletonLock", "SingletonCookie", "SingletonSocket")


def cleanup_stale_chromium_singleton_locks(user_data_dir: Path) -> list[str]:
    """Remove stale Chromium ProcessSingleton symlinks left by previous container hostnames."""
    removed: list[str] = []
    if not user_data_dir.is_dir():
        return removed
    for name in _CHROMIUM_SINGLETON_FILES:
        target = user_data_dir / name
        if target.is_symlink() or target.exists():
            try:
                target.unlink()
                removed.append(name)
            except OSError:
                pass
    return removed


def write_gtk3_upload_bookmark(
    home_dir: Path,
    upload_dir: Path = Path("/exchange/uploads"),
    download_dir: Path = Path("/exchange/downloads"),
) -> Path:
    """Register `/exchange/uploads` and `/exchange/downloads` in GTK3 bookmarks."""
    bm_path = home_dir / ".config" / "gtk-3.0" / "bookmarks"
    bm_path.parent.mkdir(parents=True, exist_ok=True)
    lines = bm_path.read_text(encoding="utf-8").splitlines() if bm_path.is_file() else []
    for entry in (f"file://{upload_dir.as_posix()} Uploads", f"file://{download_dir.as_posix()} Downloads"):
        if entry not in lines:
            lines.append(entry)
    bm_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return bm_path


def read_proc_write_bytes(pid: int) -> int:
    """Read Linux `/proc/<pid>/io` write_bytes counter (returns 0 if unavailable)."""
    io_path = Path(f"/proc/{pid}/io")
    if not io_path.is_file():
        return 0
    try:
        for line in io_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("write_bytes:"):
                return int(line.split(":", 1)[1].strip())
    except (OSError, ValueError):
        return 0
    return 0


def apply_nftables_ruleset(nft_script: str) -> None:
    """Atomically load a dual-stack nftables ruleset via `nft -f -`."""
    proc = subprocess.run(
        ["nft", "-f", "-"],
        input=nft_script,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"nftables apply failed (rc={proc.returncode}): {proc.stderr.strip()}")


class TileDiffTracker:
    """Splits full RGBA framebuffers into tiles and emits ONLY changed DirtyRects.

    Guarantees 0 dirty rects (and therefore 0 transmitted bytes) on static screens.
    """

    def __init__(self, width: int, height: int, *, tile_size: int = 128) -> None:
        self.width = width
        self.height = height
        self.tile_size = tile_size
        self._prev_crcs: dict[tuple[int, int], int] = {}

    def diff_rgba(self, rgba: bytes) -> list[DirtyRect]:
        expected = self.width * self.height * 4
        if len(rgba) != expected:
            raise ValueError(f"frame size mismatch: expected {expected}, got {len(rgba)}")
        return self.diff_region_rgba(rgba, 0, 0, self.width, self.height)

    def diff_region_rgba(
        self, rgba: bytes, origin_x: int, origin_y: int, width: int, height: int
    ) -> list[DirtyRect]:
        """Diff only the tiles intersecting a tile-aligned region buffer."""
        expected = width * height * 4
        if len(rgba) != expected:
            raise ValueError(f"region size mismatch: expected {expected}, got {len(rgba)}")
        view = memoryview(rgba)
        dirty: list[DirtyRect] = []
        ts = self.tile_size

        for ty in range(origin_y, origin_y + height, ts):
            th = min(ts, self.height - ty, origin_y + height - ty)
            if th <= 0:
                continue
            for tx in range(origin_x, origin_x + width, ts):
                tw = min(ts, self.width - tx, origin_x + width - tx)
                if tw <= 0:
                    continue
                tile_buf = bytearray(tw * th * 4)
                row_bytes = tw * 4
                for row in range(th):
                    src_off = ((ty - origin_y + row) * width + (tx - origin_x)) * 4
                    dst_off = row * row_bytes
                    tile_buf[dst_off : dst_off + row_bytes] = view[src_off : src_off + row_bytes]
                raw_tile = bytes(tile_buf)
                crc = zlib.crc32(raw_tile) & 0xFFFFFFFF
                key = (tx, ty)
                if self._prev_crcs.get(key) != crc:
                    self._prev_crcs[key] = crc
                    dirty.append(DirtyRect(x=tx, y=ty, width=tw, height=th, raw_rgba=raw_tile))
        return dirty

    def reset(self) -> None:
        self._prev_crcs.clear()


def _damage_tiles(
    rects: list[tuple[int, int, int, int]], width: int, height: int, tile_size: int
) -> set[tuple[int, int]]:
    """Tile origins intersecting any (clamped) damage rect."""
    tiles: set[tuple[int, int]] = set()
    for x, y, w, h in rects:
        x0, y0 = max(0, int(x)), max(0, int(y))
        x1, y1 = min(width, int(x) + int(w)), min(height, int(y) + int(h))
        if x1 <= x0 or y1 <= y0:
            continue
        for ty in range(y0 // tile_size * tile_size, y1, tile_size):
            for tx in range(x0 // tile_size * tile_size, x1, tile_size):
                tiles.add((tx, ty))
    return tiles


def _tile_run_rects(
    tiles: set[tuple[int, int]], width: int, height: int, tile_size: int
) -> list[tuple[int, int, int, int]]:
    """Per-row contiguous tile runs as pixel rects, sorted by (y, x).

    Reading per run keeps scattered small changes from degenerating
    into one whole-screen bounding-box read.
    """
    rows: dict[int, list[int]] = {}
    for tx, ty in tiles:
        rows.setdefault(ty, []).append(tx)
    runs: list[tuple[int, int, int, int]] = []
    for ty in sorted(rows):
        txs = sorted(rows[ty])
        run_start = prev = txs[0]
        for tx in txs[1:] + [None]:  # type: ignore[list-item]
            if tx is None or tx != prev + tile_size:
                run_end = prev + min(tile_size, width - prev)
                runs.append((run_start, ty, run_end - run_start, min(tile_size, height - ty)))
                run_start = tx
            prev = tx if tx is not None else prev
    return runs


class _XImageStruct(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("xoffset", ctypes.c_int),
        ("format", ctypes.c_int),
        ("data", ctypes.c_void_p),
        ("byte_order", ctypes.c_int),
        ("bitmap_unit", ctypes.c_int),
        ("bitmap_bit_order", ctypes.c_int),
        ("bitmap_pad", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("bytes_per_line", ctypes.c_int),
        ("bits_per_pixel", ctypes.c_int),
        ("red_mask", ctypes.c_ulong),
        ("green_mask", ctypes.c_ulong),
        ("blue_mask", ctypes.c_ulong),
    ]


class _XDamageNotifyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("drawable", ctypes.c_ulong),
        ("damage", ctypes.c_ulong),
        ("level", ctypes.c_int),
        ("more", ctypes.c_int),
        ("timestamp", ctypes.c_ulong),
        ("area_x", ctypes.c_short),
        ("area_y", ctypes.c_short),
        ("area_w", ctypes.c_ushort),
        ("area_h", ctypes.c_ushort),
        ("geometry_x", ctypes.c_short),
        ("geometry_y", ctypes.c_short),
        ("geometry_w", ctypes.c_ushort),
        ("geometry_h", ctypes.c_ushort),
    ]


class _XDamageEvent(ctypes.Union):
    _fields_ = [("damage", _XDamageNotifyEvent), ("pad", ctypes.c_long * 24)]


class _XWindowAttributes(ctypes.Structure):
    # Field order per Xlib.h XWindowAttributes (map_state after colormap).
    _fields_ = [
        ("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
        ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p),
        ("root", ctypes.c_ulong), ("class_", ctypes.c_int), ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long), ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long), ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", ctypes.c_long * 5),
    ]


class X11FramebufferReader:
    """Real Linux X11 root-window framebuffer reader via ctypes libX11 (BGRA -> RGBA)."""

    def __init__(self, display_name: str, width: int, height: int) -> None:
        self.display_name = display_name
        self.width = width
        self.height = height
        lib_path = ctypes.util.find_library("X11") or "libX11.so.6"
        self._x11 = ctypes.CDLL(lib_path)
        self._x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self._x11.XOpenDisplay.restype = ctypes.c_void_p
        self._x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self._x11.XDefaultRootWindow.restype = ctypes.c_ulong
        self._x11.XGetImage.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_ulong,
            ctypes.c_int,
        ]
        self._x11.XGetImage.restype = ctypes.POINTER(_XImageStruct)
        self._x11.XDestroyImage.argtypes = [ctypes.POINTER(_XImageStruct)]
        self._x11.XDestroyImage.restype = ctypes.c_int
        self._x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self._x11.XCloseDisplay.restype = ctypes.c_int

        self._dpy = self._x11.XOpenDisplay(display_name.encode("ascii"))
        if not self._dpy:
            raise RuntimeError(f"cannot open X11 display {display_name!r}")
        # Non-terminating X error handler (t0391 review f0004): window
        # churn during recursive enumeration can yield BadWindow-class
        # errors, for which the default handler exits the whole process.
        # Record and swallow; callers check status/flags and degrade.
        self._x_error_seen = False

        def _on_x_error(_dpy: Any, _event: Any) -> int:
            self._x_error_seen = True
            return 0

        self._x_error_cb = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(_on_x_error)
        with suppress(Exception):
            self._x11.XSetErrorHandler.argtypes = [ctypes.c_void_p]
            self._x11.XSetErrorHandler(self._x_error_cb)
        self._root = self._x11.XDefaultRootWindow(self._dpy)
        # One Display* is not safe for concurrent libX11 calls without
        # XInitThreads: the capture loop (thread) and one-shot preview
        # reads (to_thread) must serialize here (t0389 review f0002).
        self._read_lock = threading.Lock()
        self._x11.XPending.argtypes = [ctypes.c_void_p]
        self._x11.XPending.restype = ctypes.c_int
        self._x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XDamageEvent)]
        self._x11.XConnectionNumber.argtypes = [ctypes.c_void_p]
        self._x11.XConnectionNumber.restype = ctypes.c_int
        self._x_fd = int(self._x11.XConnectionNumber(self._dpy))
        self._x11.XQueryTree.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
            ctypes.POINTER(ctypes.c_uint),
        ]
        self._x11.XQueryTree.restype = ctypes.c_int
        self._x11.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
        self._x11.XGetWindowAttributes.restype = ctypes.c_int
        self._x11.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        self._x11.XGetWindowProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
            ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
        ]
        self._x11.XGetWindowProperty.restype = ctypes.c_int
        self._x11.XIconifyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
        self._x11.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self._x11.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
        self._x11.XInternAtom.restype = ctypes.c_ulong
        self._x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        self._x11.XFree.argtypes = [ctypes.c_void_p]
        self._x11.XFlush.argtypes = [ctypes.c_void_p]
        self._atom_wm_pid = int(self._x11.XInternAtom(self._dpy, b"_NET_WM_PID", False))
        self._atom_active_window = int(self._x11.XInternAtom(self._dpy, b"_NET_ACTIVE_WINDOW", False))
        # DAMAGE: one RawRectangles object on the root reports every
        # window's draws (incl. reparented browser frames) in root
        # coordinates (s0034/d0061). Unavailable -> full-frame polling.
        self._xdamage: Any = None
        self._damage: int | None = None
        self._damage_event_base = -1
        try:
            xd = ctypes.CDLL(ctypes.util.find_library("Xdamage") or "libXdamage.so.1")
            xd.XDamageQueryExtension.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
            xd.XDamageQueryExtension.restype = ctypes.c_int
            ev_base, _err = ctypes.c_int(), ctypes.c_int()
            if xd.XDamageQueryExtension(self._dpy, ctypes.byref(ev_base), ctypes.byref(_err)):
                xd.XDamageCreate.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
                xd.XDamageCreate.restype = ctypes.c_ulong
                xd.XDamageSubtract.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
                damage = int(xd.XDamageCreate(self._dpy, self._root, 0))
                if damage:
                    self._xdamage = xd
                    self._damage = damage
                    self._damage_event_base = int(ev_base.value)
        except Exception:  # noqa: BLE001 - damage is an optimization, never fatal
            logger.warning("XDamage unavailable; falling back to full-frame polling", exc_info=True)
            self._xdamage = None
            self._damage = None

    @property
    def damage_available(self) -> bool:
        return self._damage is not None

    def poll_damage_rects(self, timeout_sec: float = 0.0) -> list[tuple[int, int, int, int]] | None:
        """Collect root-coordinate damage rects; None when DAMAGE is unusable."""
        if self._damage is None:
            return None
        try:
            rects: list[tuple[int, int, int, int]] = []
            deadline = time.monotonic() + max(0.0, float(timeout_sec))
            ev = _XDamageEvent()
            while True:
                with self._read_lock:
                    while self._x11.XPending(self._dpy) > 0:
                        self._x11.XNextEvent(self._dpy, ctypes.byref(ev))
                        notify = ev.damage
                        if notify.type == self._damage_event_base and notify.damage == self._damage:
                            rects.append((notify.area_x, notify.area_y, notify.area_w, notify.area_h))
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return rects
                select.select([self._x_fd], [], [], min(remaining, 0.01))
        except Exception:  # noqa: BLE001 - degrade to full-frame polling
            logger.warning("XDamage polling failed; disabling damage capture", exc_info=True)
            self._damage = None
            return None

    def subtract_damage(self) -> None:
        if self._damage is None:
            return
        try:
            with self._read_lock:
                self._xdamage.XDamageSubtract(self._dpy, self._damage, None, None)
        except Exception:  # noqa: BLE001
            logger.warning("XDamageSubtract failed; disabling damage capture", exc_info=True)
            self._damage = None

    def capture_rgba(self) -> bytes:
        with self._read_lock:
            return self._capture_region_locked(0, 0, self.width, self.height)

    def capture_rgba_region(self, x: int, y: int, w: int, h: int) -> bytes:
        with self._read_lock:
            return self._capture_region_locked(x, y, w, h)

    def _window_children(self, win: int) -> list[int]:
        root_r, parent_r = ctypes.c_ulong(), ctypes.c_ulong()
        wins = ctypes.POINTER(ctypes.c_ulong)()
        count = ctypes.c_uint()
        status = self._x11.XQueryTree(
            self._dpy, win, ctypes.byref(root_r), ctypes.byref(parent_r), ctypes.byref(wins), ctypes.byref(count)
        )
        if not status:
            # BadWindow-class failure (window destroyed mid-enumeration):
            # the installed error handler swallowed it; treat as no match.
            if wins:
                self._x11.XFree(wins)
            return []
        out: list[int] = []
        if wins:
            arr = ctypes.cast(wins, ctypes.POINTER(ctypes.c_ulong * count.value)).contents
            out = [int(arr[i]) for i in range(count.value)]
            self._x11.XFree(wins)
        return out

    def _window_pid(self, win: int) -> int | None:
        atype, fmt = ctypes.c_ulong(), ctypes.c_int()
        nitems, after = ctypes.c_ulong(), ctypes.c_ulong()
        prop = ctypes.POINTER(ctypes.c_ubyte)()
        try:
            rc = self._x11.XGetWindowProperty(
                self._dpy, win, self._atom_wm_pid, 0, 1, False, 6,
                ctypes.byref(atype), ctypes.byref(fmt), ctypes.byref(nitems), ctypes.byref(after), ctypes.byref(prop),
            )
            if rc != 0 or nitems.value == 0 or not prop:
                return None
            if fmt.value == 32:
                return int(ctypes.cast(prop, ctypes.POINTER(ctypes.c_uint32))[0])
            if fmt.value == 16:
                return int(ctypes.cast(prop, ctypes.POINTER(ctypes.c_uint16))[0])
            if fmt.value == 8:
                return int(prop[0])
            return None
        finally:
            if prop:
                self._x11.XFree(prop)

    def _window_map_state(self, win: int) -> int:
        attrs = _XWindowAttributes()
        rc = self._x11.XGetWindowAttributes(self._dpy, win, ctypes.byref(attrs))
        # -1 sentinel: query failed (e.g. window destroyed) — never
        # confused with a real IsUnmapped(0)/IsUnviewable(1) state.
        return int(attrs.map_state) if rc else -1

    def set_browser_occluded(self, pid: int, occluded: bool) -> bool:
        """Iconify (``occluded``) or restore the browser window owned by ``pid``.

        Occlusion is the t0391 background-rendering mechanism (s0035):
        the compositor stops invalid draws while timers keep running
        at background cadence. All calls serialize on the read lock.
        """
        try:
            with self._read_lock:
                found: list[int] = []
                target: int | None = None

                def _collect_matches(win: int, depth: int) -> bool:
                    if depth > 3:
                        return False
                    matched = False
                    for child in self._window_children(win):
                        if self._window_pid(child) == pid:
                            found.append(child)
                            matched = True
                        if _collect_matches(child, depth + 1):
                            matched = True
                    return matched

                # Iconify the top-level ancestor (the WM frame): picking
                # an arbitrary descendant window does not occlude the page.
                # Restore maps every matching window and activates the
                # deepest (the client), or clicks land on the desktop.
                for top in self._window_children(self._root):
                    found = []
                    if self._window_pid(top) == pid:
                        found.append(top)
                        _collect_matches(top, 0)
                        target = top
                        break
                    if _collect_matches(top, 0):
                        target = top
                        break
                if target is None:
                    return False
                engage_target: int | None = None
                if occluded:
                    self._x11.XIconifyWindow(self._dpy, target, 0)
                    self._x11.XFlush(self._dpy)
                    engage_target = target
                else:
                    # Map the WM frame first: mapping only the client while
                    # its frame is iconic is undone/ignored by the WM.
                    def _map_and_activate() -> None:
                        self._x11.XMapWindow(self._dpy, target)
                        for window_id in found:
                            self._x11.XMapWindow(self._dpy, window_id)
                        ev = _XClientMessageEvent()
                        ev.type = 33  # ClientMessage
                        ev.display = ctypes.cast(self._dpy, ctypes.c_void_p).value
                        ev.window = found[-1]
                        ev.message_type = self._atom_active_window
                        ev.format = 32
                        ev.data[0] = 1
                        ev.data[2] = found[-1]
                        self._x11.XSendEvent(self._dpy, self._root, False, (1 << 20) | (1 << 22), ctypes.byref(ev))
                        # Direct focus so XTest input hits the client window even
                        # before the WM finishes activation (f0006 tail).
                        self._x11.XSetInputFocus(self._dpy, found[-1], 2, 0)
                        self._x11.XFlush(self._dpy)

                    _map_and_activate()
                restore_windows = list(found)
            if engage_target is not None:
                # Engage confirmation (f0008): bounded wait until the frame
                # actually leaves viewable, re-issuing iconify; failure
                # reports not-applied so core keeps its record and retries.
                deadline = time.monotonic() + 0.5
                attempt = 0
                while time.monotonic() < deadline:
                    with self._read_lock:
                        if attempt and attempt % 10 == 0:
                            self._x11.XIconifyWindow(self._dpy, engage_target, 0)
                            self._x11.XFlush(self._dpy)
                        occluded_now = self._window_map_state(engage_target) in (0, 1)
                    if occluded_now:
                        return True
                    attempt += 1
                    time.sleep(0.01)
                logger.warning("browser window engage did not leave viewable within 0.5s")
                return False
            # The WM de-iconifies asynchronously (slower after long
            # occlusion); wait boundedly, re-issuing map/activate, until
            # the client is actually viewable before callers read pixels
            # or dispatch the first interaction (t0391 review f0006).
            deadline = time.monotonic() + 2.0
            client_window = restore_windows[-1]
            attempt = 0
            while time.monotonic() < deadline:
                with self._read_lock:
                    if attempt and attempt % 10 == 0:
                        _map_and_activate()
                    viewable = self._window_map_state(client_window) == 2
                if viewable:
                    return True
                attempt += 1
                time.sleep(0.01)
            logger.warning("browser window restore did not become viewable within 2s")
            return False
        except Exception:  # noqa: BLE001 - occlusion is best-effort optimization
            logger.warning("browser window occlusion toggle failed", exc_info=True)
            return False

    def _capture_region_locked(self, x: int, y: int, w: int, h: int) -> bytes:
        zpixmap = 2
        all_planes = 0xFFFFFFFF
        img_ptr = self._x11.XGetImage(
            self._dpy,
            self._root,
            x,
            y,
            w,
            h,
            all_planes,
            zpixmap,
        )
        if not img_ptr:
            raise RuntimeError("XGetImage failed")
        try:
            img = img_ptr.contents
            raw_bgra = ctypes.string_at(img.data, img.bytes_per_line * img.height)
            out = bytearray(w * h * 4)
            bpp = img.bits_per_pixel // 8
            if bpp == 4 and img.bytes_per_line == w * 4:
                # Fast slice swap BGRA -> RGBA with opaque alpha
                out[0::4] = raw_bgra[2::4]
                out[1::4] = raw_bgra[1::4]
                out[2::4] = raw_bgra[0::4]
                out[3::4] = b"\xff" * (w * h)
            else:
                for row in range(h):
                    row_off = row * img.bytes_per_line
                    dst_row = row * w * 4
                    for col in range(w):
                        px = row_off + col * bpp
                        dx = dst_row + col * 4
                        out[dx] = raw_bgra[px + 2]
                        out[dx + 1] = raw_bgra[px + 1]
                        out[dx + 2] = raw_bgra[px]
                        out[dx + 3] = 255
            return bytes(out)
        finally:
            self._x11.XDestroyImage(img_ptr)

    def close(self) -> None:
        if self._dpy:
            self._x11.XCloseDisplay(self._dpy)
            self._dpy = None


class _XSelectionRequestEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("owner", ctypes.c_ulong),
        ("requestor", ctypes.c_ulong),
        ("selection", ctypes.c_ulong),
        ("target", ctypes.c_ulong),
        ("property", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
    ]


class _XSelectionEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("requestor", ctypes.c_ulong),
        ("selection", ctypes.c_ulong),
        ("target", ctypes.c_ulong),
        ("property", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
    ]


class _XFixesSelectionNotifyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("subtype", ctypes.c_int),
        ("owner", ctypes.c_ulong),
        ("selection", ctypes.c_ulong),
        ("timestamp", ctypes.c_ulong),
        ("selection_timestamp", ctypes.c_ulong),
    ]


class _XEvent(ctypes.Union):
    _fields_ = [
        ("type", ctypes.c_int),
        ("xselectionrequest", _XSelectionRequestEvent),
        ("xselection", _XSelectionEvent),
        ("xfixes_sel", _XFixesSelectionNotifyEvent),
        ("pad", ctypes.c_long * 24),
    ]


class _X11ClipboardBridge:
    """Single-thread X11 CLIPBOARD owner & XFixes selection watcher.

    Owns its own dedicated Display* connection exclusively on its background
    event thread so Xlib is never touched across threads:
    - Answers Chrome's TARGETS / UTF8_STRING / TEXT / STRING requests on paste
    - Listens for external X11 CLIPBOARD updates via XFixesSelectionNotify
      (ignoring self-owned paste windows to prevent echo loops)
    """

    _MAX_CLIPBOARD_BYTES = 1024 * 1024  # 1 MiB cap

    def __init__(
        self,
        display_name: str,
        x11: ctypes.CDLL,
        on_clipboard_change: Any = None,
    ) -> None:
        self._display_name = display_name
        self._x11 = x11
        self._on_clipboard_change = on_clipboard_change
        self._xfixes: ctypes.CDLL | None = None
        xfixes_path = ctypes.util.find_library("Xfixes") or "libXfixes.so.3"
        try:
            xf = ctypes.CDLL(xfixes_path)
            xf.XFixesQueryExtension.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
            xf.XFixesQueryExtension.restype = ctypes.c_int
            xf.XFixesSelectSelectionInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
            self._xfixes = xf
        except OSError:
            self._xfixes = None

        self._wake_r, self._wake_w = os.pipe()
        os.set_blocking(self._wake_r, False)
        self._cmd_lock = threading.Lock()
        self._pending_paste: tuple[bytes, threading.Event, threading.Event] | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._started_ok = False
        self._thread = threading.Thread(target=self._run, name="cbrowser-x11-clip", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)

    def _wake(self) -> None:
        try:
            os.write(self._wake_w, b"\x01")
        except OSError:
            pass

    def _drain_wake(self) -> None:
        while True:
            try:
                if not os.read(self._wake_r, 64):
                    break
            except BlockingIOError:
                break
            except OSError:
                break

    def set_paste_text(self, text: str) -> threading.Event | None:
        if not self._started_ok or self._stop.is_set():
            return None
        ack = threading.Event()
        served = threading.Event()
        with self._cmd_lock:
            self._pending_paste = (text.encode("utf-8"), ack, served)
        self._wake()
        if not ack.wait(timeout=0.5):
            return None
        return served

    def _run(self) -> None:
        x11 = self._x11
        dpy = x11.XOpenDisplay(self._display_name.encode("ascii"))
        if not dpy:
            self._ready.set()
            return

        root = x11.XDefaultRootWindow(dpy)
        win = x11.XCreateSimpleWindow(dpy, root, 0, 0, 1, 1, 0, 0, 0)
        atom_clipboard = x11.XInternAtom(dpy, b"CLIPBOARD", 0)
        atom_targets = x11.XInternAtom(dpy, b"TARGETS", 0)
        atom_utf8 = x11.XInternAtom(dpy, b"UTF8_STRING", 0)
        atom_text = x11.XInternAtom(dpy, b"TEXT", 0)
        atom_string = x11.XInternAtom(dpy, b"STRING", 0)
        atom_atom = x11.XInternAtom(dpy, b"ATOM", 0)
        atom_timestamp = x11.XInternAtom(dpy, b"TIMESTAMP", 0)
        atom_incr = x11.XInternAtom(dpy, b"INCR", 0)
        atom_read_prop = x11.XInternAtom(dpy, b"CBROWSER_CLIP_READ", 0)

        xfixes_ev_base: int | None = None
        if self._xfixes is not None:
            ev_b = ctypes.c_int()
            err_b = ctypes.c_int()
            if self._xfixes.XFixesQueryExtension(dpy, ctypes.byref(ev_b), ctypes.byref(err_b)):
                xfixes_ev_base = int(ev_b.value)
                self._xfixes.XFixesSelectSelectionInput(dpy, win, atom_clipboard, 1 | 2 | 4)
        x11.XSync(dpy, 0)

        x_fd = int(x11.XConnectionNumber(dpy))
        paste_data = b""
        served_ev: threading.Event | None = None

        self._started_ok = True
        self._ready.set()
        ev = _XEvent()

        try:
            while not self._stop.is_set():
                # Process any pending paste ownership command first
                pending_cmd = None
                with self._cmd_lock:
                    if self._pending_paste is not None:
                        pending_cmd = self._pending_paste
                        self._pending_paste = None
                if pending_cmd is not None:
                    paste_data, ack_ev, served_ev = pending_cmd
                    x11.XSetSelectionOwner(dpy, atom_clipboard, win, 0)
                    x11.XSync(dpy, 0)
                    ack_ev.set()

                while x11.XPending(dpy) > 0:
                    x11.XNextEvent(dpy, ctypes.byref(ev))
                    if ev.type == 30:  # SelectionRequest
                        req = ev.xselectionrequest
                        resp = _XEvent()
                        resp.xselection.type = 31  # SelectionNotify
                        resp.xselection.display = req.display
                        resp.xselection.requestor = req.requestor
                        resp.xselection.selection = req.selection
                        resp.xselection.target = req.target
                        resp.xselection.time = req.time
                        prop = req.property if req.property else req.target
                        if req.target == atom_targets:
                            arr = (ctypes.c_ulong * 5)(atom_targets, atom_timestamp, atom_utf8, atom_text, atom_string)
                            x11.XChangeProperty(dpy, req.requestor, prop, atom_atom, 32, 0, arr, 5)
                            resp.xselection.property = prop
                        elif req.target == atom_timestamp:
                            ts_arr = (ctypes.c_ulong * 1)(0)
                            x11.XChangeProperty(dpy, req.requestor, prop, atom_timestamp, 32, 0, ts_arr, 1)
                            resp.xselection.property = prop
                        elif req.target in (atom_utf8, atom_text, atom_string) and paste_data:
                            buf = ctypes.create_string_buffer(paste_data, len(paste_data))
                            x11.XChangeProperty(dpy, req.requestor, prop, req.target, 8, 0, buf, len(paste_data))
                            resp.xselection.property = prop
                            if served_ev is not None:
                                served_ev.set()
                        else:
                            resp.xselection.property = 0
                        x11.XSendEvent(dpy, req.requestor, 0, 0, ctypes.byref(resp))
                        x11.XFlush(dpy)
                    elif ev.type == 29:  # SelectionClear
                        paste_data = b""
                        served_ev = None
                    elif xfixes_ev_base is not None and ev.type == xfixes_ev_base:
                        xs = ev.xfixes_sel
                        if xs.subtype == 0 and xs.owner and xs.owner != win and xs.selection == atom_clipboard:
                            x11.XConvertSelection(dpy, atom_clipboard, atom_utf8, atom_read_prop, win, 0)
                            x11.XFlush(dpy)
                    elif ev.type == 31:  # SelectionNotify (answer to our XConvertSelection)
                        sel_ev = ev.xselection
                        if sel_ev.selection != atom_clipboard:
                            continue
                        if sel_ev.property == 0:
                            if sel_ev.target == atom_utf8:
                                x11.XConvertSelection(dpy, atom_clipboard, atom_string, atom_read_prop, win, 0)
                                x11.XFlush(dpy)
                            continue
                        atype = ctypes.c_ulong()
                        afmt = ctypes.c_int()
                        nitems = ctypes.c_ulong()
                        bytes_after = ctypes.c_ulong()
                        data_ptr = ctypes.c_void_p()
                        rc = x11.XGetWindowProperty(
                            dpy,
                            win,
                            sel_ev.property,
                            0,
                            self._MAX_CLIPBOARD_BYTES // 4,
                            1,
                            0,
                            ctypes.byref(atype),
                            ctypes.byref(afmt),
                            ctypes.byref(nitems),
                            ctypes.byref(bytes_after),
                            ctypes.byref(data_ptr),
                        )
                        text_out = ""
                        if rc == 0 and data_ptr.value:
                            try:
                                if atype.value != atom_incr and afmt.value == 8 and not bytes_after.value and nitems.value > 0:
                                    raw = ctypes.string_at(data_ptr.value, nitems.value)
                                    enc = "latin-1" if atype.value == atom_string else "utf-8"
                                    text_out = raw.decode(enc, errors="replace")
                            finally:
                                x11.XFree(data_ptr)
                        if text_out and self._on_clipboard_change is not None:
                            self._on_clipboard_change(text_out)

                if x11.XPending(dpy) > 0:
                    continue
                with self._cmd_lock:
                    if self._pending_paste is not None:
                        continue
                readable, _, _ = select.select([x_fd, self._wake_r], [], [], 0.25)
                if self._wake_r in readable:
                    self._drain_wake()
        finally:
            with suppress(Exception):
                x11.XDestroyWindow(dpy, win)
                x11.XCloseDisplay(dpy)

    def close(self) -> None:
        self._stop.set()
        self._wake()
        self._thread.join(timeout=1.0)
        for fd in (self._wake_r, self._wake_w):
            with suppress(OSError):
                os.close(fd)


class X11InputInjector:
    """Real desktop-level X11 XTest pointer, wheel, keyboard & Unicode KeySym injector (`libXtst`)."""

    _SCRATCH_KEYCODE = 247

    def __init__(
        self,
        display_name: str,
        width: int,
        height: int,
        *,
        on_clipboard_change: Any = None,
    ) -> None:
        self.display_name = display_name
        self.width = width
        self.height = height
        x11_path = ctypes.util.find_library("X11") or "libX11.so.6"
        xtst_path = ctypes.util.find_library("Xtst") or "libXtst.so.6"
        self._x11 = ctypes.CDLL(x11_path)
        self._xtst = ctypes.CDLL(xtst_path)

        self._x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self._x11.XOpenDisplay.restype = ctypes.c_void_p
        self._x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self._x11.XCloseDisplay.restype = ctypes.c_int
        self._x11.XConnectionNumber.argtypes = [ctypes.c_void_p]
        self._x11.XConnectionNumber.restype = ctypes.c_int
        self._x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self._x11.XDefaultRootWindow.restype = ctypes.c_ulong
        self._x11.XCreateSimpleWindow.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_ulong,
            ctypes.c_ulong,
        ]
        self._x11.XCreateSimpleWindow.restype = ctypes.c_ulong
        self._x11.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self._x11.XDestroyWindow.restype = ctypes.c_int
        self._x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        self._x11.XInternAtom.restype = ctypes.c_ulong
        self._x11.XSetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
        self._x11.XSetSelectionOwner.restype = ctypes.c_int
        self._x11.XConvertSelection.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
        ]
        self._x11.XConvertSelection.restype = ctypes.c_int
        self._x11.XGetWindowProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_long,
            ctypes.c_long,
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self._x11.XGetWindowProperty.restype = ctypes.c_int
        self._x11.XFree.argtypes = [ctypes.c_void_p]
        self._x11.XFree.restype = ctypes.c_int
        self._x11.XChangeProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_int,
        ]
        self._x11.XChangeProperty.restype = ctypes.c_int
        self._x11.XSendEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_long,
            ctypes.POINTER(_XEvent),
        ]
        self._x11.XSendEvent.restype = ctypes.c_int
        self._x11.XPending.argtypes = [ctypes.c_void_p]
        self._x11.XPending.restype = ctypes.c_int
        self._x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XEvent)]
        self._x11.XNextEvent.restype = ctypes.c_int
        self._x11.XFlush.argtypes = [ctypes.c_void_p]
        self._x11.XFlush.restype = ctypes.c_int
        self._x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self._x11.XSync.restype = ctypes.c_int
        self._x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self._x11.XKeysymToKeycode.restype = ctypes.c_ubyte
        self._x11.XChangeKeyboardMapping.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.c_int,
        ]
        self._x11.XChangeKeyboardMapping.restype = ctypes.c_int

        self._xtst.XTestFakeMotionEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        self._xtst.XTestFakeMotionEvent.restype = ctypes.c_int
        self._xtst.XTestFakeButtonEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        self._xtst.XTestFakeButtonEvent.restype = ctypes.c_int
        self._xtst.XTestFakeKeyEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        self._xtst.XTestFakeKeyEvent.restype = ctypes.c_int

        self._dpy = self._x11.XOpenDisplay(display_name.encode("ascii"))
        if not self._dpy:
            raise RuntimeError(f"cannot open X11 display for XTest: {display_name!r}")
        self._dpy_lock = threading.Lock()
        self._held_keycodes: dict[str, int] = {}
        self._clip_bridge = _X11ClipboardBridge(
            display_name,
            self._x11,
            on_clipboard_change=on_clipboard_change,
        )

    def _clamp(self, x: int, y: int) -> tuple[int, int]:
        return (
            max(0, min(self.width - 1, int(x))),
            max(0, min(self.height - 1, int(y))),
        )

    def _tap_unicode_keysym(self, keysym: int) -> None:
        ks_arr = (ctypes.c_ulong * 1)(keysym)
        self._x11.XChangeKeyboardMapping(self._dpy, self._SCRATCH_KEYCODE, 1, ks_arr, 1)
        self._x11.XSync(self._dpy, 0)
        self._xtst.XTestFakeKeyEvent(self._dpy, self._SCRATCH_KEYCODE, 1, 0)
        self._xtst.XTestFakeKeyEvent(self._dpy, self._SCRATCH_KEYCODE, 0, 0)
        self._x11.XSync(self._dpy, 0)

    def dispatch(
        self,
        kind: str,
        *,
        code: str = "",
        key: str = "",
        text: str = "",
        x: int = 0,
        y: int = 0,
        delta_x: float = 0.0,
        delta_y: float = 0.0,
    ) -> bool:
        with self._dpy_lock:
            return self._dispatch_unlocked(
                kind,
                code=code,
                key=key,
                text=text,
                x=x,
                y=y,
                delta_x=delta_x,
                delta_y=delta_y,
            )

    def _dispatch_unlocked(
        self,
        kind: str,
        *,
        code: str = "",
        key: str = "",
        text: str = "",
        x: int = 0,
        y: int = 0,
        delta_x: float = 0.0,
        delta_y: float = 0.0,
    ) -> bool:
        if not self._dpy:
            return False
        cx, cy = self._clamp(x, y)
        if kind == "pointer_move":
            self._xtst.XTestFakeMotionEvent(self._dpy, -1, cx, cy, 0)
            self._x11.XFlush(self._dpy)
            return True
        if kind in {"pointer_down", "pointer_up"}:
            btn = dom_button_to_x11_button(code)
            self._xtst.XTestFakeMotionEvent(self._dpy, -1, cx, cy, 0)
            self._xtst.XTestFakeButtonEvent(self._dpy, btn, 1 if kind == "pointer_down" else 0, 0)
            self._x11.XFlush(self._dpy)
            return True
        if kind == "wheel":
            self._xtst.XTestFakeMotionEvent(self._dpy, -1, cx, cy, 0)
            if abs(delta_y) > 0.01:
                vbtn = 5 if delta_y > 0 else 4
                steps = max(1, min(8, round(abs(delta_y) / 60.0) or 1))
                for _ in range(steps):
                    self._xtst.XTestFakeButtonEvent(self._dpy, vbtn, 1, 0)
                    self._xtst.XTestFakeButtonEvent(self._dpy, vbtn, 0, 0)
            if abs(delta_x) > 0.01:
                hbtn = 7 if delta_x > 0 else 6
                steps = max(1, min(8, round(abs(delta_x) / 60.0) or 1))
                for _ in range(steps):
                    self._xtst.XTestFakeButtonEvent(self._dpy, hbtn, 1, 0)
                    self._xtst.XTestFakeButtonEvent(self._dpy, hbtn, 0, 0)
            self._x11.XFlush(self._dpy)
            return True
        if kind in {"key_down", "key_up"}:
            ks = dom_code_to_x11_keysym(code, "") or dom_code_to_x11_keysym(code, key)
            if ks is None:
                return False
            kc = int(self._x11.XKeysymToKeycode(self._dpy, ks))
            if kc == 0 and kind == "key_down" and len(key) == 1:
                uks = unicode_char_to_x11_keysym(key)
                if uks is not None and ord(key) <= 0xFFFF:
                    self._tap_unicode_keysym(uks)
                    return True
                return False
            if kc == 0:
                return False
            if kind == "key_down":
                self._held_keycodes[code] = kc
            else:
                self._held_keycodes.pop(code, None)
            self._xtst.XTestFakeKeyEvent(self._dpy, kc, 1 if kind == "key_down" else 0, 0)
            self._x11.XFlush(self._dpy)
            return True
        if kind == "text_commit":
            if any(ord(ch) > 0xFFFF for ch in text):
                return False
            for ch in text:
                uks = unicode_char_to_x11_keysym(ch)
                if uks is not None:
                    self._tap_unicode_keysym(uks)
            return True
        return False

    def paste_utf8_text(self, text: str) -> bool:
        """Deliver arbitrary UTF-8 (CJK/emoji) into any focused X11 widget (Omnibox, dialogs, etc.).

        Claims X11 CLIPBOARD via the persistent clipboard bridge (synced via XSync),
        isolates conflicting held modifiers/KeyV, and dispatches a clean Ctrl+V.
        """
        if not self._dpy or not text:
            return False
        served = self._clip_bridge.set_paste_text(text)
        if served is None:
            return False

        with self._dpy_lock:
            # Release KeyV and conflicting non-Control modifiers before synthesizing Ctrl+V.
            for conflict_code in ("KeyV", "MetaLeft", "MetaRight", "AltLeft", "AltRight", "ShiftLeft", "ShiftRight"):
                kc = self._held_keycodes.pop(conflict_code, None)
                if kc:
                    self._xtst.XTestFakeKeyEvent(self._dpy, kc, 0, 0)
            ctrl_already_held = "ControlLeft" in self._held_keycodes or "ControlRight" in self._held_keycodes
            kc_ctrl = int(self._x11.XKeysymToKeycode(self._dpy, 0xFFE3))
            kc_v = int(self._x11.XKeysymToKeycode(self._dpy, ord("v")))
            if not kc_ctrl or not kc_v:
                return False
            if not ctrl_already_held:
                self._xtst.XTestFakeKeyEvent(self._dpy, kc_ctrl, 1, 0)
            self._xtst.XTestFakeKeyEvent(self._dpy, kc_v, 1, 0)
            self._xtst.XTestFakeKeyEvent(self._dpy, kc_v, 0, 0)
            if not ctrl_already_held:
                self._xtst.XTestFakeKeyEvent(self._dpy, kc_ctrl, 0, 0)
            self._x11.XSync(self._dpy, 0)

        served.wait(timeout=0.5)
        time.sleep(0.02)
        return served.is_set()

    def close(self) -> None:
        self._clip_bridge.close()
        with self._dpy_lock:
            if self._dpy:
                self._x11.XCloseDisplay(self._dpy)
                self._dpy = None


async def write_uds_frame(writer: asyncio.StreamWriter, kind: int, payload: bytes) -> None:
    writer.write(_FRAME_LEN_STRUCT.pack(kind, len(payload)) + payload)
    await writer.drain()


async def read_uds_frame(reader: asyncio.StreamReader) -> tuple[int, bytes] | None:
    try:
        header = await reader.readexactly(_FRAME_LEN_STRUCT.size)
    except asyncio.IncompleteReadError:
        return None
    kind, length = _FRAME_LEN_STRUCT.unpack(header)
    if length > 64 * 1024 * 1024:
        raise ValueError(f"oversized UDS frame: {length}")
    payload = await reader.readexactly(length)
    return kind, payload


class PulseAudioMonitorReader:
    """Low-latency 24kHz mono s16le PCM reader from PulseAudio `cbrowser_sink.monitor` via `parec`."""

    def __init__(
        self,
        pulse_sock: Path,
        *,
        sink_name: str = "cbrowser_sink",
        sample_rate: int = 24000,
        channels: int = 1,
        chunk_ms: int = 40,
    ) -> None:
        self.sample_rate = sample_rate
        self.channels = channels
        self.chunk_bytes = (sample_rate * chunk_ms // 1000) * channels * 2
        env = {**os.environ, "PULSE_SERVER": f"unix:{pulse_sock}"}
        self._proc = subprocess.Popen(
            [
                "parec",
                f"--server=unix:{pulse_sock}",
                f"--device={sink_name}.monitor",
                "--format=s16le",
                f"--rate={sample_rate}",
                f"--channels={channels}",
                f"--latency-msec={chunk_ms}",
                "--raw",
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

    def read_pcm_chunk(self) -> bytes | None:
        if self._proc.stdout is None or self._proc.poll() is not None:
            return None
        data = self._proc.stdout.read(self.chunk_bytes)
        if not data:
            return None
        return data

    def close(self) -> None:
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()


class GuestSandboxDaemon:
    """In-container daemon bridging Xvfb/X11, PulseAudio, nftables, XTest/CDP input, and UDS CBSF/CBAU streaming."""

    def __init__(
        self,
        *,
        display: str = ":99",
        width: int = 1280,
        height: int = 720,
        control_sock: Path | None = Path("/tmp/cbrowser-guest.sock"),
        control_tcp: tuple[str, int] | None = None,
        ready_file: Path = Path("/tmp/zygote.ready"),
        launch_spec_path: Path | None = None,
    ) -> None:
        self.display = display
        self.width = width
        self.height = height
        self.control_sock = control_sock
        self.control_tcp = control_tcp
        self.ready_file = ready_file
        self.launch_spec_path = launch_spec_path
        self.xvfb_proc: subprocess.Popen[bytes] | None = None
        self.openbox_proc: subprocess.Popen[bytes] | None = None
        self.pulse_proc: subprocess.Popen[bytes] | None = None
        self.browser_proc: subprocess.Popen[bytes] | None = None
        self.reader: X11FramebufferReader | None = None
        self.audio_reader: PulseAudioMonitorReader | Any | None = None
        self.pulse_sock_path: Path | None = None
        self.input_injector: X11InputInjector | Any | None = None
        self.tracker = TileDiffTracker(width, height, tile_size=128)
        self.surface = SurfaceSessionController(remote_width=width, remote_height=height)
        self.surface.attach_viewer("host_hub")
        self._clients: set[asyncio.StreamWriter] = set()
        self._client_locks: dict[asyncio.StreamWriter, asyncio.Lock] = {}
        self._last_rgba: bytes | None = None
        # Watching demand is explicit (t0389): the core control connection
        # alone never enables continuous capture. Off->on resets the diff
        # tracker so a (re)connecting viewer gets a complete first frame.
        self._capture_enabled = False
        # Damage-driven ticks (t0390) are only valid once a full frame has
        # established the tile baseline; resets invalidate it again. The
        # generation counter closes the race where a reset lands during
        # an in-flight full tick in the worker thread.
        self._damage_baseline_valid = False
        self._baseline_generation = 0
        # Serializes baseline generation/validity updates between the
        # capture worker thread and the event-loop reset callers, so the
        # check-and-set in _capture_full_tick is atomic (t0392).
        self._baseline_lock = threading.Lock()
        self._browser_occluded = False
        self._last_write_bytes: int = 0
        self._audio_seq: int = 0
        self._stop_event = asyncio.Event()
        self._clipboard_queue: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._cdp_ws: Any = None
        self._cdp_ws_url: str | None = None
        self._cdp_seq: int = 1
        self._cdp_port: int | None = None
        self.browser_cdp_ws_url: str | None = None

    async def _send_client_frame(self, writer: asyncio.StreamWriter, kind: int, payload: bytes) -> None:
        lock = self._client_locks.setdefault(writer, asyncio.Lock())
        async with lock:
            await write_uds_frame(writer, kind, payload)

    def start_display_stack(self) -> None:
        disp_num = self.display.lstrip(":")
        lock_file = Path(f"/tmp/.X{disp_num}-lock")
        if not lock_file.exists():
            self.xvfb_proc = subprocess.Popen(
                [
                    "Xvfb",
                    self.display,
                    "-screen",
                    "0",
                    f"{self.width}x{self.height}x24",
                    "-dpi",
                    "96",
                    "-ac",
                    "-nolisten",
                    "tcp",
                    "+extension",
                    "MIT-SHM",
                    "+extension",
                    "DAMAGE",
                    "+extension",
                    "XTEST",
                    "+extension",
                    "XFIXES",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            deadline = time.monotonic() + 5.0
            sock_path = Path(f"/tmp/.X11-unix/X{disp_num}")
            while time.monotonic() < deadline and not sock_path.exists():
                time.sleep(0.02)
        env = {**os.environ, "DISPLAY": self.display}
        try:
            ob_dir = Path("/tmp/cbrowser-openbox")
            ob_dir.mkdir(parents=True, exist_ok=True)
            ob_rc = ob_dir / "rc.xml"
            ob_rc.write_text(render_openbox_rc_xml(), encoding="utf-8")
            self.openbox_proc = subprocess.Popen(
                ["openbox", "--config-file", str(ob_rc)],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except FileNotFoundError:
            self.openbox_proc = None
        self.reader = X11FramebufferReader(self.display, self.width, self.height)
        try:
            self.input_injector = X11InputInjector(
                self.display,
                self.width,
                self.height,
                on_clipboard_change=self._emit_clipboard_update_sync,
            )
        except Exception:  # noqa: BLE001
            self.input_injector = None
        self._launch_browser_if_configured()
        self.ready_file.write_text(f"ready:{self.display}:{self.width}x{self.height}\n", encoding="utf-8")

    def start_audio_stack(self, *, mute_audio: bool = False) -> None:
        if shutil.which("pulseaudio") is None:
            return
        pulse_dir = Path("/tmp/cbrowser-pulse")
        pulse_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(pulse_dir, 0o777)
        pulse_sock = pulse_dir / "pulse.sock"
        pa_script = (
            f"load-module module-native-protocol-unix auth-anonymous=1 socket={pulse_sock}\n"
            "load-module module-null-sink sink_name=cbrowser_sink sink_properties=device.description=CBrowserSink rate=48000 format=s16le channels=2\n"
            "set-default-sink cbrowser_sink\n"
            "load-module module-always-sink\n"
        )
        pa_file = pulse_dir / "default.pa"
        pa_file.write_text(pa_script, encoding="utf-8")
        drop_kwargs: dict[str, Any] = {}
        if os.geteuid() == 0:
            try:
                os.chown(pulse_dir, 1000, 1000)
                os.chown(pa_file, 1000, 1000)
                drop_kwargs = {"user": 1000, "group": 1000}
            except OSError:
                drop_kwargs = {}
        env = {
            **os.environ,
            "HOME": "/tmp/cbrowser-home",
            "XDG_RUNTIME_DIR": str(pulse_dir),
        }
        Path("/tmp/cbrowser-home").mkdir(parents=True, exist_ok=True)
        if os.geteuid() == 0:
            try:
                os.chown("/tmp/cbrowser-home", 1000, 1000)
            except OSError:
                pass
        try:
            self.pulse_proc = subprocess.Popen(
                [
                    "pulseaudio",
                    "-n",
                    "-F",
                    str(pa_file),
                    "--daemonize=no",
                    "--exit-idle-time=-1",
                    "--log-target=null",
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **drop_kwargs,
            )
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline and not pulse_sock.exists():
                time.sleep(0.02)
            if pulse_sock.exists():
                try:
                    os.chmod(pulse_sock, 0o666)
                except OSError:
                    pass
                self.pulse_sock_path = pulse_sock
                if not mute_audio and self.audio_reader is None and shutil.which("parec") is not None:
                    self.audio_reader = PulseAudioMonitorReader(pulse_sock)
        except OSError:
            self.pulse_proc = None

    def _launch_browser_if_configured(self) -> None:
        if self.launch_spec_path is None or not self.launch_spec_path.is_file():
            self.start_audio_stack(mute_audio=False)
            return
        spec = json.loads(self.launch_spec_path.read_text(encoding="utf-8"))
        nft_file = spec.get("nft_file")
        if nft_file and Path(str(nft_file)).is_file() and spec.get("apply_nftables", False):
            apply_nftables_ruleset(Path(str(nft_file)).read_text(encoding="utf-8"))

        self.start_audio_stack(mute_audio=bool(spec.get("mute_audio", False)))

        user_data_dir = Path(str(spec.get("user_data_dir") or "/data/profile"))
        cleanup_stale_chromium_singleton_locks(user_data_dir)
        color_scheme = str(spec.get("color_scheme") or "light")
        try:
            sync_chromium_theme_preferences(
                user_data_dir,
                color_scheme,
                screen_width=self.width,
                screen_height=self.height,
            )
        except OSError:
            pass

        home_dir = Path("/tmp/cbrowser-home")
        home_dir.mkdir(parents=True, exist_ok=True)
        write_gtk3_upload_bookmark(home_dir)

        argv = [str(a) for a in spec.get("chrome_argv") or []]
        if not argv or not Path(argv[0]).is_file():
            return

        cdp_port = int(spec.get("cdp_port") or 9222)
        argv = [a for a in argv if not a.startswith("--remote-debugging-port=")]
        argv.append(f"--remote-debugging-port={cdp_port}")
        effective_tz = str(spec.get("timezone") or "").strip()
        if effective_tz and not any(a.startswith("--timezone=") for a in argv):
            argv.append(f"--timezone={effective_tz}")
        if "--no-sandbox" not in argv:
            argv.append("--no-sandbox")
        self._cdp_port = cdp_port

        env = {
            **os.environ,
            "DISPLAY": self.display,
            "HOME": str(home_dir),
            "XDG_CONFIG_HOME": "/tmp/.config",
            "XDG_CACHE_HOME": "/tmp/.cache",
            "XDG_DATA_HOME": "/tmp/.local/share",
        }
        if effective_tz:
            env["TZ"] = effective_tz
        if self.pulse_sock_path is not None:
            env["PULSE_SERVER"] = f"unix:{self.pulse_sock_path}"
            env["PULSE_SINK"] = "cbrowser_sink"
        if spec.get("fontconfig_file"):
            env["FONTCONFIG_FILE"] = str(spec["fontconfig_file"])

        drop_kwargs: dict[str, Any] = {}
        if os.geteuid() == 0:
            dl_exchange = Path("/exchange/downloads")
            if dl_exchange.is_dir():
                try:
                    os.chown(dl_exchange, 1000, 1000)
                except OSError:
                    pass
            for p in (home_dir, user_data_dir):
                if p.exists():
                    try:
                        os.lchown(p, 1000, 1000)
                    except OSError:
                        pass
                    for sub in p.rglob("*"):
                        try:
                            os.lchown(sub, 1000, 1000)
                        except OSError:
                            pass
            drop_kwargs = {"user": 1000, "group": 1000}

        self.browser_proc = subprocess.Popen(
            argv,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **drop_kwargs,
        )

    async def _resolve_browser_cdp_ws_url(self, timeout_sec: float = 8.0) -> str:
        """Resolve browser-level CDP WebSocket URL from loopback ``/json/version``."""
        if self.browser_cdp_ws_url:
            return self.browser_cdp_ws_url
        if self._cdp_port is None:
            raise RuntimeError("browser_cdp_not_configured")
        deadline = time.monotonic() + timeout_sec
        last_err = "cdp_endpoint_not_ready"
        while True:
            try:
                raw = await asyncio.to_thread(
                    lambda: urllib.request.urlopen(
                        f"http://127.0.0.1:{self._cdp_port}/json/version",
                        timeout=1.0,
                    ).read()
                )
                meta = json.loads(raw.decode("utf-8"))
                ws_url = str(meta.get("webSocketDebuggerUrl") or "").strip()
                if ws_url:
                    return ws_url
            except Exception as exc:  # noqa: BLE001
                last_err = str(exc)
            if time.monotonic() >= deadline:
                raise RuntimeError(f"browser_cdp_unavailable: {last_err}")
            await asyncio.sleep(0.05)

    async def _cdp_call(self, method: str, params: dict[str, Any]) -> dict[str, Any] | None:
        if self._cdp_port is None:
            return None

        try:
            raw = await asyncio.to_thread(
                lambda: urllib.request.urlopen(f"http://127.0.0.1:{self._cdp_port}/json", timeout=1.0).read()
            )
            targets = json.loads(raw.decode("utf-8"))
            page = next(
                (t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")),
                None,
            )
            if page is None:
                return None
            target_ws_url = str(page["webSocketDebuggerUrl"])
            if self._cdp_ws is None or self._cdp_ws_url != target_ws_url:
                if self._cdp_ws is not None:
                    with suppress(Exception):
                        await self._cdp_ws.close()
                self._cdp_ws = await open_cdp_websocket(
                    target_ws_url,
                    ping_interval=None,
                    ping_timeout=None,
                )
                self._cdp_ws_url = target_ws_url

            self._cdp_seq += 1
            return await ws_cdp_call(self._cdp_ws, self._cdp_seq, method, params, timeout=1.0)
        except Exception:  # noqa: BLE001
            self._cdp_ws = None
            self._cdp_ws_url = None
            return None

    async def _dispatch_cdp_input(self, method: str, params: dict[str, Any]) -> bool:
        resp = await self._cdp_call(method, params)
        return resp is not None and "error" not in resp

    async def _cdp_page_has_focus(self) -> bool:
        resp = await self._cdp_call(
            "Runtime.evaluate",
            {"expression": "document.hasFocus()", "returnByValue": True},
        )
        if not resp or "error" in resp:
            return False
        return bool(resp.get("result", {}).get("result", {}).get("value") is True)

    def capture_once_cbsf(self) -> bytes | None:
        if self.reader is None:
            return None
        rgba = self.reader.capture_rgba()
        self._last_rgba = rgba
        dirty = self.tracker.diff_rgba(rgba)
        if not dirty:
            return None
        pkt = self.surface.compose_next_frame(dirty)
        return encode_surface_packet(pkt) if pkt is not None else None

    def _reset_baseline(self) -> None:
        with self._baseline_lock:
            self.tracker.reset()
            self._baseline_generation += 1
            self._damage_baseline_valid = False

    def _browser_pid(self) -> int | None:
        proc = self.browser_proc
        if proc is None:
            return None
        poll = getattr(proc, "poll", None)
        if callable(poll) and poll() is not None:
            return None
        return int(proc.pid)

    def _set_browser_occluded(self, occluded: bool) -> bool:
        pid = self._browser_pid()
        setter = getattr(self.reader, "set_browser_occluded", None) if self.reader is not None else None
        if pid is None or setter is None:
            return False
        applied = bool(setter(pid, bool(occluded)))
        if applied:
            self._browser_occluded = bool(occluded)
        return applied

    def _restore_browser_window(self) -> bool:
        """Restore the window; False means still occluded (callers must not
        dispatch/read as if visible)."""
        if not self._browser_occluded:
            return True
        return self._set_browser_occluded(False)

    def set_capture_demand(self, active: bool) -> bool:
        """Enable/disable continuous capture; enabling resets to a full frame.

        Viewing demand also lifts any background occlusion first, so the
        first frame and first interaction reach a visible window. If the
        restore fails, demand is NOT enabled and False is returned so the
        core keeps its demand-off record and retries (f0009).
        """
        if active and not self._restore_browser_window():
            logger.warning("capture demand on but browser window restore failed; demand not enabled")
            return False
        if active and not self._capture_enabled:
            self._reset_baseline()
        self._capture_enabled = bool(active)
        return True

    def _capture_full_tick(self) -> bytes | None:
        with self._baseline_lock:
            generation = self._baseline_generation
        pkt_bytes = self.capture_once_cbsf()
        # Only mark the damage baseline valid when DAMAGE is actually
        # usable and no reset landed while this tick was in flight;
        # check-and-set is atomic under the baseline lock (t0392).
        # Otherwise every tick stays on the paced full-read fallback.
        with self._baseline_lock:
            if generation == self._baseline_generation and getattr(self.reader, "damage_available", False):
                self._damage_baseline_valid = True
        return pkt_bytes

    def _collect_damage_rects(self, reader: Any, poll: Any) -> list[tuple[int, int, int, int]] | None:
        """Poll -> Subtract -> drain-again collection phase (t0392).

        Returns None when DAMAGE reports unusable (caller falls back to
        a full tick); otherwise the rects gathered this tick, possibly
        empty. Subtract-before-read ordering per s0034: damage arriving
        during the subsequent region reads surfaces next tick.
        """
        rects = poll(0.04)
        if rects is None:
            return None
        if rects:
            subtract = getattr(reader, "subtract_damage", None)
            if subtract is not None:
                subtract()
            more = poll(0.0) or []
            rects = list(rects) + list(more)
        return list(rects)

    def _capture_tick(self) -> bytes | None:
        """One capture step: damage-driven region reads when possible.

        Ordering (s0034): poll events -> Subtract -> drain again -> read
        only tile-aligned regions intersecting the damage -> next tick
        polls again, so damage arriving during the read is not lost.
        Any reader without DAMAGE (or reporting it unusable) takes the
        legacy full-frame diff path unchanged.
        """
        reader = self.reader
        if reader is None:
            return None
        poll = getattr(reader, "poll_damage_rects", None)
        if poll is None or not self._damage_baseline_valid:
            return self._capture_full_tick()
        rects = self._collect_damage_rects(reader, poll)
        if rects is None:
            with self._baseline_lock:
                self._damage_baseline_valid = False
            return self._capture_full_tick()
        if not rects:
            return None
        ts = self.tracker.tile_size
        tiles = _damage_tiles(list(rects), self.width, self.height, ts)
        if not tiles:
            return None
        total_tiles = ((self.width + ts - 1) // ts) * ((self.height + ts - 1) // ts)
        if len(tiles) > total_tiles // 2:
            return self._capture_full_tick()
        region = getattr(reader, "capture_rgba_region", None)
        if region is None:
            return self._capture_full_tick()
        dirty: list[DirtyRect] = []
        for rx, ry, rw, rh in _tile_run_rects(tiles, self.width, self.height, ts):
            rgba = region(rx, ry, rw, rh)
            dirty.extend(self.tracker.diff_region_rgba(rgba, rx, ry, rw, rh))
        if not dirty:
            return None
        pkt = self.surface.compose_next_frame(dirty)
        return encode_surface_packet(pkt) if pkt is not None else None

    def _capture_loop_pacing_sleep(self) -> float:
        # Damage polling already bounds the tick cadence (~25fps); the
        # legacy full-read fallback keeps its explicit inter-frame sleep
        # so an unavailable DAMAGE never spins at read speed.
        if self._damage_baseline_valid and getattr(self.reader, "damage_available", False):
            return 0.0
        return 1.0 / 25.0

    async def _capture_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._capture_enabled and self._clients and self.reader is not None:
                pkt_bytes = await asyncio.to_thread(self._capture_tick)
                if pkt_bytes is not None:
                    dead: list[asyncio.StreamWriter] = []
                    for w in list(self._clients):
                        try:
                            await self._send_client_frame(w, KIND_CBSF, pkt_bytes)
                        except OSError:
                            dead.append(w)
                    for w in dead:
                        self._clients.discard(w)
                        self._client_locks.pop(w, None)
                await asyncio.sleep(self._capture_loop_pacing_sleep())
            else:
                await asyncio.sleep(1.0 / 25.0)

    def _enqueue_clipboard_text(self, text: str) -> None:
        if not text:
            return
        if self._clipboard_queue.full():
            with suppress(asyncio.QueueEmpty):
                self._clipboard_queue.get_nowait()
        with suppress(asyncio.QueueFull):
            self._clipboard_queue.put_nowait(text)

    def _emit_clipboard_update_sync(self, text: str) -> None:
        if not text:
            return
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                running = asyncio.get_running_loop()
            except RuntimeError:
                running = None
            if running is loop:
                self._enqueue_clipboard_text(text)
            else:
                with suppress(RuntimeError):
                    loop.call_soon_threadsafe(self._enqueue_clipboard_text, text)
        else:
            self._enqueue_clipboard_text(text)

    async def _clipboard_broadcast_loop(self) -> None:
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        while not self._stop_event.is_set():
            try:
                text = await asyncio.wait_for(self._clipboard_queue.get(), timeout=0.25)
            except TimeoutError:
                continue
            if not self._clients or not text:
                continue
            payload = json.dumps({"event": "clipboard_update", "text": text}).encode("utf-8")
            dead: list[asyncio.StreamWriter] = []
            for w in list(self._clients):
                try:
                    await self._send_client_frame(w, KIND_JSON, payload)
                except OSError:
                    dead.append(w)
            for w in dead:
                self._clients.discard(w)
                self._client_locks.pop(w, None)

    async def _audio_capture_loop(self) -> None:
        silent_streak = 0
        while not self._stop_event.is_set():
            if not self._clients or self.audio_reader is None:
                await asyncio.sleep(0.04)
                continue
            t0 = time.monotonic()
            pcm = await asyncio.to_thread(self.audio_reader.read_pcm_chunk)
            if not pcm:
                await asyncio.sleep(0.04)
                continue
            self._audio_seq += 1
            wire_cbau, is_audible = encode_audio_packet(
                seq=self._audio_seq,
                pcm_s16le=pcm,
                sample_rate=24000,
                channels=1,
            )
            if is_audible:
                silent_streak = 0
            else:
                silent_streak += 1
            # Send all audible frames immediately and 1 DTX heartbeat per second during silence
            if is_audible or silent_streak == 1 or silent_streak % 25 == 0:
                dead: list[asyncio.StreamWriter] = []
                for w in list(self._clients):
                    try:
                        await self._send_client_frame(w, KIND_CBAU, wire_cbau)
                    except OSError:
                        dead.append(w)
                for w in dead:
                    self._clients.discard(w)
                    self._client_locks.pop(w, None)
            elapsed = time.monotonic() - t0
            if elapsed < 0.01:
                await asyncio.sleep(0.02)

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._client_locks[writer] = asyncio.Lock()
        self._reset_baseline()
        cdp_conns: dict[str, tuple[Any, asyncio.Task[None]]] = {}

        async def _close_cdp_conn(cid: str) -> None:
            pair = cdp_conns.pop(cid, None)
            if pair is None:
                return
            b_ws, r_task = pair
            r_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await r_task
            with suppress(Exception):
                await b_ws.close()

        try:
            await self._send_client_frame(
                writer,
                KIND_JSON,
                json.dumps({"hello": "guest_ready", "width": self.width, "height": self.height}).encode("utf-8"),
            )
            self._clients.add(writer)
            while not self._stop_event.is_set():
                frame = await read_uds_frame(reader)
                if frame is None:
                    break
                kind, payload = frame
                if kind != KIND_JSON:
                    continue
                cmd = json.loads(payload.decode("utf-8"))
                req_id = cmd.get("req_id")
                action = cmd.get("action")

                def _reply(body: dict[str, Any]) -> bytes:
                    if req_id is not None:
                        body = {**body, "req_id": req_id}
                    return json.dumps(body).encode("utf-8")

                if action == "cdp_open":
                    # Automation arrival lifts background occlusion first.
                    if not self._restore_browser_window():
                        await self._send_client_frame(writer, KIND_JSON, _reply({"ok": False, "error": "restore_failed"}))
                        continue
                    conn_id = str(cmd.get("conn_id") or "")
                    if not conn_id:
                        await self._send_client_frame(writer, KIND_JSON, _reply({"ok": False, "error": "missing_conn_id"}))
                        continue
                    try:
                        ws_url = await self._resolve_browser_cdp_ws_url()
                        b_ws = await open_cdp_websocket(ws_url)

                        async def _pump_browser_cdp(cid: str, sock: Any) -> None:
                            try:
                                async for raw_msg in sock:
                                    text_msg = (
                                        raw_msg
                                        if isinstance(raw_msg, str)
                                        else raw_msg.decode("utf-8", errors="replace")
                                    )
                                    await self._send_client_frame(
                                        writer,
                                        KIND_JSON,
                                        json.dumps(
                                            {"event": "cdp_message", "conn_id": cid, "data": text_msg}
                                        ).encode("utf-8"),
                                    )
                            except asyncio.CancelledError:
                                raise
                            except Exception:  # noqa: BLE001
                                pass
                            finally:
                                if cid in cdp_conns:
                                    cdp_conns.pop(cid, None)
                                    with suppress(OSError):
                                        await self._send_client_frame(
                                            writer,
                                            KIND_JSON,
                                            json.dumps({"event": "cdp_closed", "conn_id": cid}).encode("utf-8"),
                                        )

                        r_task = asyncio.create_task(_pump_browser_cdp(conn_id, b_ws))
                        cdp_conns[conn_id] = (b_ws, r_task)
                        await self._send_client_frame(writer, KIND_JSON, _reply({"ok": True}))
                    except Exception as exc:  # noqa: BLE001
                        await self._send_client_frame(writer, KIND_JSON, _reply({"ok": False, "error": str(exc)}))
                elif action == "cdp_send":
                    if not self._restore_browser_window():
                        await self._send_client_frame(writer, KIND_JSON, _reply({"ok": False, "error": "restore_failed"}))
                        continue
                    conn_id = str(cmd.get("conn_id") or "")
                    pair = cdp_conns.get(conn_id)
                    if pair is None:
                        await self._send_client_frame(writer, KIND_JSON, _reply({"ok": False, "error": "cdp_conn_not_open"}))
                    else:
                        try:
                            await pair[0].send(str(cmd.get("data") or ""))
                            await self._send_client_frame(writer, KIND_JSON, _reply({"ok": True}))
                        except Exception as exc:  # noqa: BLE001
                            await _close_cdp_conn(conn_id)
                            await self._send_client_frame(writer, KIND_JSON, _reply({"ok": False, "error": str(exc)}))
                elif action == "cdp_close":
                    conn_id = str(cmd.get("conn_id") or "")
                    await _close_cdp_conn(conn_id)
                    await self._send_client_frame(writer, KIND_JSON, _reply({"ok": True}))
                elif action == "capture_preview":
                    # Fresh one-shot read (t0389): reflects the current screen
                    # even while continuous capture is off, without enabling it.
                    # While occluded (t0391) root pixels show the desktop and a
                    # just-restored window may not have presented its first
                    # frame yet, so prefer a CDP screenshot (forces the
                    # compositor to produce the current frame, s0035); fall
                    # back to restore -> read -> re-occlude.
                    if self._browser_occluded:
                        shot = await self._cdp_call("Page.captureScreenshot", {"format": "png"})
                        shot_b64 = ""
                        if shot and "error" not in shot:
                            shot_b64 = str(shot.get("result", {}).get("data") or "")
                        if shot_b64:
                            await self._send_client_frame(writer, KIND_JSON, _reply({"ok": True, "png_b64": shot_b64}))
                            continue
                    was_occluded = self._browser_occluded
                    if was_occluded and not self._restore_browser_window():
                        await self._send_client_frame(writer, KIND_JSON, _reply({"ok": False, "error": "restore_failed", "png_b64": ""}))
                        continue
                    if self.reader is not None:
                        self._last_rgba = await asyncio.to_thread(self.reader.capture_rgba)
                    if was_occluded and not self._browser_occluded:
                        self._set_browser_occluded(True)
                    png_b64 = (
                        base64.b64encode(encode_rgba_to_png(self._last_rgba, self.width, self.height)).decode("ascii")
                        if self._last_rgba is not None
                        else ""
                    )
                    await self._send_client_frame(writer, KIND_JSON, _reply({"ok": True, "png_b64": png_b64}))
                elif action == "write_bytes":
                    pid = self.browser_proc.pid if self.browser_proc and self.browser_proc.poll() is None else os.getpid()
                    current = read_proc_write_bytes(pid)
                    delta = max(0, current - self._last_write_bytes)
                    self._last_write_bytes = current
                    await self._send_client_frame(writer, KIND_JSON, _reply({"ok": True, "pending_write_bytes": delta}))
                elif action == "input":
                    # First interaction must reach a visible window.
                    if not self._restore_browser_window():
                        await self._send_client_frame(writer, KIND_JSON, _reply({"ok": False, "error": "restore_failed", "dispatched": False}))
                        continue
                    ev_kind = str(cmd["kind"])
                    ev_code = str(cmd.get("code", ""))
                    ev_key = str(cmd.get("key", ""))
                    ev_text = str(cmd.get("text", ""))
                    ev_x = int(cmd.get("x", 0))
                    ev_y = int(cmd.get("y", 0))
                    ev_dx = float(cmd.get("delta_x", 0.0))
                    ev_dy = float(cmd.get("delta_y", 0.0))

                    dispatched = False
                    driver_used = "x11_xtest"
                    if ev_kind == "paste":
                        if self.input_injector is not None and hasattr(self.input_injector, "paste_utf8_text"):
                            driver_used = "x11_clipboard_paste"
                            dispatched = await asyncio.to_thread(self.input_injector.paste_utf8_text, ev_text)
                        elif self._cdp_port is not None and await self._cdp_page_has_focus():
                            driver_used = "cdp_ime"
                            cdp_cmd = translate_structured_input_to_cdp("text_commit", text=ev_text)
                            dispatched = await self._dispatch_cdp_input(cdp_cmd.method, cdp_cmd.params)
                    elif ev_kind in {"ime_preedit", "text_commit"}:
                        page_focused = False
                        if self._cdp_port is not None:
                            page_focused = await self._cdp_page_has_focus()
                        if page_focused:
                            # Web page DOM is focused: inject native Blink IME/text via CDP.
                            driver_used = "cdp_ime"
                            cdp_cmd = translate_structured_input_to_cdp(
                                ev_kind,
                                code=ev_code,
                                key=ev_key,
                                text=ev_text,
                                x=ev_x,
                                y=ev_y,
                                delta_x=ev_dx,
                                delta_y=ev_dy,
                            )
                            dispatched = await self._dispatch_cdp_input(cdp_cmd.method, cdp_cmd.params)
                        elif ev_kind == "ime_preedit":
                            # Chrome Omnibox / native UI is focused: host OS IME already renders preedit.
                            driver_used = "ime_preedit_noop"
                            dispatched = True
                        elif self.input_injector is not None and hasattr(self.input_injector, "paste_utf8_text"):
                            # Chrome Omnibox / Find bar / native X11 UI: deliver UTF-8 via X11 CLIPBOARD + Ctrl+V.
                            driver_used = "x11_clipboard_paste"
                            dispatched = await asyncio.to_thread(self.input_injector.paste_utf8_text, ev_text)
                        elif self.input_injector is not None:
                            driver_used = "x11_xtest"
                            dispatched = await asyncio.to_thread(
                                self.input_injector.dispatch,
                                ev_kind,
                                code=ev_code,
                                key=ev_key,
                                text=ev_text,
                                x=ev_x,
                                y=ev_y,
                                delta_x=ev_dx,
                                delta_y=ev_dy,
                            )
                    else:
                        if self.input_injector is not None:
                            driver_used = "x11_xtest"
                            dispatched = await asyncio.to_thread(
                                self.input_injector.dispatch,
                                ev_kind,
                                code=ev_code,
                                key=ev_key,
                                text=ev_text,
                                x=ev_x,
                                y=ev_y,
                                delta_x=ev_dx,
                                delta_y=ev_dy,
                            )
                        if not dispatched:
                            driver_used = "cdp_fallback"
                            cdp_cmd = translate_structured_input_to_cdp(
                                ev_kind,
                                code=ev_code,
                                key=ev_key,
                                text=ev_text,
                                x=ev_x,
                                y=ev_y,
                                delta_x=ev_dx,
                                delta_y=ev_dy,
                            )
                            dispatched = await self._dispatch_cdp_input(cdp_cmd.method, cdp_cmd.params)
                    await self._send_client_frame(
                        writer,
                        KIND_JSON,
                        _reply({"ok": True, "driver": driver_used, "dispatched": dispatched}),
                    )
                elif action == "refresh_egress":
                    rules = EgressRuleSet(
                        proxy_enforced=bool(cmd["proxy_enforced"]),
                        allowed_endpoints=tuple((str(ip), int(port)) for ip, port in cmd.get("allowed_endpoints", ())),
                        allow_loopback_dns=bool(cmd.get("allow_loopback_dns", False)),
                        default_policy=str(cmd.get("default_policy", "DROP")),
                    )
                    nft_script = render_nftables_atomic_ruleset(rules)
                    apply_nftables_ruleset(nft_script)
                    await self._send_client_frame(writer, KIND_JSON, _reply({"ok": True}))
                elif action == "capture_demand":
                    demand_ok = self.set_capture_demand(bool(cmd.get("enabled", False)))
                    await self._send_client_frame(writer, KIND_JSON, _reply({"ok": demand_ok}))
                elif action == "background_rendering":
                    applied = self._set_browser_occluded(bool(cmd.get("enabled", False)))
                    await self._send_client_frame(
                        writer, KIND_JSON, _reply({"ok": True, "applied": applied, "occluded": self._browser_occluded})
                    )
                elif action == "request_keyframe":
                    # A keyframe request is watching demand (t0389): enable
                    # continuous capture and emit a complete frame next tick.
                    # If restoring the window failed, demand stays off and
                    # the reply honestly reports not-ok (f0012).
                    demand_ok = self.set_capture_demand(True)
                    if demand_ok:
                        self._reset_baseline()
                    await self._send_client_frame(writer, KIND_JSON, _reply({"ok": demand_ok}))
                elif action == "stop":
                    await self._send_client_frame(writer, KIND_JSON, _reply({"ok": True}))
                    self._stop_event.set()
                    break
        finally:
            for cid in list(cdp_conns):
                await _close_cdp_conn(cid)
            self._clients.discard(writer)
            self._client_locks.pop(writer, None)
            writer.close()

    async def serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.start_display_stack()
        servers: list[asyncio.AbstractServer] = []
        if self.control_sock is not None:
            if self.control_sock.exists():
                self.control_sock.unlink()
            self.control_sock.parent.mkdir(parents=True, exist_ok=True)
            uds_server = await asyncio.start_unix_server(self._handle_client, path=str(self.control_sock))
            os.chmod(self.control_sock, 0o660)
            servers.append(uds_server)
        if self.control_tcp is not None:
            host, port = self.control_tcp
            tcp_server = await asyncio.start_server(self._handle_client, host=host, port=port)
            servers.append(tcp_server)
        cap_task = asyncio.create_task(self._capture_loop())
        aud_task = asyncio.create_task(self._audio_capture_loop())
        clip_task = asyncio.create_task(self._clipboard_broadcast_loop())
        try:
            await self._stop_event.wait()
        finally:
            cap_task.cancel()
            aud_task.cancel()
            clip_task.cancel()
            for srv in servers:
                srv.close()
                await srv.wait_closed()
            if self.audio_reader is not None and hasattr(self.audio_reader, "close"):
                self.audio_reader.close()
            if self.input_injector is not None and hasattr(self.input_injector, "close"):
                self.input_injector.close()
            if self.reader is not None:
                self.reader.close()
            for proc in (self.browser_proc, self.pulse_proc, self.openbox_proc, self.xvfb_proc):
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=8 if proc is self.browser_proc else 3)
                    except subprocess.TimeoutExpired:
                        proc.kill()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    parser = argparse.ArgumentParser(prog="python3 -m cbrowser.next_core.guest_daemon")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_zyg = sub.add_parser("zygote", help="Start pre-warmed Xvfb + Openbox + UDS/TCP CBSF daemon")
    p_zyg.add_argument("--display", default=":99")
    p_zyg.add_argument("--width", type=int, default=1280)
    p_zyg.add_argument("--height", type=int, default=720)
    p_zyg.add_argument("--control-sock", type=Path, default=Path("/tmp/cbrowser-guest.sock"))
    p_zyg.add_argument("--control-tcp", default=None, help="Optional host:port for cross-VM control bridge")
    p_zyg.add_argument("--ready-file", type=Path, default=Path("/tmp/zygote.ready"))
    p_zyg.add_argument("--launch-spec", type=Path, default=None, help="Optional JSON launch spec for CloakBrowser")

    p_cap = sub.add_parser("capture-once", help="Capture one live X11 CBSF frame and emit JSON summary")
    p_cap.add_argument("--display", default=":99")
    p_cap.add_argument("--width", type=int, default=1280)
    p_cap.add_argument("--height", type=int, default=720)
    p_cap.add_argument("--out-cbsf", type=Path, required=True)
    p_cap.add_argument("--out-png", type=Path, default=None)

    p_prep = sub.add_parser("prepare-profile", help="Write fontconfig XML, Chromium theme prefs & GTK3 upload bookmark")
    p_prep.add_argument("--user-data-dir", type=Path, required=True)
    p_prep.add_argument("--font-mount", type=Path, required=True)
    p_prep.add_argument("--fontconfig-out", type=Path, required=True)
    p_prep.add_argument("--include-cjk", action="store_true")
    p_prep.add_argument("--font-platform", default=None, choices=["windows", "macos"])
    p_prep.add_argument("--color-scheme", default="light", choices=["light", "dark"])

    args = parser.parse_args(argv)

    if args.cmd == "prepare-profile":
        xml = render_profile_fontconfig_xml(
            args.font_mount,
            include_cjk_fonts=args.include_cjk,
            platform=args.font_platform,
        )
        args.fontconfig_out.parent.mkdir(parents=True, exist_ok=True)
        args.fontconfig_out.write_text(xml, encoding="utf-8")
        sync_chromium_theme_preferences(args.user_data_dir, args.color_scheme)
        write_gtk3_upload_bookmark(Path(os.environ.get("HOME", "/tmp")))
        sys.stdout.write(json.dumps({"prepared": True, "fontconfig": str(args.fontconfig_out)}) + "\n")
        sys.stdout.flush()
        return 0

    if args.cmd == "capture-once":
        daemon = GuestSandboxDaemon(display=args.display, width=args.width, height=args.height)
        daemon.start_display_stack()
        try:
            pkt_bytes = daemon.capture_once_cbsf()
            second_pkt = daemon.capture_once_cbsf()
            if pkt_bytes is None:
                return 2
            args.out_cbsf.write_bytes(pkt_bytes)
            if args.out_png is not None and daemon._last_rgba is not None:
                args.out_png.write_bytes(encode_rgba_to_png(daemon._last_rgba, args.width, args.height))
            sys.stdout.write(
                json.dumps(
                    {
                        "first_frame_bytes": len(pkt_bytes),
                        "static_second_frame_emitted": second_pkt is not None,
                    }
                )
                + "\n"
            )
            sys.stdout.flush()
            return 0
        finally:
            if daemon.reader is not None:
                daemon.reader.close()
            for proc in (daemon.openbox_proc, daemon.xvfb_proc):
                if proc is not None and proc.poll() is None:
                    proc.terminate()

    if args.cmd == "zygote":
        tcp_pair: tuple[str, int] | None = None
        if args.control_tcp:
            h, p_str = str(args.control_tcp).rsplit(":", 1)
            tcp_pair = (h, int(p_str))
        daemon = GuestSandboxDaemon(
            display=args.display,
            width=args.width,
            height=args.height,
            control_sock=args.control_sock,
            control_tcp=tcp_pair,
            ready_file=args.ready_file,
            launch_spec_path=args.launch_spec,
        )
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, daemon._stop_event.set)
        try:
            loop.run_until_complete(daemon.serve())
        finally:
            loop.close()
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
