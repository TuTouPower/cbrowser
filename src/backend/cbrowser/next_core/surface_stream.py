"""Shared-memory dirty-rect 3-state surface stream, structured Unicode input,
exclusive focus token with auto key-release, and 3-tier clipboard gate.

Replaces full-frame CPU software video encoding and dynamic X11 keymap rebinding
while fixing Loopholes #04, #05, #11, and #12.
"""

from __future__ import annotations

import enum
import zlib
from dataclasses import dataclass


class StreamMode(str, enum.Enum):
    STATIC_ZERO_FRAME = "static_zero_frame"
    LOSSLESS_DIRTY_TILES = "lossless_dirty_tiles"
    REGIONAL_MOTION = "regional_motion"


class ClipboardMode(str, enum.Enum):
    ISOLATED = "isolated"
    PASTE_ONLY = "paste_only"
    SEAMLESS = "seamless"


class InputKind(str, enum.Enum):
    KEY_DOWN = "key_down"
    KEY_UP = "key_up"
    POINTER_DOWN = "pointer_down"
    POINTER_UP = "pointer_up"
    POINTER_MOVE = "pointer_move"
    WHEEL = "wheel"
    IME_PREEDIT = "ime_preedit"
    TEXT_COMMIT = "text_commit"


@dataclass(frozen=True)
class DirtyRect:
    x: int
    y: int
    width: int
    height: int
    raw_rgba: bytes


@dataclass(frozen=True)
class SurfaceFramePacket:
    frame_seq: int
    mode: StreamMode
    scroll_dx: int
    scroll_dy: int
    tiles: tuple[tuple[int, int, int, int, bytes], ...]
    transmitted_bytes: int


@dataclass(frozen=True)
class InputEventFrame:
    viewer_id: str
    kind: InputKind
    code: str = ""
    key: str = ""
    text: str = ""
    x: int = 0
    y: int = 0
    delta_x: float = 0.0
    delta_y: float = 0.0


@dataclass(frozen=True)
class PaneViewportTransform:
    """Local workbench vector scaling keeping remote sandbox screen geometry locked (#05)."""

    remote_width: int
    remote_height: int
    pane_width: int
    pane_height: int
    scale: float
    offset_x: float
    offset_y: float


def compute_pane_transform(
    *,
    remote_width: int,
    remote_height: int,
    pane_width: int,
    pane_height: int,
) -> PaneViewportTransform:
    if remote_width <= 0 or remote_height <= 0 or pane_width <= 0 or pane_height <= 0:
        raise ValueError("viewport dimensions must be positive")
    scale = min(pane_width / remote_width, pane_height / remote_height)
    drawn_w = remote_width * scale
    drawn_h = remote_height * scale
    return PaneViewportTransform(
        remote_width=remote_width,
        remote_height=remote_height,
        pane_width=pane_width,
        pane_height=pane_height,
        scale=round(scale, 6),
        offset_x=round((pane_width - drawn_w) / 2.0, 3),
        offset_y=round((pane_height - drawn_h) / 2.0, 3),
    )


