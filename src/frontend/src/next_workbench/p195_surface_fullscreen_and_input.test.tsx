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

  it("t0388: opens with the current clipboard mode and focus after changes during connection", () => {
    const props = {
      profileId: "connecting",
      remoteWidth: 800,
      remoteHeight: 600,
      wsUrl: "ws://localhost/stream/connecting/surface",
      onFocusRequest: () => undefined,
    };
    const { rerender } = render(
      <NativeSurfaceCanvas {...props} focused={false} clipboardMode="isolated" />,
    );
    const sock = FakeSurfaceSocket.instances[0]!;
    sock.readyState = 0;
    sock.sent = [];
    rerender(<NativeSurfaceCanvas {...props} focused clipboardMode="seamless" />);
    sock.readyState = FakeSurfaceSocket.OPEN;
    sock.onopen?.();
    expect(sock.sent).toContainEqual({ action: "clipboard_mode", mode: "seamless" });
    expect(sock.sent).toContainEqual({ action: "focus" });
  });

  it("t0388: suppresses remote KeyV leak on Cmd+V/Ctrl+V, maps Cmd+C/Cmd+X to remote Ctrl shortcuts, and syncs clipboard_update only in focused seamless secure context", async () => {
    Object.defineProperty(window, "isSecureContext", {
      value: true,
      configurable: true,
    });
    const writeText = vi.fn(async () => undefined);
    const readText = vi.fn(async () => "should-never-read");
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText, readText },
      configurable: true,
    });

    const { rerender } = render(
      <NativeSurfaceCanvas
        profileId="prf_clip"
        remoteWidth={1920}
        remoteHeight={1080}
        focused={true}
        clipboardMode="seamless"
        wsUrl="ws://127.0.0.1:56661/stream/prf_clip/surface"
        onFocusRequest={() => undefined}
      />,
    );

    const sock = FakeSurfaceSocket.instances[0]!;
    act(() => {
      sock.onopen?.();
    });
    const surfaceRoot = screen.getByTestId("sess-surface-prf_clip");
    const imeInput = surfaceRoot.querySelector("textarea")!;

    // 1. Cmd+V: releases held MetaLeft, never sends key_down KeyV, lets onPaste emit paste
    sock.sent = [];
    fireEvent.keyDown(imeInput, { code: "MetaLeft", key: "Meta", metaKey: true });
    const cmdVNotPrevented = fireEvent.keyDown(imeInput, {
      code: "KeyV",
      key: "v",
      metaKey: true,
    });
    expect(cmdVNotPrevented).toBe(true);
    fireEvent.paste(imeInput, {
      clipboardData: { getData: (fmt: string) => (fmt === "text/plain" ? "HOST_PASTE_1" : "") },
    });
    fireEvent.keyUp(imeInput, { code: "MetaLeft", key: "Meta" });
    expect(sock.sent).toEqual([
      { action: "input", kind: "key_down", code: "MetaLeft", key: "Meta" },
      { action: "input", kind: "key_up", code: "MetaLeft" },
      { action: "paste", text: "HOST_PASTE_1" },
    ]);

    // 2. Ctrl+V: never sends key_down KeyV (avoids double paste), lets onPaste emit paste
    sock.sent = [];
    fireEvent.keyDown(imeInput, { code: "ControlLeft", key: "Control", ctrlKey: true });
    const ctrlVNotPrevented = fireEvent.keyDown(imeInput, {
      code: "KeyV",
      key: "v",
      ctrlKey: true,
    });
    expect(ctrlVNotPrevented).toBe(true);
    fireEvent.paste(imeInput, {
      clipboardData: { getData: (fmt: string) => (fmt === "text/plain" ? "HOST_PASTE_2" : "") },
    });
    fireEvent.keyUp(imeInput, { code: "ControlLeft", key: "Control" });
    expect(sock.sent).toEqual([
      { action: "input", kind: "key_down", code: "ControlLeft", key: "Control" },
      { action: "paste", text: "HOST_PASTE_2" },
      { action: "input", kind: "key_up", code: "ControlLeft", key: "Control" },
    ]);

    // 3. Cmd+C & Cmd+X: prevents host default, releases MetaLeft, synthesizes remote Ctrl+C / Ctrl+X
    for (const [code, key] of [
      ["KeyC", "c"],
      ["KeyX", "x"],
    ] as const) {
      sock.sent = [];
      fireEvent.keyDown(imeInput, { code: "MetaLeft", key: "Meta", metaKey: true });
      const evAllowed = fireEvent.keyDown(imeInput, { code, key, metaKey: true });
      expect(evAllowed).toBe(false);
      fireEvent.keyUp(imeInput, { code: "MetaLeft", key: "Meta" });
      expect(sock.sent).toEqual([
        { action: "input", kind: "key_down", code: "MetaLeft", key: "Meta" },
        { action: "input", kind: "key_up", code: "MetaLeft" },
        { action: "input", kind: "key_down", code: "ControlLeft", key: "Control" },
        { action: "input", kind: "key_down", code, key },
        { action: "input", kind: "key_up", code, key },
        { action: "input", kind: "key_up", code: "ControlLeft", key: "Control" },
      ]);
    }

    // 4. Ctrl+Shift+C (DevTools) is NOT intercepted as copy shortcut
    sock.sent = [];
    fireEvent.keyDown(imeInput, { code: "ControlLeft", key: "Control", ctrlKey: true });
    fireEvent.keyDown(imeInput, {
      code: "ShiftLeft",
      key: "Shift",
      ctrlKey: true,
      shiftKey: true,
    });
    fireEvent.keyDown(imeInput, {
      code: "KeyC",
      key: "C",
      ctrlKey: true,
      shiftKey: true,
    });
    expect(sock.sent).toContainEqual({
      action: "input",
      kind: "key_down",
      code: "KeyC",
      key: "C",
    });
    fireEvent.keyUp(imeInput, { code: "KeyC", key: "C" });
    fireEvent.keyUp(imeInput, { code: "ShiftLeft", key: "Shift" });
    fireEvent.keyUp(imeInput, { code: "ControlLeft", key: "Control" });

    const toolbar = document.createElement("button");
    document.body.appendChild(toolbar);
    toolbar.focus();
    sock.onmessage?.({ data: JSON.stringify({ type: "clipboard_update", text: "OUTSIDE" }) });
    expect(writeText).not.toHaveBeenCalled();
    toolbar.remove();
    imeInput.focus();

    // 5. Remote clipboard_update writes to host clipboard when focused + seamless + secure context
    act(() => {
      sock.onmessage?.({
        data: JSON.stringify({ type: "clipboard_update", text: "SANDBOX_COPIED_1" }),
      });
    });
    expect(writeText).toHaveBeenCalledWith("SANDBOX_COPIED_1");
    expect(readText).not.toHaveBeenCalled();

    // 6. Unfocused pane or non-secure LAN HTTP silently skips host clipboard write
    writeText.mockClear();
    rerender(
      <NativeSurfaceCanvas
        profileId="prf_clip"
        remoteWidth={1920}
        remoteHeight={1080}
        focused={false}
        clipboardMode="seamless"
        wsUrl="ws://127.0.0.1:56661/stream/prf_clip/surface"
        onFocusRequest={() => undefined}
      />,
    );
    act(() => {
      sock.onmessage?.({
        data: JSON.stringify({ type: "clipboard_update", text: "IGNORED_UNFOCUSED" }),
      });
    });
    expect(writeText).not.toHaveBeenCalled();

    Object.defineProperty(window, "isSecureContext", {
      value: false,
      configurable: true,
    });
    rerender(
      <NativeSurfaceCanvas
        profileId="prf_clip"
        remoteWidth={1920}
        remoteHeight={1080}
        focused={true}
        clipboardMode="seamless"
        wsUrl="ws://127.0.0.1:56661/stream/prf_clip/surface"
        onFocusRequest={() => undefined}
      />,
    );
    act(() => {
      sock.onmessage?.({
        data: JSON.stringify({ type: "clipboard_update", text: "IGNORED_INSECURE" }),
      });
    });
    expect(writeText).not.toHaveBeenCalled();

    // 7. When navigator.clipboard.writeText rejects (e.g. Playwright headless without clipboard-write perm),
    // fallback uses execCommand("copy") and restores focus to imeInput without emitting blur.
    Object.defineProperty(window, "isSecureContext", {
      value: true,
      configurable: true,
    });
    imeInput.focus();
    const failingWriteText = vi.fn(async () => {
      throw new DOMException("NotAllowedError");
    });
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: failingWriteText, readText },
      configurable: true,
    });
    const origExecCommand = document.execCommand;
    const execCommandSpy = vi.fn(() => true);
    document.execCommand = execCommandSpy;
    sock.sent = [];
    try {
      await act(async () => {
        sock.onmessage?.({
          data: JSON.stringify({ type: "clipboard_update", text: "FALLBACK_HOST_SYNC" }),
        });
        await Promise.resolve();
        await Promise.resolve();
      });
      expect(failingWriteText).toHaveBeenCalledWith("FALLBACK_HOST_SYNC");
      expect(execCommandSpy).toHaveBeenCalledWith("copy");
      expect(document.activeElement).toBe(imeInput);
      expect(sock.sent).toEqual([]);
      execCommandSpy.mockClear();
      await act(async () => {
        sock.onmessage?.({ data: JSON.stringify({ type: "clipboard_update", text: "LATE" }) });
        imeInput.blur();
      });
      expect(execCommandSpy).not.toHaveBeenCalled();
      expect(document.activeElement).not.toBe(imeInput);
    } finally {
      document.execCommand = origExecCommand;
    }

    // 8. Isolated mode blocks host paste/write, while mapping Cmd+V/C/X to sandbox-local Ctrl+V/C/X
    writeText.mockClear();
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText, readText },
      configurable: true,
    });
    rerender(
      <NativeSurfaceCanvas
        profileId="prf_clip"
        remoteWidth={1920}
        remoteHeight={1080}
        focused={true}
        clipboardMode="isolated"
        wsUrl="ws://127.0.0.1:56661/stream/prf_clip/surface"
        onFocusRequest={() => undefined}
      />,
    );
    sock.sent = [];
    fireEvent.keyDown(imeInput, { code: "MetaLeft", key: "Meta", metaKey: true });
    const isoCmdVAllowed = fireEvent.keyDown(imeInput, {
      code: "KeyV",
      key: "v",
      metaKey: true,
    });
    expect(isoCmdVAllowed).toBe(false);
    fireEvent.paste(imeInput, {
      clipboardData: { getData: () => "BLOCKED_HOST_PASTE" },
    });
    fireEvent.keyUp(imeInput, { code: "MetaLeft", key: "Meta" });
    expect(sock.sent).toEqual([
      { action: "input", kind: "key_down", code: "MetaLeft", key: "Meta" },
      { action: "input", kind: "key_up", code: "MetaLeft" },
      { action: "input", kind: "key_down", code: "ControlLeft", key: "Control" },
      { action: "input", kind: "key_down", code: "KeyV", key: "v" },
      { action: "input", kind: "key_up", code: "KeyV", key: "v" },
      { action: "input", kind: "key_up", code: "ControlLeft", key: "Control" },
    ]);
    act(() => {
      sock.onmessage?.({
        data: JSON.stringify({ type: "clipboard_update", text: "BLOCKED_REMOTE_COPY" }),
      });
    });
    expect(writeText).not.toHaveBeenCalled();
  });

  it("t0418: reports host clipboard write failures only for focused seamless panes", async () => {
    const failureSpy = vi.fn();
    const origSecure = Object.getOwnPropertyDescriptor(window, "isSecureContext");
    const origClipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
    const origExecCommand = document.execCommand;
    const props = {
      profileId: "prf_fail",
      remoteWidth: 1280,
      remoteHeight: 720,
      wsUrl: "ws://192.168.31.76:56661/stream/prf_fail/surface",
      onFocusRequest: () => undefined,
      onHostClipboardWriteFailure: failureSpy,
    };
    try {
      Object.defineProperty(window, "isSecureContext", {
        value: false,
        configurable: true,
      });
      Object.defineProperty(navigator, "clipboard", {
        value: undefined,
        configurable: true,
      });
      const { rerender } = render(
        <NativeSurfaceCanvas {...props} focused={true} clipboardMode="seamless" />,
      );
      const sock = FakeSurfaceSocket.instances.at(-1)!;
      const surfaceRoot = screen.getByTestId("sess-surface-prf_fail");
      const imeInput = surfaceRoot.querySelector("textarea")!;
      imeInput.focus();

      act(() => {
        sock.onmessage?.({
          data: JSON.stringify({ type: "clipboard_update", text: "https://example.com/a" }),
        });
      });
      expect(failureSpy).toHaveBeenCalledWith("insecure_context");

      failureSpy.mockClear();
      rerender(<NativeSurfaceCanvas {...props} focused={false} clipboardMode="seamless" />);
      act(() => {
        sock.onmessage?.({
          data: JSON.stringify({ type: "clipboard_update", text: "UNFOCUSED" }),
        });
      });
      expect(failureSpy).not.toHaveBeenCalled();

      rerender(<NativeSurfaceCanvas {...props} focused={true} clipboardMode="isolated" />);
      act(() => {
        sock.onmessage?.({
          data: JSON.stringify({ type: "clipboard_update", text: "ISOLATED" }),
        });
      });
      expect(failureSpy).not.toHaveBeenCalled();

      Object.defineProperty(window, "isSecureContext", {
        value: true,
        configurable: true,
      });
      rerender(<NativeSurfaceCanvas {...props} focused={true} clipboardMode="seamless" />);
      imeInput.focus();
      const rejectWrite = vi.fn(async () => {
        throw new DOMException("NotAllowedError");
      });
      Object.defineProperty(navigator, "clipboard", {
        value: { writeText: rejectWrite, readText: vi.fn(async () => "") },
        configurable: true,
      });
      document.execCommand = vi.fn(() => false);
      await act(async () => {
        sock.onmessage?.({
          data: JSON.stringify({ type: "clipboard_update", text: "DENIED" }),
        });
        await Promise.resolve();
        await Promise.resolve();
      });
      expect(failureSpy).toHaveBeenCalledWith("write_failed");

      failureSpy.mockClear();
      document.execCommand = vi.fn(() => true);
      await act(async () => {
        sock.onmessage?.({
          data: JSON.stringify({ type: "clipboard_update", text: "FALLBACK_OK" }),
        });
        await Promise.resolve();
        await Promise.resolve();
      });
      expect(failureSpy).not.toHaveBeenCalled();

      Object.defineProperty(navigator, "clipboard", {
        value: undefined,
        configurable: true,
      });
      act(() => {
        sock.onmessage?.({
          data: JSON.stringify({ type: "clipboard_update", text: "NO_API" }),
        });
      });
      expect(failureSpy).toHaveBeenCalledWith("write_failed");
    } finally {
      document.execCommand = origExecCommand;
      if (origSecure) Object.defineProperty(window, "isSecureContext", origSecure);
      if (origClipboard) Object.defineProperty(navigator, "clipboard", origClipboard);
    }
  });
});
