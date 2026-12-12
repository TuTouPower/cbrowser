import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NativeSurfaceCanvas, mapClientPointToRemote } from "./NativeSurfaceCanvas";

class FakeSurfaceSocket {
  static instances: FakeSurfaceSocket[] = [];
  static readonly OPEN = 1;
  readyState = FakeSurfaceSocket.OPEN;
  binaryType = "arraybuffer";
  sent: Record<string, unknown>[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;

  constructor(public readonly url: string) {
    FakeSurfaceSocket.instances.push(this);
  }

  send(raw: string): void {
    this.sent.push(JSON.parse(raw) as Record<string, unknown>);
  }

  close(): void {
    this.readyState = 3;
  }
}

describe("p195 NativeSurfaceCanvas fullscreen scaling, letterbox coords, and X11 input", () => {
  beforeEach(() => {
    FakeSurfaceSocket.instances = [];
    vi.stubGlobal("WebSocket", FakeSurfaceSocket);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("maps client coordinates accurately across letterboxed object-contain rects", () => {
    // Container 1600x1000 (16:10) displaying 1920x1080 (16:9):
    // drawn box is 1600x900 centered vertically (top offset = 50, bottom = 950).
    const rect = { left: 0, top: 0, width: 1600, height: 1000 };
    expect(mapClientPointToRemote(0, 50, rect, 1920, 1080)).toEqual({ x: 0, y: 0 });
    expect(mapClientPointToRemote(800, 500, rect, 1920, 1080)).toEqual({ x: 960, y: 540 });
    expect(mapClientPointToRemote(1600, 950, rect, 1920, 1080)).toEqual({ x: 1920, y: 1080 });
    expect(
      mapClientPointToRemote(
        250,
        150,
        { left: 50, top: 50, width: 400, height: 200 },
        1920,
        1080,
      ),
    ).toEqual({ x: 960, y: 540 });
  });

  it("fills stage with h-full w-full, syncs surface_info dimensions, and avoids duplicate text_commit on keyDown", () => {
    const wireSpy = vi.fn();
    const { container } = render(
      <NativeSurfaceCanvas
        profileId="prf_94"
        remoteWidth={1920}
        remoteHeight={1080}
        focused={true}
        clipboardMode="paste_only"
        wsUrl="wss://127.0.0.1:18443/stream/prf_94/surface"
        onFocusRequest={() => undefined}
        sendWireMessage={wireSpy}
      />,
    );

    const canvas = container.querySelector("canvas")!;
    expect(canvas.className).toContain("h-full");
    expect(canvas.className).toContain("w-full");
    expect(canvas.className).toContain("object-contain");

    const sock = FakeSurfaceSocket.instances[0]!;
    act(() => {
      sock.onopen?.();
      sock.onmessage?.({
        data: JSON.stringify({ type: "surface_info", width: 1600, height: 900 }),
      });
    });
    expect(canvas.width).toBe(1600);
    expect(canvas.height).toBe(900);

    vi.spyOn(canvas, "getBoundingClientRect").mockReturnValue({
      x: 0,
      y: 0,
      left: 0,
      top: 0,
      width: 800,
      height: 450,
      right: 800,
      bottom: 450,
      toJSON: () => ({}),
    } as DOMRect);

    sock.sent = [];
    fireEvent.mouseDown(canvas, { clientX: 400, clientY: 225, button: 2 });
    fireEvent.mouseUp(canvas, { clientX: 400, clientY: 225, button: 2 });
    expect(sock.sent).toEqual([
      { action: "input", kind: "pointer_down", code: "2", x: 800, y: 450 },
      { action: "input", kind: "pointer_up", code: "2", x: 800, y: 450 },
    ]);

    sock.sent = [];
    const surfaceRoot = screen.getByTestId("sess-surface-prf_94");
    fireEvent.keyDown(surfaceRoot, { code: "KeyA", key: "a" });
    fireEvent.keyUp(surfaceRoot, { code: "KeyA", key: "a" });
    // Single key_down + key_up (no duplicate text_commit for ASCII key presses)
    expect(sock.sent).toEqual([
      { action: "input", kind: "key_down", code: "KeyA", key: "a" },
      { action: "input", kind: "key_up", code: "KeyA", key: "a" },
    ]);

    // CJK IME compositionEnd still dispatches text_commit & Process/229 keys are ignored
    sock.sent = [];
    const imeInput = surfaceRoot.querySelector("textarea")!;
    expect(imeInput).not.toBeNull();
    fireEvent.mouseDown(canvas, { clientX: 400, clientY: 225, button: 0 });
    expect(document.activeElement).toBe(imeInput);
    sock.sent = [];
    fireEvent.keyDown(imeInput, { code: "KeyZ", key: "Process" });
    fireEvent.keyUp(imeInput, { code: "KeyZ", key: "Process" });
    // macOS Chrome IME first key fires key='d' with keyCode=229 before compositionStart
    fireEvent.keyDown(imeInput, { code: "KeyD", key: "d", keyCode: 229, which: 229 });
    fireEvent.keyUp(imeInput, { code: "KeyD", key: "d", keyCode: 229, which: 229 });
    expect(sock.sent).toEqual([]);
    // If a key was held when compositionStart fires, it MUST be released immediately (never stuck repeating)
    fireEvent.keyDown(imeInput, { code: "KeyD", key: "d" });
    fireEvent.compositionStart(imeInput);
    fireEvent.compositionEnd(imeInput, { data: "抖音" });
    expect(sock.sent).toEqual([
      { action: "input", kind: "key_down", code: "KeyD", key: "d" },
      { action: "input", kind: "key_up", code: "KeyD" },
      { action: "input", kind: "text_commit", text: "抖音" },
    ]);
    expect(imeInput.value).toBe("");
    // macOS Meta release releases any held letter key (Cmd+A/Cmd+V swallow letter keyup)
    sock.sent = [];
    fireEvent.keyDown(imeInput, { code: "MetaLeft", key: "Meta", metaKey: true });
    fireEvent.keyDown(imeInput, { code: "KeyA", key: "a", metaKey: true });
    fireEvent.keyUp(imeInput, { code: "MetaLeft", key: "Meta" });
    expect(sock.sent).toEqual([
      { action: "input", kind: "key_down", code: "MetaLeft", key: "Meta" },
      { action: "input", kind: "key_down", code: "KeyA", key: "a" },
      { action: "input", kind: "key_up", code: "MetaLeft", key: "Meta" },
      { action: "input", kind: "key_up", code: "KeyA" },
    ]);
  });
});
