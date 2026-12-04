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
import signal
import struct
import subprocess
import sys
import time
import urllib.request
import zlib
from pathlib import Path
from typing import Any

from .control_server import encode_surface_packet
from .linux_sandbox_driver import (
    render_nftables_atomic_ruleset,
    render_profile_fontconfig_xml,
    sync_chromium_theme_preferences,
    translate_structured_input_to_cdp,
)
from .sandbox_zygote import EgressRuleSet
from .surface_stream import DirtyRect, SurfaceSessionController

logger = logging.getLogger("cbrowser.next_core.guest_daemon")

_FRAME_LEN_STRUCT = struct.Struct("!BI")  # kind (1=JSON, 2=CBSF binary), length
KIND_JSON = 1
KIND_CBSF = 2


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


def write_gtk3_upload_bookmark(home_dir: Path, upload_dir: Path = Path("/exchange/uploads")) -> Path:
    """Register `/exchange/uploads` in GTK3 bookmarks so Chromium file picker shows it directly."""
    bm_path = home_dir / ".config" / "gtk-3.0" / "bookmarks"
    bm_path.parent.mkdir(parents=True, exist_ok=True)
    entry = f"file://{upload_dir.as_posix()} Uploads\n"
    existing = bm_path.read_text(encoding="utf-8") if bm_path.is_file() else ""
    if entry.strip() not in existing.splitlines():
        bm_path.write_text(existing + entry, encoding="utf-8")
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
        view = memoryview(rgba)
        stride = self.width * 4
        dirty: list[DirtyRect] = []
        ts = self.tile_size

        for ty in range(0, self.height, ts):
            th = min(ts, self.height - ty)
            for tx in range(0, self.width, ts):
                tw = min(ts, self.width - tx)
                tile_buf = bytearray(tw * th * 4)
                row_bytes = tw * 4
                for row in range(th):
                    src_off = (ty + row) * stride + tx * 4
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
        self._root = self._x11.XDefaultRootWindow(self._dpy)

    def capture_rgba(self) -> bytes:
        zpixmap = 2
        all_planes = 0xFFFFFFFF
        img_ptr = self._x11.XGetImage(
            self._dpy,
            self._root,
            0,
            0,
            self.width,
            self.height,
            all_planes,
            zpixmap,
        )
        if not img_ptr:
            raise RuntimeError("XGetImage failed")
        try:
            img = img_ptr.contents
            raw_bgra = ctypes.string_at(img.data, img.bytes_per_line * img.height)
            out = bytearray(self.width * self.height * 4)
            bpp = img.bits_per_pixel // 8
            if bpp == 4 and img.bytes_per_line == self.width * 4:
                # Fast slice swap BGRA -> RGBA with opaque alpha
                out[0::4] = raw_bgra[2::4]
                out[1::4] = raw_bgra[1::4]
                out[2::4] = raw_bgra[0::4]
                out[3::4] = b"\xff" * (self.width * self.height)
            else:
                for y in range(self.height):
                    row_off = y * img.bytes_per_line
                    dst_row = y * self.width * 4
                    for x in range(self.width):
                        px = row_off + x * bpp
                        dx = dst_row + x * 4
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


