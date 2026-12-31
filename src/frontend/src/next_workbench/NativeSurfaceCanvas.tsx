/**
 * Native zero-iframe HTML5 Canvas viewport for CBSF dirty-rect surface streams
 * and low-latency Web Audio playback for `CBAU` remote browser audio frames.
 *
 * - Connects directly to same-origin binary CBSF/CBAU WebSocket when `wsUrl` is given
 * - Syncs authoritative remote resolution from `surface_info` handshake & props (p195)
 * - Scales full-stage (`h-full w-full object-contain`) and maps local pointer & wheel
 *   coordinates across exact letterboxed image bounds (#05, p195)
 * - Dispatches single desktop-level X11 key events without duplicate ASCII `text_commit`
 *   while preserving structured CJK/IME composition & explicit paste (#12, p195)
 * - Streams per-tab `audio_control` gating & plays `CBAU` PCM chunks via Web Audio (p193)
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
import { canWriteClipboard, isBrowserSecureContext } from "../shared/clipboard";
import {
  decodeAudioPacketBinary,
  decodeSurfacePacketBinary,
  isAudioPacketBinary,
  pcmS16leToFloat32,
} from "./surface_canvas_decoder";

export type ClipboardTier = "isolated" | "paste_only" | "seamless";
export type HostClipboardWriteFailureReason = "insecure_context" | "write_failed";

export interface SurfaceConnectionStatus {
  readonly connected: boolean;
  readonly hasFrames: boolean;
  readonly framesDecoded: number;
  readonly audioPacketsReceived?: number;
  readonly audioBytesReceived?: number;
  readonly totalAudioEnergy?: number;
  readonly errorMessage?: string | null;
}

export interface NativeSurfaceCanvasProps {
  readonly profileId: string;
  readonly remoteWidth: number;
  readonly remoteHeight: number;
  readonly focused: boolean;
  readonly clipboardMode: ClipboardTier;
  readonly audioMuted?: boolean;
  readonly wsUrl?: string;
  readonly testId?: string;
  readonly dataStage?: string;
  readonly workbenchPane?: boolean;
  readonly onFocusRequest: (profileId: string) => void;
  readonly onConnectionStateChange?: (status: SurfaceConnectionStatus) => void;
  readonly sendWireMessage?: (profileId: string, payload: Record<string, unknown>) => void;
  readonly onHostClipboardWriteFailure?: (reason: HostClipboardWriteFailureReason) => void;
}

class SurfaceWebAudioPlayer {
  private ctx: AudioContext | null = null;
  private gainNode: GainNode | null = null;
  private muted: boolean;
  private nextStartTime = 0;

  constructor(initialMuted: boolean) {
    this.muted = initialMuted;
  }

  private ensureContext(): AudioContext | null {
    if (this.ctx) {
      return this.ctx;
    }
    const Ctor =
      (globalThis as unknown as { AudioContext?: typeof AudioContext }).AudioContext ??
      (globalThis as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctor) {
      return null;
    }
    try {
      const ctx = new Ctor();
      const gain = ctx.createGain();
      gain.gain.value = this.muted ? 0 : 1;
      gain.connect(ctx.destination);
      this.ctx = ctx;
      this.gainNode = gain;
      return ctx;
    } catch {
      return null;
    }
  }

  setMuted(muted: boolean): void {
    this.muted = muted;
    if (this.gainNode) {
      this.gainNode.gain.value = muted ? 0 : 1;
    }
    if (muted) {
      this.nextStartTime = 0;
    }
  }

  resumeOnGesture(): void {
    if (this.muted) {
      return;
    }
    const ctx = this.ensureContext();
    if (ctx && ctx.state === "suspended" && typeof ctx.resume === "function") {
      void ctx.resume().catch(() => {});
    }
  }

  playPcmChunk(samples: Float32Array, sampleRate: number, channels: number): void {
    if (this.muted || samples.length === 0) {
      return;
    }
    const ctx = this.ensureContext();
    if (!ctx || !this.gainNode) {
      return;
    }
    const chCount = Math.max(1, channels);
    const frameCount = Math.floor(samples.length / chCount);
    if (frameCount <= 0) {
      return;
    }
    const audioBuf = ctx.createBuffer(chCount, frameCount, sampleRate);
    if (chCount === 1) {
      audioBuf.getChannelData(0).set(samples.subarray(0, frameCount));
    } else {
      for (let ch = 0; ch < chCount; ch += 1) {
        const dst = audioBuf.getChannelData(ch);
        for (let i = 0; i < frameCount; i += 1) {
          dst[i] = samples[i * chCount + ch] ?? 0;
        }
      }
    }
    const src = ctx.createBufferSource();
    src.buffer = audioBuf;
    src.connect(this.gainNode);
    const now = ctx.currentTime;
    if (this.nextStartTime < now || this.nextStartTime > now + 0.25) {
      this.nextStartTime = now + 0.03;
    }
    src.start(this.nextStartTime);
    this.nextStartTime += audioBuf.duration;
  }

  close(): void {
    this.nextStartTime = 0;
    const ctx = this.ctx;
    this.ctx = null;
    this.gainNode = null;
    if (ctx && typeof ctx.close === "function") {
      void ctx.close().catch(() => {});
    }
  }
}

async function inflateZlibBytes(compressed: Uint8Array): Promise<Uint8Array> {
  if (typeof DecompressionStream === "undefined") {
    return compressed;
  }
  const ds = new DecompressionStream("deflate");
  const writer = ds.writable.getWriter();
  const copy = new Uint8Array(compressed.byteLength);
  copy.set(compressed);
  void writer
    .write(copy)
    .then(() => writer.close())
    .catch(() => {});
  const reader = ds.readable.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    if (value) {
      const chunk = value instanceof Uint8Array ? value : new Uint8Array(value);
      chunks.push(chunk);
      total += chunk.byteLength;
    }
  }
  const out = new Uint8Array(total);
  let offset = 0;
  for (const c of chunks) {
    out.set(c, offset);
    offset += c.byteLength;
  }
  return out;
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
  audioMuted = false,
  wsUrl,
  testId,
  dataStage,
  workbenchPane,
  onFocusRequest,
  onConnectionStateChange,
  sendWireMessage,
  onHostClipboardWriteFailure,
}: NativeSurfaceCanvasProps) {
  const surfaceRootRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const imeInputRef = useRef<HTMLTextAreaElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const framesRef = useRef<number>(0);
  const audioPacketsRef = useRef<number>(0);
  const audioBytesRef = useRef<number>(0);
  const audioEnergyRef = useRef<number>(0);
  const audioMutedRef = useRef<boolean>(audioMuted);
  audioMutedRef.current = audioMuted;
  const focusedRef = useRef<boolean>(focused);
  focusedRef.current = focused;
  const clipboardModeRef = useRef<ClipboardTier>(clipboardMode);
  clipboardModeRef.current = clipboardMode;
  const internalFocusTransferRef = useRef<boolean>(false);
  const playerRef = useRef<SurfaceWebAudioPlayer | null>(null);
  if (playerRef.current === null) {
    playerRef.current = new SurfaceWebAudioPlayer(audioMuted);
  }
  const paintChainRef = useRef<Promise<void>>(Promise.resolve());
  const audioChainRef = useRef<Promise<void>>(Promise.resolve());
  const statusCbRef = useRef(onConnectionStateChange);
  statusCbRef.current = onConnectionStateChange;
  const clipboardFailureCbRef = useRef(onHostClipboardWriteFailure);
  clipboardFailureCbRef.current = onHostClipboardWriteFailure;
  const heldKeysRef = useRef<Set<string>>(new Set());
  const heldButtonsRef = useRef<Set<string>>(new Set());
  const isComposingRef = useRef<boolean>(false);
  const hadPreeditRef = useRef<boolean>(false);
  const [liveDims, setLiveDims] = useState<{ width: number; height: number } | null>(null);

  useEffect(() => {
    setLiveDims(null);
  }, [profileId, remoteWidth, remoteHeight]);

  useEffect(() => {
    return () => {
      playerRef.current?.close();
    };
  }, []);

  const effectiveWidth = liveDims?.width ?? remoteWidth;
  const effectiveHeight = liveDims?.height ?? remoteHeight;

  const hasSurfaceFocus = (): boolean =>
    focusedRef.current &&
    document.visibilityState === "visible" &&
    document.hasFocus() &&
    !!surfaceRootRef.current?.contains(document.activeElement);

  const emitWire = (payload: Record<string, unknown>): void => {
    sendWireMessage?.(profileId, payload);
    const sock = wsRef.current;
    if (sock && sock.readyState === WebSocket.OPEN) {
      sock.send(JSON.stringify(payload));
    }
  };

  const buildStatus = (connected: boolean, errorMessage: string | null = null): SurfaceConnectionStatus => ({
    connected,
    hasFrames: framesRef.current > 0,
    framesDecoded: framesRef.current,
    audioPacketsReceived: audioPacketsRef.current,
    audioBytesReceived: audioBytesRef.current,
    totalAudioEnergy: audioEnergyRef.current,
    errorMessage,
  });

  useEffect(() => {
    framesRef.current = 0;
    audioPacketsRef.current = 0;
    audioBytesRef.current = 0;
    audioEnergyRef.current = 0;
    if (!wsUrl || typeof WebSocket === "undefined") {
      statusCbRef.current?.(buildStatus(false));
      return;
    }
    const sock = new WebSocket(wsUrl);
    sock.binaryType = "arraybuffer";
    wsRef.current = sock;
    sock.onopen = () => {
      statusCbRef.current?.(buildStatus(true));
      if (wsRef.current !== sock) return;
      if (focusedRef.current) {
        sock.send(JSON.stringify({ action: "focus" }));
      }
      sock.send(JSON.stringify({ action: "clipboard_mode", mode: clipboardModeRef.current }));
      sock.send(JSON.stringify({ action: "audio_control", enabled: !audioMutedRef.current }));
    };
    const fallbackCopyToHostClipboard = (text: string): boolean => {
      if (typeof document === "undefined" || typeof document.execCommand !== "function") {
        return false;
      }
      const container = surfaceRootRef.current ?? document.body;
      if (!container) {
        return false;
      }
      const prevActive = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.dataset.clipboardWriter = "1";
      ta.setAttribute("aria-hidden", "true");
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "0";
      ta.style.left = "0";
      ta.style.width = "1px";
      ta.style.height = "1px";
      ta.style.opacity = "0";
      ta.style.pointerEvents = "none";
      container.appendChild(ta);
      internalFocusTransferRef.current = true;
      let copied = false;
      try {
        ta.focus({ preventScroll: true });
        ta.select();
        copied = document.execCommand("copy");
      } catch {
        copied = false;
      } finally {
        if (focusedRef.current && imeInputRef.current) {
          imeInputRef.current.focus({ preventScroll: true });
        } else if (prevActive && prevActive.isConnected) {
          prevActive.focus({ preventScroll: true });
        }
        ta.remove();
        internalFocusTransferRef.current = false;
      }
      return copied;
    };

    const canSyncToHost = (): boolean =>
      wsRef.current === sock &&
      sock.readyState === WebSocket.OPEN &&
      clipboardModeRef.current === "seamless" &&
      hasSurfaceFocus();

    const reportHostClipboardFailure = (reason: HostClipboardWriteFailureReason): void => {
      if (canSyncToHost()) {
        clipboardFailureCbRef.current?.(reason);
      }
    };

    const writeHostClipboardText = (text: string): void => {
      if (!text || !canSyncToHost()) return;
      if (!canWriteClipboard()) {
        reportHostClipboardFailure(
          isBrowserSecureContext() ? "write_failed" : "insecure_context",
        );
        return;
      }
      const handleRejection = (): void => {
        if (!canSyncToHost()) return;
        if (!fallbackCopyToHostClipboard(text)) {
          reportHostClipboardFailure("write_failed");
        }
      };
      try {
        void navigator.clipboard.writeText(text).catch(handleRejection);
      } catch {
        handleRejection();
      }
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
          } else if (msg.type === "clipboard_update" && typeof msg.text === "string") {
            writeHostClipboardText(msg.text);
          }
        } catch {
          // Ignore malformed text frame
        }
        return;
      }
      if (event.data instanceof ArrayBuffer) {
        const buf = event.data;
        if (isAudioPacketBinary(buf)) {
          audioChainRef.current = audioChainRef.current
            .then(async () => {
              const pkt = decodeAudioPacketBinary(buf);
              audioPacketsRef.current += 1;
              audioBytesRef.current += buf.byteLength;
              if (pkt.isAudible) {
                audioEnergyRef.current += 0.04;
              }
              statusCbRef.current?.(buildStatus(true));
              if (!audioMutedRef.current && pkt.isAudible) {
                const rawPcm = await inflateZlibBytes(pkt.compressedPayload);
                const samples = pcmS16leToFloat32(rawPcm);
                playerRef.current?.playPcmChunk(samples, pkt.sampleRate, pkt.channels);
              }
            })
            .catch(() => {});
          return;
        }
        if (canvasRef.current) {
          const canvas = canvasRef.current;
          paintChainRef.current = paintChainRef.current
            .then(async () => {
              await paintSurfaceFrameToCanvas(canvas, buf);
              framesRef.current += 1;
              statusCbRef.current?.(buildStatus(true));
            })
            .catch(() => {});
        }
      }
    };
    sock.onerror = () => {
      statusCbRef.current?.(buildStatus(false, "Surface WebSocket error"));
    };
    sock.onclose = () => {
      statusCbRef.current?.(buildStatus(false));
    };
    return () => {
      wsRef.current = null;
      sock.close();
    };
  }, [wsUrl]);

  useEffect(() => {
    emitWire({ action: "clipboard_mode", mode: clipboardMode });
  }, [clipboardMode]);

  useEffect(() => {
    playerRef.current?.setMuted(audioMuted);
    emitWire({ action: "audio_control", enabled: !audioMuted });
  }, [audioMuted]);

  const releaseHeldKeysOnly = (): void => {
    for (const code of Array.from(heldKeysRef.current).sort()) {
      emitWire({ action: "input", kind: "key_up", code });
    }
    heldKeysRef.current.clear();
  };

  const releaseHeldInputs = (): void => {
    const hadHeld = heldKeysRef.current.size > 0 || heldButtonsRef.current.size > 0;
    releaseHeldKeysOnly();
    for (const btn of Array.from(heldButtonsRef.current).sort()) {
      emitWire({ action: "input", kind: "pointer_up", code: btn });
    }
    heldButtonsRef.current.clear();
    isComposingRef.current = false;
    hadPreeditRef.current = false;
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

  const isImeKeyEvent = (ev: KeyboardEvent<HTMLDivElement>): boolean =>
    isComposingRef.current ||
    ev.nativeEvent.isComposing ||
    ev.key === "Process" ||
    ev.keyCode === 229 ||
    ev.which === 229;

  const releaseMetaKeysOnly = (): void => {
    for (const metaCode of ["MetaLeft", "MetaRight"] as const) {
      if (heldKeysRef.current.delete(metaCode)) {
        emitWire({ action: "input", kind: "key_up", code: metaCode });
      }
    }
  };

  const synthesizeCtrlCombo = (code: string, key: string): void => {
    const ctrlAlreadyHeld =
      heldKeysRef.current.has("ControlLeft") || heldKeysRef.current.has("ControlRight");
    if (!ctrlAlreadyHeld) {
      emitWire({ action: "input", kind: "key_down", code: "ControlLeft", key: "Control" });
    }
    emitWire({ action: "input", kind: "key_down", code, key });
    emitWire({ action: "input", kind: "key_up", code, key });
    if (!ctrlAlreadyHeld) {
      emitWire({ action: "input", kind: "key_up", code: "ControlLeft", key: "Control" });
    }
  };

  const handleKeyDown = (ev: KeyboardEvent<HTMLDivElement>): void => {
    playerRef.current?.resumeOnGesture();
    if (!focused || isImeKeyEvent(ev)) {
      return;
    }
    const hasCmdOrCtrl = ev.metaKey || ev.ctrlKey;
    if (clipboardMode !== "isolated" && ev.code === "KeyV" && hasCmdOrCtrl && !ev.altKey) {
      releaseMetaKeysOnly();
      // macOS does not dispatch a paste event for Control+V.
      if (ev.ctrlKey && !ev.metaKey && navigator.platform.startsWith("Mac")) {
        ev.preventDefault();
        const socket = wsRef.current;
        if (!ev.repeat && ev.nativeEvent.isTrusted && isBrowserSecureContext() && navigator.clipboard?.readText) {
          void navigator.clipboard.readText().then((text) => {
            if (text && socket === wsRef.current && hasSurfaceFocus() &&
                clipboardModeRef.current !== "isolated") {
              emitWire({ action: "paste", text });
            }
          }).catch(() => {
            // Permission denied. Never substitute stale sandbox contents.
          });
        }
      }
      return;
    }
    const isMappedShortcutCode =
      ev.code === "KeyC" ||
      ev.code === "KeyX" ||
      (clipboardMode === "isolated" && ev.code === "KeyV");
    if (isMappedShortcutCode && ev.metaKey && !ev.ctrlKey && !ev.altKey && !ev.shiftKey) {
      ev.preventDefault();
      if (!ev.repeat) {
        releaseMetaKeysOnly();
        synthesizeCtrlCombo(ev.code, ev.key);
      }
      return;
    }
    const isClipboardCombo =
      hasCmdOrCtrl && (ev.code === "KeyV" || ev.code === "KeyC" || ev.code === "KeyX");
    if (!isClipboardCombo && PREVENT_HOST_DEFAULT_CODES.has(ev.code)) {
      ev.preventDefault();
    }
    if (ev.repeat && heldKeysRef.current.has(ev.code)) {
      return;
    }
    heldKeysRef.current.add(ev.code);
    emitWire({ action: "input", kind: "key_down", code: ev.code, key: ev.key });
  };

  const handleKeyUp = (ev: KeyboardEvent<HTMLDivElement>): void => {
    const wasHeld = heldKeysRef.current.delete(ev.code);
    if (wasHeld) {
      emitWire({ action: "input", kind: "key_up", code: ev.code, key: ev.key });
    }
    // macOS swallows keyup for letter keys pressed with Meta (Cmd); release any remaining held keys.
    if (ev.code === "MetaLeft" || ev.code === "MetaRight") {
      releaseHeldKeysOnly();
    }
  };

  const handleCompositionStart = (): void => {
    isComposingRef.current = true;
    // Immediately release any key held before IME engaged so X11 cannot auto-repeat it.
    releaseHeldKeysOnly();
  };

  const handleCompositionUpdate = (ev: CompositionEvent<HTMLDivElement>): void => {
    isComposingRef.current = true;
    if (!focused || !ev.data) {
      return;
    }
    hadPreeditRef.current = true;
    emitWire({ action: "input", kind: "ime_preedit", text: ev.data });
  };

  const handleCompositionEnd = (ev: CompositionEvent<HTMLDivElement>): void => {
    isComposingRef.current = false;
    if (imeInputRef.current) {
      imeInputRef.current.value = "";
    }
    if (!focused) {
      hadPreeditRef.current = false;
      return;
    }
    if (ev.data) {
      hadPreeditRef.current = false;
      emitWire({ action: "input", kind: "text_commit", text: ev.data });
    } else if (hadPreeditRef.current) {
      hadPreeditRef.current = false;
      emitWire({ action: "input", kind: "ime_preedit", text: "" });
    }
  };

  const handlePaste = (ev: ClipboardEvent<HTMLDivElement>): void => {
    ev.preventDefault();
    if (!focused || clipboardMode === "isolated") {
      return;
    }
    const text = ev.clipboardData.getData("text/plain");
    if (text) {
      emitWire({ action: "paste", text });
    }
  };

  const handleHostCopyOrCut = (ev: ClipboardEvent<HTMLDivElement>): void => {
    const target = ev.target as HTMLElement | null;
    if (target?.dataset?.clipboardWriter === "1") {
      return;
    }
    ev.preventDefault();
  };

  const handlePointerDown = (ev: MouseEvent<HTMLCanvasElement>): void => {
    ev.preventDefault();
    playerRef.current?.resumeOnGesture();
    if (imeInputRef.current) {
      imeInputRef.current.focus({ preventScroll: true });
    } else {
      ev.currentTarget.parentElement?.focus({ preventScroll: true });
    }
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
      ref={surfaceRootRef}
      data-testid={testId ?? `sess-surface-${profileId}`}
      data-stage={dataStage}
      data-workbench-pane={workbenchPane ? "" : undefined}
      tabIndex={0}
      role="application"
      aria-label={`Privacy Browser Surface ${profileId}`}
      onMouseDown={() => onFocusRequest(profileId)}
      onBlur={(ev) => {
        if (
          !internalFocusTransferRef.current &&
          !ev.currentTarget.contains(ev.relatedTarget as Node | null)
        ) {
          releaseHeldInputs();
        }
      }}
      onKeyDown={handleKeyDown}
      onKeyUp={handleKeyUp}
      onCompositionStart={handleCompositionStart}
      onCompositionUpdate={handleCompositionUpdate}
      onCompositionEnd={handleCompositionEnd}
      onPaste={handlePaste}
      onCopy={handleHostCopyOrCut}
      onCut={handleHostCopyOrCut}
      className="relative flex h-full w-full items-center justify-center overflow-hidden bg-stage outline-none"
    >
      <textarea
        ref={imeInputRef}
        tabIndex={-1}
        aria-hidden="true"
        autoComplete="off"
        autoCorrect="off"
        autoCapitalize="off"
        spellCheck={false}
        onInput={(ev) => {
          if (!(ev.nativeEvent as InputEvent).isComposing) {
            ev.currentTarget.value = "";
          }
        }}
        className="sr-only"
      />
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