class SurfaceSessionController:
    """Per-profile display surface & input/clipboard arbiter."""

    def __init__(
        self,
        *,
        remote_width: int,
        remote_height: int,
        clipboard_mode: ClipboardMode = ClipboardMode.PASTE_ONLY,
    ) -> None:
        self.remote_width = remote_width
        self.remote_height = remote_height
        self.clipboard_mode = clipboard_mode

        self.frame_seq = 0
        self._consecutive_high_damage_frames = 0
        self.active_viewers: set[str] = set()
        self.focused_viewer_id: str | None = None
        self._pressed_keys_by_viewer: dict[str, set[str]] = {}
        self._pressed_buttons_by_viewer: dict[str, set[str]] = {}

        self.injected_events: list[InputEventFrame] = []
        self.committed_texts: list[str] = []
        self.sandbox_clipboard_text: str = ""

    def compose_next_frame(
        self,
        dirty_rects: list[DirtyRect],
        *,
        scroll_dx: int = 0,
        scroll_dy: int = 0,
    ) -> SurfaceFramePacket | None:
        """Zero-frame when static, lossless tiles on UI edits, regional motion on video."""
        if not self.active_viewers:
            return None
        if not dirty_rects and scroll_dx == 0 and scroll_dy == 0:
            self._consecutive_high_damage_frames = 0
            return None

        total_area = self.remote_width * self.remote_height
        dirty_area = sum(r.width * r.height for r in dirty_rects)
        if dirty_area >= total_area * 0.20:
            self._consecutive_high_damage_frames += 1
        else:
            self._consecutive_high_damage_frames = 0

        mode = (
            StreamMode.REGIONAL_MOTION
            if self._consecutive_high_damage_frames >= 3
            else StreamMode.LOSSLESS_DIRTY_TILES
        )
        level = 1 if mode == StreamMode.REGIONAL_MOTION else 3
        encoded_tiles: list[tuple[int, int, int, int, bytes]] = []
        byte_count = 0
        for r in dirty_rects:
            compressed = zlib.compress(r.raw_rgba, level=level)
            encoded_tiles.append((r.x, r.y, r.width, r.height, compressed))
            byte_count += len(compressed)

        self.frame_seq += 1
        return SurfaceFramePacket(
            frame_seq=self.frame_seq,
            mode=mode,
            scroll_dx=scroll_dx,
            scroll_dy=scroll_dy,
            tiles=tuple(encoded_tiles),
            transmitted_bytes=byte_count,
        )

    def attach_viewer(self, viewer_id: str) -> None:
        self.active_viewers.add(viewer_id)
        self._pressed_keys_by_viewer.setdefault(viewer_id, set())
        self._pressed_buttons_by_viewer.setdefault(viewer_id, set())
        if self.focused_viewer_id is None:
            self.focused_viewer_id = viewer_id

    def focus_viewer(self, viewer_id: str) -> list[InputEventFrame]:
        if viewer_id not in self.active_viewers:
            raise KeyError(f"unknown viewer_id: {viewer_id}")
        released: list[InputEventFrame] = []
        if self.focused_viewer_id and self.focused_viewer_id != viewer_id:
            released = self.blur_viewer(self.focused_viewer_id)
        self.focused_viewer_id = viewer_id
        return released

    def blur_viewer(self, viewer_id: str) -> list[InputEventFrame]:
        """Synthesize release events for all held modifiers/keys/buttons on blur (#11)."""
        synthesized: list[InputEventFrame] = []
        held_keys = self._pressed_keys_by_viewer.get(viewer_id, set())
        for code in sorted(held_keys):
            ev = InputEventFrame(viewer_id=viewer_id, kind=InputKind.KEY_UP, code=code)
            self.injected_events.append(ev)
            synthesized.append(ev)
        held_keys.clear()

        held_buttons = self._pressed_buttons_by_viewer.get(viewer_id, set())
        for btn in sorted(held_buttons):
            ev = InputEventFrame(viewer_id=viewer_id, kind=InputKind.POINTER_UP, code=btn)
            self.injected_events.append(ev)
            synthesized.append(ev)
        held_buttons.clear()

        if self.focused_viewer_id == viewer_id:
            self.focused_viewer_id = None
        return synthesized

    def detach_viewer(self, viewer_id: str) -> list[InputEventFrame]:
        released = self.blur_viewer(viewer_id)
        self.active_viewers.discard(viewer_id)
        self._pressed_keys_by_viewer.pop(viewer_id, None)
        self._pressed_buttons_by_viewer.pop(viewer_id, None)
        if self.focused_viewer_id is None and self.active_viewers:
            self.focused_viewer_id = next(iter(self.active_viewers))
        return released

    def handle_input(self, event: InputEventFrame) -> bool:
        """Accept input solely from the focused viewer; commit arbitrary Unicode directly (#12)."""
        if event.viewer_id != self.focused_viewer_id:
            return False

        if event.kind == InputKind.KEY_DOWN:
            self._pressed_keys_by_viewer[event.viewer_id].add(event.code)
        elif event.kind == InputKind.KEY_UP:
            self._pressed_keys_by_viewer[event.viewer_id].discard(event.code)
        elif event.kind == InputKind.POINTER_DOWN:
            self._pressed_buttons_by_viewer[event.viewer_id].add(event.code or "primary")
        elif event.kind == InputKind.POINTER_UP:
            self._pressed_buttons_by_viewer[event.viewer_id].discard(event.code or "primary")
        elif event.kind == InputKind.TEXT_COMMIT:
            self.committed_texts.append(event.text)

        self.injected_events.append(event)
        return True

    def sync_host_clipboard_on_focus(self, viewer_id: str, host_text: str) -> bool:
        """Automatic focus-triggered clipboard sync is blocked unless explicitly SEAMLESS."""
        if viewer_id != self.focused_viewer_id:
            return False
        if self.clipboard_mode != ClipboardMode.SEAMLESS:
            return False
        self.sandbox_clipboard_text = host_text
        return True

    def explicit_paste_from_host(self, viewer_id: str, host_text: str) -> bool:
        """Explicit user paste gesture injects into the focused pane only in PASTE_ONLY/SEAMLESS."""
        if viewer_id != self.focused_viewer_id:
            return False
        if self.clipboard_mode == ClipboardMode.ISOLATED:
            return False
        self.sandbox_clipboard_text = host_text
        self.committed_texts.append(host_text)
        return True

    def read_sandbox_clipboard_to_host(self, viewer_id: str) -> str | None:
        if viewer_id != self.focused_viewer_id:
            return None
        if self.clipboard_mode != ClipboardMode.SEAMLESS:
            return None
        return self.sandbox_clipboard_text