class GuestSandboxDaemon:
    """In-container daemon bridging Xvfb/X11, nftables, CDP input, and UDS CBSF streaming."""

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
        self.browser_proc: subprocess.Popen[bytes] | None = None
        self.reader: X11FramebufferReader | None = None
        self.tracker = TileDiffTracker(width, height, tile_size=128)
        self.surface = SurfaceSessionController(remote_width=width, remote_height=height)
        self.surface.attach_viewer("host_hub")
        self._clients: set[asyncio.StreamWriter] = set()
        self._last_rgba: bytes | None = None
        self._last_write_bytes: int = 0
        self._stop_event = asyncio.Event()
        self._cdp_ws: Any = None
        self._cdp_seq: int = 1
        self._cdp_port: int | None = None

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
                    "-ac",
                    "+extension",
                    "MIT-SHM",
                    "+extension",
                    "DAMAGE",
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
            self.openbox_proc = subprocess.Popen(
                ["openbox"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except FileNotFoundError:
            self.openbox_proc = None
        self.reader = X11FramebufferReader(self.display, self.width, self.height)
        self._launch_browser_if_configured()
        self.ready_file.write_text(f"ready:{self.display}:{self.width}x{self.height}\n", encoding="utf-8")

    def _launch_browser_if_configured(self) -> None:
        if self.launch_spec_path is None or not self.launch_spec_path.is_file():
            return
        spec = json.loads(self.launch_spec_path.read_text(encoding="utf-8"))
        nft_file = spec.get("nft_file")
        if nft_file and Path(str(nft_file)).is_file() and spec.get("apply_nftables", False):
            apply_nftables_ruleset(Path(str(nft_file)).read_text(encoding="utf-8"))

        user_data_dir = Path(str(spec.get("user_data_dir") or "/data/profile"))
        color_scheme = str(spec.get("color_scheme") or "light")
        try:
            sync_chromium_theme_preferences(user_data_dir, color_scheme)
        except OSError:
            pass

        home_dir = Path("/tmp/cbrowser-home")
        home_dir.mkdir(parents=True, exist_ok=True)
        write_gtk3_upload_bookmark(home_dir)

        argv = [str(a) for a in spec.get("chrome_argv") or []]
        if not argv or not Path(argv[0]).is_file():
            return

        # Ensure deterministic loopback CDP port for structured input injection
        cdp_port = int(spec.get("cdp_port") or 9222)
        argv = [a for a in argv if not a.startswith("--remote-debugging-port=")]
        argv.append(f"--remote-debugging-port={cdp_port}")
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
        if spec.get("fontconfig_file"):
            env["FONTCONFIG_FILE"] = str(spec["fontconfig_file"])

        # Drop privileges to uid/gid 1000 (cbrowser) if daemon started as root for nftables setup
        drop_kwargs: dict[str, Any] = {}
        if os.geteuid() == 0:
            try:
                os.chown(home_dir, 1000, 1000)
                for p in home_dir.rglob("*"):
                    os.chown(p, 1000, 1000)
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

    async def _dispatch_cdp_input(self, method: str, params: dict[str, Any]) -> bool:
        if self._cdp_port is None:
            return False
        try:
            import websockets
        except ImportError:
            return False

        if self._cdp_ws is None:
            try:
                raw = await asyncio.to_thread(
                    lambda: urllib.request.urlopen(f"http://127.0.0.1:{self._cdp_port}/json", timeout=1.5).read()
                )
                targets = json.loads(raw.decode("utf-8"))
                page = next(
                    (t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")),
                    None,
                )
                if page is None:
                    return False
                self._cdp_ws = await websockets.connect(str(page["webSocketDebuggerUrl"]))
            except Exception:  # noqa: BLE001
                return False

        try:
            self._cdp_seq += 1
            await self._cdp_ws.send(json.dumps({"id": self._cdp_seq, "method": method, "params": params}))
            return True
        except Exception:  # noqa: BLE001
            self._cdp_ws = None
            return False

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

    async def _capture_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._clients and self.reader is not None:
                pkt_bytes = await asyncio.to_thread(self.capture_once_cbsf)
                if pkt_bytes is not None:
                    dead: list[asyncio.StreamWriter] = []
                    for w in list(self._clients):
                        try:
                            await write_uds_frame(w, KIND_CBSF, pkt_bytes)
                        except OSError:
                            dead.append(w)
                    for w in dead:
                        self._clients.discard(w)
            await asyncio.sleep(1.0 / 20.0)

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._clients.add(writer)
        self.tracker.reset()
        try:
            await write_uds_frame(writer, KIND_JSON, json.dumps({"hello": "guest_ready"}).encode("utf-8"))
            while not self._stop_event.is_set():
                frame = await read_uds_frame(reader)
                if frame is None:
                    break
                kind, payload = frame
                if kind != KIND_JSON:
                    continue
                cmd = json.loads(payload.decode("utf-8"))
                action = cmd.get("action")
                if action == "capture_preview":
                    if self._last_rgba is None and self.reader is not None:
                        self._last_rgba = await asyncio.to_thread(self.reader.capture_rgba)
                    png_b64 = (
                        base64.b64encode(encode_rgba_to_png(self._last_rgba, self.width, self.height)).decode("ascii")
                        if self._last_rgba is not None
                        else ""
                    )
                    resp = json.dumps({"ok": True, "png_b64": png_b64}).encode("utf-8")
                    await write_uds_frame(writer, KIND_JSON, resp)
                elif action == "write_bytes":
                    pid = self.browser_proc.pid if self.browser_proc and self.browser_proc.poll() is None else os.getpid()
                    current = read_proc_write_bytes(pid)
                    delta = max(0, current - self._last_write_bytes)
                    self._last_write_bytes = current
                    resp = json.dumps({"ok": True, "pending_write_bytes": delta}).encode("utf-8")
                    await write_uds_frame(writer, KIND_JSON, resp)
                elif action == "input":
                    cdp_cmd = translate_structured_input_to_cdp(
                        str(cmd["kind"]),
                        code=str(cmd.get("code", "")),
                        text=str(cmd.get("text", "")),
                        x=int(cmd.get("x", 0)),
                        y=int(cmd.get("y", 0)),
                        delta_x=float(cmd.get("delta_x", 0.0)),
                        delta_y=float(cmd.get("delta_y", 0.0)),
                    )
                    dispatched = await self._dispatch_cdp_input(cdp_cmd.method, cdp_cmd.params)
                    resp = json.dumps({"ok": True, "cdp_method": cdp_cmd.method, "dispatched": dispatched}).encode("utf-8")
                    await write_uds_frame(writer, KIND_JSON, resp)
                elif action == "refresh_egress":
                    rules = EgressRuleSet(
                        proxy_enforced=bool(cmd["proxy_enforced"]),
                        allowed_endpoints=tuple((str(ip), int(port)) for ip, port in cmd.get("allowed_endpoints", ())),
                        allow_loopback_dns=bool(cmd.get("allow_loopback_dns", False)),
                        default_policy=str(cmd.get("default_policy", "DROP")),
                    )
                    nft_script = render_nftables_atomic_ruleset(rules)
                    apply_nftables_ruleset(nft_script)
                    await write_uds_frame(writer, KIND_JSON, json.dumps({"ok": True}).encode("utf-8"))
                elif action == "request_keyframe":
                    self.tracker.reset()
                    await write_uds_frame(writer, KIND_JSON, json.dumps({"ok": True}).encode("utf-8"))
                elif action == "stop":
                    await write_uds_frame(writer, KIND_JSON, json.dumps({"ok": True}).encode("utf-8"))
                    self._stop_event.set()
                    break
        finally:
            self._clients.discard(writer)
            writer.close()

    async def serve(self) -> None:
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
        try:
            await self._stop_event.wait()
        finally:
            cap_task.cancel()
            for srv in servers:
                srv.close()
                await srv.wait_closed()
            if self.reader is not None:
                self.reader.close()
            for proc in (self.browser_proc, self.openbox_proc, self.xvfb_proc):
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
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
    p_prep.add_argument("--color-scheme", default="light", choices=["light", "dark"])

    args = parser.parse_args(argv)

    if args.cmd == "prepare-profile":
        xml = render_profile_fontconfig_xml(args.font_mount, include_cjk_fonts=args.include_cjk)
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
