/**
 * Native zero-iframe HTML5 Canvas viewport for CBSF dirty-rect surface streams.
 *
 * - Connects directly to same-origin binary CBSF WebSocket when `wsUrl` is given
 * - Syncs authoritative remote resolution from `surface_info` handshake & props (p195)
 * - Scales full-stage (`h-full w-full object-contain`) and maps local pointer & wheel
 *   coordinates across exact letterboxed image bounds (#05, p195)
 * - Dispatches single desktop-level X11 key events without duplicate ASCII `text_commit`
 *   while preserving structured CJK/IME composition & explicit paste (#12, p195)
 * - Auto-releases all held modifier keys & pointer buttons on blur / visibility hidden (#11)
 * - Enforces 3-tier clipboard privacy gate (#04)
 */

import {
  useEffect,
  useRef,
  useState,
  type ClipboardEvent,
  type CompositionEvent,
  type KeyboardEvent,
  type MouseEvent,
  type WheelEvent,
} from "react";
import { decodeSurfacePacketBinary } from "./surface_canvas_decoder";

export type ClipboardTier = "isolated" | "paste_only" | "seamless";

export interface SurfaceConnectionStatus {
  readonly connected: boolean;
  readonly hasFrames: boolean;
  readonly framesDecoded: number;
  readonly errorMessage?: string | null;
}

export interface NativeSurfaceCanvasProps {
  readonly profileId: string;
  readonly remoteWidth: number;
  readonly remoteHeight: number;
  readonly focused: boolean;
  readonly clipboardMode: ClipboardTier;
  readonly wsUrl?: string;
  readonly testId?: string;
  readonly dataStage?: string;
  readonly workbenchPane?: boolean;
  readonly onFocusRequest: (profileId: string) => void;
  readonly onConnectionStateChange?: (status: SurfaceConnectionStatus) => void;
  readonly sendWireMessage?: (profileId: string, payload: Record<string, unknown>) => void;
}

async function inflateZlibBytes(compressed: Uint8Array): Promise<Uint8Array> {
  if (typeof DecompressionStream === "undefined") {
    return compressed;
  }
  const copy = new Uint8Array(compressed.byteLength);
  copy.set(compressed);
  const decompressed = new Blob([copy]).stream().pipeThrough(new DecompressionStream("deflate"));
  const buf = await new Response(decompressed).arrayBuffer();
  return new Uint8Array(buf);
}

export async function paintSurfaceFrameToCanvas(
  canvas: HTMLCanvasElement,
  packetBuffer: ArrayBuffer | Uint8Array,
): Promise<void> {
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    return;
  }
  const pkt = decodeSurfacePacketBinary(packetBuffer);
  if (pkt.scrollDx !== 0 || pkt.scrollDy !== 0) {
    ctx.drawImage(canvas, pkt.scrollDx, pkt.scrollDy);
  }
  for (const tile of pkt.tiles) {
    const rgba = await inflateZlibBytes(tile.compressedPayload);
    if (rgba.byteLength === tile.width * tile.height * 4) {
      const clamped = new Uint8ClampedArray(rgba.byteLength);
      clamped.set(rgba);
      const imgData = new ImageData(clamped, tile.width, tile.height);
      ctx.putImageData(imgData, tile.x, tile.y);
    }
  }
}

export function mapClientPointToRemote(
  clientX: number,
  clientY: number,
  rect: Pick<DOMRect, "left" | "top" | "width" | "height">,
  remoteWidth: number,
  remoteHeight: number,
): { x: number; y: number } {
  if (rect.width <= 0 || rect.height <= 0 || remoteWidth <= 0 || remoteHeight <= 0) {
    return { x: 0, y: 0 };
  }
  const scale = Math.min(rect.width / remoteWidth, rect.height / remoteHeight);
  const drawnWidth = remoteWidth * scale;
  const drawnHeight = remoteHeight * scale;
  const offsetX = rect.left + (rect.width - drawnWidth) / 2;
  const offsetY = rect.top + (rect.height - drawnHeight) / 2;
  const relX = Math.max(0, Math.min(1, (clientX - offsetX) / drawnWidth));
  const relY = Math.max(0, Math.min(1, (clientY - offsetY) / drawnHeight));
  return {
    x: Math.round(relX * remoteWidth),
    y: Math.round(relY * remoteHeight),
  };
}

const PREVENT_HOST_DEFAULT_CODES = new Set([
  "Tab",
  "Backspace",
  "Space",
  "ArrowUp",
  "ArrowDown",
  "ArrowLeft",
  "ArrowRight",
  "PageUp",
  "PageDown",
  "Home",
  "End",
]);

