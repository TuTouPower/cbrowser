import { deflateSync } from "node:zlib";
import { act, fireEvent, render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NativeSurfaceCanvas, type SurfaceConnectionStatus } from "./NativeSurfaceCanvas";
import { decodeAudioPacketBinary, isAudioPacketBinary, pcmS16leToFloat32 } from "./surface_canvas_decoder";

function buildCbauFrame(seq: number, samples: readonly number[], isAudible: boolean): ArrayBuffer {
  const pcmBuf = new ArrayBuffer(samples.length * 2);
  const pcmView = new DataView(pcmBuf);
  samples.forEach((val, idx) => pcmView.setInt16(idx * 2, val, true));
  const compressed = deflateSync(Buffer.from(pcmBuf));

  const out = new Uint8Array(16 + compressed.byteLength);
  out[0] = 0x43; // C
  out[1] = 0x42; // B
  out[2] = 0x41; // A
  out[3] = 0x55; // U
  const view = new DataView(out.buffer);
  view.setUint32(4, seq, false);
  view.setUint16(8, 24000, false);
  view.setUint8(10, 1);
  view.setUint8(11, isAudible ? 1 : 0);
  view.setUint32(12, compressed.byteLength, false);
  out.set(compressed, 16);
  return out.buffer;
}

describe("p193 remote CBAU audio decoder & NativeSurfaceCanvas WebAudio playback", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("decodes CBAU binary header and converts s16le PCM to normalized Float32Array", () => {
    const wire = buildCbauFrame(7, [-32768, 0, 16384, 32767], true);
    expect(isAudioPacketBinary(wire)).toBe(true);
    const pkt = decodeAudioPacketBinary(wire);
    expect(pkt.seq).toBe(7);
    expect(pkt.sampleRate).toBe(24000);
    expect(pkt.channels).toBe(1);
    expect(pkt.isAudible).toBe(true);

    const raw = new Uint8Array(8);
    const dv = new DataView(raw.buffer);
    dv.setInt16(0, -32768, true);
    dv.setInt16(2, 0, true);
    dv.setInt16(4, 32767, true);
    const floats = pcmS16leToFloat32(raw);
    expect(floats[0]).toBeCloseTo(-1.0, 4);
    expect(floats[1]).toBeCloseTo(0.0, 4);
    expect(floats[2]).toBeCloseTo(1.0, 4);
  });

  it("sends per-viewer audio_control wire messages, plays audible CBAU chunks via WebAudio, and silences immediately on mute", async () => {
    const sentMessages: Array<Record<string, unknown>> = [];
    let activeSocket: {
      onopen?: () => void;
      onmessage?: (ev: { data: unknown }) => void;
      onclose?: () => void;
    } | null = null;

    class MockWebSocket {
      static readonly OPEN = 1;
      readyState = MockWebSocket.OPEN;
      binaryType = "arraybuffer";
      onopen?: () => void;
      onmessage?: (ev: { data: unknown }) => void;
      onerror?: () => void;
      onclose?: () => void;

      constructor(_url: string) {
        activeSocket = this;
      }

      send(raw: string): void {
        sentMessages.push(JSON.parse(raw) as Record<string, unknown>);
      }

      close(): void {}
    }

    const startedBuffers: Float32Array[] = [];
    const gainValues: number[] = [];
    let resumeCount = 0;

    class MockAudioContext {
      state: AudioContextState = "suspended";
      currentTime = 1.0;
      destination = {} as AudioDestinationNode;

      createGain(): GainNode {
        let val = 1;
        const gainParam = {
          get value() {
            return val;
          },
          set value(next: number) {
            val = next;
            gainValues.push(next);
          },
        };
        return {
          gain: gainParam,
          connect: () => {},
        } as unknown as GainNode;
      }

      createBuffer(_channels: number, length: number, _sampleRate: number): AudioBuffer {
        const ch0 = new Float32Array(length);
        return {
          duration: length / 24000,
          getChannelData: () => ch0,
        } as unknown as AudioBuffer;
      }

      createBufferSource(): AudioBufferSourceNode {
        const node = {
          buffer: null as AudioBuffer | null,
          connect: () => {},
          start: () => {
            if (node.buffer) {
              startedBuffers.push(node.buffer.getChannelData(0));
            }
          },
        };
        return node as unknown as AudioBufferSourceNode;
      }

      async resume(): Promise<void> {
        resumeCount += 1;
        this.state = "running";
      }

      async close(): Promise<void> {}
    }

    vi.stubGlobal("WebSocket", MockWebSocket);
    vi.stubGlobal("AudioContext", MockAudioContext);

    const statuses: SurfaceConnectionStatus[] = [];
    const { getByTestId, rerender, unmount } = render(
      <NativeSurfaceCanvas
        profileId="prof_aud"
        remoteWidth={1280}
        remoteHeight={720}
        focused={true}
        clipboardMode="paste_only"
        audioMuted={false}
        wsUrl="wss://127.0.0.1:18443/stream/prof_aud/surface"
        onFocusRequest={() => {}}
        onConnectionStateChange={(st) => statuses.push(st)}
      />,
    );

    act(() => {
      activeSocket?.onopen?.();
    });
    expect(sentMessages).toContainEqual({ action: "audio_control", enabled: true });

    // User click unlocks suspended AudioContext
    const canvas = getByTestId("sess-surface-prof_aud").querySelector("canvas")!;
    fireEvent.mouseDown(canvas, { clientX: 10, clientY: 10, button: 0 });
    expect(resumeCount).toBeGreaterThanOrEqual(1);

    // Receive audible CBAU frame -> inflated & scheduled into WebAudio
    const toneFrame = buildCbauFrame(1, [8192, -8192, 16384, -16384], true);
    act(() => {
      activeSocket?.onmessage?.({ data: toneFrame });
    });

    await waitFor(() => {
      expect(startedBuffers.length).toBe(1);
    });
    expect(startedBuffers[0]?.[0]).toBeCloseTo(8192 / 32767, 2);
    expect(statuses.at(-1)?.audioPacketsReceived).toBe(1);

    // Mute tab -> sends audio_control(enabled=false) and sets GainNode to 0
    rerender(
      <NativeSurfaceCanvas
        profileId="prof_aud"
        remoteWidth={1280}
        remoteHeight={720}
        focused={true}
        clipboardMode="paste_only"
        audioMuted={true}
        wsUrl="wss://127.0.0.1:18443/stream/prof_aud/surface"
        onFocusRequest={() => {}}
        onConnectionStateChange={(st) => statuses.push(st)}
      />,
    );
    expect(sentMessages).toContainEqual({ action: "audio_control", enabled: false });
    expect(gainValues.at(-1)).toBe(0);

    // Late in-flight packet arriving after mute is NOT scheduled to WebAudio
    act(() => {
      activeSocket?.onmessage?.({ data: buildCbauFrame(2, [12000, -12000], true) });
    });
    await waitFor(() => {
      expect(statuses.at(-1)?.audioPacketsReceived).toBe(2);
    });
    expect(startedBuffers.length).toBe(1);

    unmount();
  });
});
