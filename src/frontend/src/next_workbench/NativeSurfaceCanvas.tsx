/**
 * Native zero-iframe HTML5 Canvas viewport for CBSF dirty-rect surface streams.
 *
 * - Renders pixel-sharp static text with 0 idle frame traffic
 * - Applies scroll blits + zlib-inflated RGBA dirty patches
 * - Injects structured CJK/Emoji composition & text_commit directly
 * - Auto-releases all held modifier keys on blur / visibility hidden (#11)
 * - Enforces 3-tier clipboard privacy gate (#04)
 */

import { useEffect, useRef, type ClipboardEvent, type CompositionEvent, type KeyboardEvent } from "react";
import { decodeSurfacePacketBinary } from "./surface_canvas_decoder";

export type ClipboardTier = "isolated" | "paste_only" | "seamless";

export interface NativeSurfaceCanvasProps {
  readonly profileId: string;
  readonly remoteWidth: number;
  readonly remoteHeight: number;
  readonly focused: boolean;
  readonly clipboardMode: ClipboardTier;
  readonly onFocusRequest: (profileId: string) => void;
  readonly sendWireMessage?: (profileId: string, payload: Record<string, unknown>) => void;
}

async function inflateZlibBytes(compressed: Uint8Array): Promise<Uint8Array> {
  if (typeof DecompressionStream === "undefined") {
    return compressed;
  }
  const stream = new DecompressionStream("deflate");
  const writer = stream.writable.getWriter();
  const copy = new Uint8Array(compressed.byteLength);
  copy.set(compressed);
  await writer.write(copy);
  await writer.close();
  const buf = await new Response(stream.readable).arrayBuffer();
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

export function NativeSurfaceCanvas({
  profileId,
  remoteWidth,
  remoteHeight,
  focused,
  clipboardMode,
  onFocusRequest,
  sendWireMessage,
}: NativeSurfaceCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const heldKeysRef = useRef<Set<string>>(new Set());

  const releaseHeldKeys = (): void => {
    if (heldKeysRef.current.size === 0) {
      return;
    }
    for (const code of Array.from(heldKeysRef.current).sort()) {
      sendWireMessage?.(profileId, { action: "input", kind: "key_up", code });
    }
    heldKeysRef.current.clear();
    sendWireMessage?.(profileId, { action: "blur" });
  };

  useEffect(() => {
    if (!focused) {
      releaseHeldKeys();
    }
  });

  useEffect(() => {
    const onVisibility = (): void => {
      if (document.visibilityState === "hidden") {
        releaseHeldKeys();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
    };
  });

  const handleKeyDown = (ev: KeyboardEvent<HTMLDivElement>): void => {
    if (!focused) {
      return;
    }
    heldKeysRef.current.add(ev.code);
    sendWireMessage?.(profileId, { action: "input", kind: "key_down", code: ev.code });
  };

  const handleKeyUp = (ev: KeyboardEvent<HTMLDivElement>): void => {
    if (!focused) {
      return;
    }
    heldKeysRef.current.delete(ev.code);
    sendWireMessage?.(profileId, { action: "input", kind: "key_up", code: ev.code });
  };

  const handleCompositionUpdate = (ev: CompositionEvent<HTMLDivElement>): void => {
    if (!focused || !ev.data) {
      return;
    }
    sendWireMessage?.(profileId, { action: "input", kind: "ime_preedit", text: ev.data });
  };

  const handleCompositionEnd = (ev: CompositionEvent<HTMLDivElement>): void => {
    if (!focused || !ev.data) {
      return;
    }
    sendWireMessage?.(profileId, { action: "input", kind: "text_commit", text: ev.data });
  };

  const handlePaste = (ev: ClipboardEvent<HTMLDivElement>): void => {
    if (!focused || clipboardMode === "isolated") {
      ev.preventDefault();
      return;
    }
    const text = ev.clipboardData.getData("text/plain");
    if (text) {
      ev.preventDefault();
      sendWireMessage?.(profileId, { action: "paste", text });
    }
  };

  return (
    <div
      data-testid={`sess-surface-${profileId}`}
      tabIndex={0}
      role="application"
      aria-label={`Privacy Browser Surface ${profileId}`}
      onMouseDown={() => onFocusRequest(profileId)}
      onBlur={releaseHeldKeys}
      onKeyDown={handleKeyDown}
      onKeyUp={handleKeyUp}
      onCompositionUpdate={handleCompositionUpdate}
      onCompositionEnd={handleCompositionEnd}
      onPaste={handlePaste}
      className="flex h-full w-full items-center justify-center overflow-hidden bg-surface outline-none"
    >
      <canvas
        ref={canvasRef}
        width={remoteWidth}
        height={remoteHeight}
        className="max-h-full max-w-full object-contain"
      />
    </div>
  );
}