export function NativeSurfaceCanvas({
  profileId,
  remoteWidth,
  remoteHeight,
  focused,
  clipboardMode,
  wsUrl,
  testId,
  dataStage,
  workbenchPane,
  onFocusRequest,
  onConnectionStateChange,
  sendWireMessage,
}: NativeSurfaceCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const framesRef = useRef<number>(0);
  const paintChainRef = useRef<Promise<void>>(Promise.resolve());
  const statusCbRef = useRef(onConnectionStateChange);
  statusCbRef.current = onConnectionStateChange;
  const heldKeysRef = useRef<Set<string>>(new Set());
  const heldButtonsRef = useRef<Set<string>>(new Set());
  const [liveDims, setLiveDims] = useState<{ width: number; height: number } | null>(null);

  useEffect(() => {
    setLiveDims(null);
  }, [profileId, remoteWidth, remoteHeight]);

  const effectiveWidth = liveDims?.width ?? remoteWidth;
  const effectiveHeight = liveDims?.height ?? remoteHeight;

  const emitWire = (payload: Record<string, unknown>): void => {
    sendWireMessage?.(profileId, payload);
    const sock = wsRef.current;
    if (sock && sock.readyState === WebSocket.OPEN) {
      sock.send(JSON.stringify(payload));
    }
  };

  useEffect(() => {
    framesRef.current = 0;
    if (!wsUrl || typeof WebSocket === "undefined") {
      statusCbRef.current?.({ connected: false, hasFrames: false, framesDecoded: 0, errorMessage: null });
      return;
    }
    const sock = new WebSocket(wsUrl);
    sock.binaryType = "arraybuffer";
    wsRef.current = sock;
    sock.onopen = () => {
      statusCbRef.current?.({ connected: true, hasFrames: framesRef.current > 0, framesDecoded: framesRef.current, errorMessage: null });
      if (focused) {
        sock.send(JSON.stringify({ action: "focus" }));
      }
      sock.send(JSON.stringify({ action: "clipboard_mode", mode: clipboardMode }));
    };
    sock.onmessage = (event) => {
      if (typeof event.data === "string") {
        try {
          const msg = JSON.parse(event.data) as Record<string, unknown>;
          if (
            msg.type === "surface_info" &&
            typeof msg.width === "number" &&
            typeof msg.height === "number" &&
            msg.width > 0 &&
            msg.height > 0
          ) {
            setLiveDims({ width: msg.width, height: msg.height });
          }
        } catch {
          // Ignore malformed text frame
        }
        return;
      }
      if (event.data instanceof ArrayBuffer && canvasRef.current) {
        const buf = event.data;
        const canvas = canvasRef.current;
        paintChainRef.current = paintChainRef.current
          .then(async () => {
            await paintSurfaceFrameToCanvas(canvas, buf);
            framesRef.current += 1;
            statusCbRef.current?.({
              connected: true,
              hasFrames: true,
              framesDecoded: framesRef.current,
              errorMessage: null,
            });
          })
          .catch(() => {});
      }
    };
    sock.onerror = () => {
      statusCbRef.current?.({
        connected: false,
        hasFrames: framesRef.current > 0,
        framesDecoded: framesRef.current,
        errorMessage: "Surface WebSocket error",
      });
    };
    sock.onclose = () => {
      statusCbRef.current?.({
        connected: false,
        hasFrames: framesRef.current > 0,
        framesDecoded: framesRef.current,
        errorMessage: null,
      });
    };
    return () => {
      wsRef.current = null;
      sock.close();
    };
  }, [wsUrl]);

  useEffect(() => {
    emitWire({ action: "clipboard_mode", mode: clipboardMode });
  }, [clipboardMode]);

  const releaseHeldInputs = (): void => {
    const hadHeld = heldKeysRef.current.size > 0 || heldButtonsRef.current.size > 0;
    for (const code of Array.from(heldKeysRef.current).sort()) {
      emitWire({ action: "input", kind: "key_up", code });
    }
    heldKeysRef.current.clear();
    for (const btn of Array.from(heldButtonsRef.current).sort()) {
      emitWire({ action: "input", kind: "pointer_up", code: btn });
    }
    heldButtonsRef.current.clear();
    if (hadHeld) {
      emitWire({ action: "blur" });
    }
  };

  useEffect(() => {
    if (focused) {
      emitWire({ action: "focus" });
    } else {
      releaseHeldInputs();
    }
  }, [focused]);

  useEffect(() => {
    const onVisibility = (): void => {
      if (document.visibilityState === "hidden") {
        releaseHeldInputs();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  const toRemoteCoords = (ev: MouseEvent<HTMLCanvasElement> | WheelEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) {
      return { x: 0, y: 0 };
    }
    return mapClientPointToRemote(
      ev.clientX,
      ev.clientY,
      canvas.getBoundingClientRect(),
      effectiveWidth,
      effectiveHeight,
    );
  };

  const handleKeyDown = (ev: KeyboardEvent<HTMLDivElement>): void => {
    if (!focused || ev.nativeEvent.isComposing) {
      return;
    }
    const isClipboardCombo = (ev.metaKey || ev.ctrlKey) && (ev.code === "KeyV" || ev.code === "KeyC");
    if (!isClipboardCombo && PREVENT_HOST_DEFAULT_CODES.has(ev.code)) {
      ev.preventDefault();
    }
    heldKeysRef.current.add(ev.code);
    emitWire({ action: "input", kind: "key_down", code: ev.code, key: ev.key });
  };

  const handleKeyUp = (ev: KeyboardEvent<HTMLDivElement>): void => {
    if (!focused || ev.nativeEvent.isComposing) {
      return;
    }
    heldKeysRef.current.delete(ev.code);
    emitWire({ action: "input", kind: "key_up", code: ev.code, key: ev.key });
  };

  const handleCompositionUpdate = (ev: CompositionEvent<HTMLDivElement>): void => {
    if (!focused || !ev.data) {
      return;
    }
    emitWire({ action: "input", kind: "ime_preedit", text: ev.data });
  };

  const handleCompositionEnd = (ev: CompositionEvent<HTMLDivElement>): void => {
    if (!focused || !ev.data) {
      return;
    }
    emitWire({ action: "input", kind: "text_commit", text: ev.data });
  };

  const handlePaste = (ev: ClipboardEvent<HTMLDivElement>): void => {
    if (!focused || clipboardMode === "isolated") {
      ev.preventDefault();
      return;
    }
    const text = ev.clipboardData.getData("text/plain");
    if (text) {
      ev.preventDefault();
      emitWire({ action: "paste", text });
    }
  };

  const handlePointerDown = (ev: MouseEvent<HTMLCanvasElement>): void => {
    ev.currentTarget.parentElement?.focus({ preventScroll: true });
    onFocusRequest(profileId);
    const pt = toRemoteCoords(ev);
    const btn = String(ev.button);
    heldButtonsRef.current.add(btn);
    emitWire({ action: "input", kind: "pointer_down", code: btn, x: pt.x, y: pt.y });
  };

  const handlePointerUp = (ev: MouseEvent<HTMLCanvasElement>): void => {
    const pt = toRemoteCoords(ev);
    const btn = String(ev.button);
    if (!focused && !heldButtonsRef.current.has(btn)) {
      return;
    }
    heldButtonsRef.current.delete(btn);
    emitWire({ action: "input", kind: "pointer_up", code: btn, x: pt.x, y: pt.y });
  };

  const handlePointerMove = (ev: MouseEvent<HTMLCanvasElement>): void => {
    if (!focused) {
      return;
    }
    const pt = toRemoteCoords(ev);
    emitWire({ action: "input", kind: "pointer_move", x: pt.x, y: pt.y });
  };

  const handleWheel = (ev: WheelEvent<HTMLCanvasElement>): void => {
    if (!focused) {
      return;
    }
    const pt = toRemoteCoords(ev);
    emitWire({
      action: "input",
      kind: "wheel",
      x: pt.x,
      y: pt.y,
      delta_x: ev.deltaX,
      delta_y: ev.deltaY,
    });
  };

  return (
    <div
      data-testid={testId ?? `sess-surface-${profileId}`}
      data-stage={dataStage}
      data-workbench-pane={workbenchPane ? "" : undefined}
      tabIndex={0}
      role="application"
      aria-label={`Privacy Browser Surface ${profileId}`}
      onMouseDown={() => onFocusRequest(profileId)}
      onBlur={releaseHeldInputs}
      onKeyDown={handleKeyDown}
      onKeyUp={handleKeyUp}
      onCompositionUpdate={handleCompositionUpdate}
      onCompositionEnd={handleCompositionEnd}
      onPaste={handlePaste}
      className="flex h-full w-full items-center justify-center overflow-hidden bg-stage outline-none"
    >
      <canvas
        ref={canvasRef}
        width={effectiveWidth}
        height={effectiveHeight}
        onContextMenu={(ev) => ev.preventDefault()}
        onMouseDown={handlePointerDown}
        onMouseUp={handlePointerUp}
        onMouseMove={handlePointerMove}
        onWheel={handleWheel}
        className="h-full w-full max-h-full max-w-full object-contain"
      />
    </div>
  );
}
