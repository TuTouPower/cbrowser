import { describe, expect, it, vi } from "vitest";
import {
  parsePendingDownloadsChangedEvent,
  ProfileEventsClient,
  type PendingDownloadsChangedEvent,
} from "./sse";

describe("pending_downloads_changed SSE parsing", () => {
  it("parses valid frames with optional metadata and rejects malformed frames", () => {
    expect(
      parsePendingDownloadsChangedEvent({
        event: "pending_downloads_changed",
        profile_id: "p1",
        count: 1,
        change: "added",
        download_id: "dl_111111111111",
      }),
    ).toEqual({
      event: "pending_downloads_changed",
      profile_id: "p1",
      count: 1,
      change: "added",
      download_id: "dl_111111111111",
    });
    expect(
      parsePendingDownloadsChangedEvent({
        event: "pending_downloads_changed",
        profile_id: "p1",
      }),
    ).not.toBeNull();
    expect(
      parsePendingDownloadsChangedEvent({
        event: "pending_downloads_changed",
        profile_id: "",
      }),
    ).toBeNull();
    expect(
      parsePendingDownloadsChangedEvent({
        event: "pending_downloads_changed",
        profile_id: "p1",
        count: "two",
      }),
    ).toBeNull();
    expect(
      parsePendingDownloadsChangedEvent({
        event: "artifacts_changed",
        profile_id: "p1",
      }),
    ).toBeNull();
  });

  it("dispatches valid pending_downloads_changed frames and reports malformed frames", async () => {
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            `event: pending_downloads_changed\ndata: ${JSON.stringify({
              event: "pending_downloads_changed",
              profile_id: "p1",
              change: "added",
              count: 1,
            })}\n\n`,
          ),
        );
        controller.enqueue(
          encoder.encode(
            `event: pending_downloads_changed\ndata: ${JSON.stringify({
              event: "pending_downloads_changed",
              profile_id: "",
            })}\n\n`,
          ),
        );
        controller.close();
      },
    });
    const fetchImpl = vi.fn(async () =>
      new Response(stream, {
        status: 200,
        headers: { "content-type": "text/event-stream" },
      }),
    );
    const client = new ProfileEventsClient({
      fetchImpl: fetchImpl as unknown as typeof fetch,
      reconnectIntervalMs: 10_000,
      maxReconnectIntervalMs: 10_000,
    });
    const received: PendingDownloadsChangedEvent[] = [];
    const errors: unknown[] = [];
    const off = client.onPendingDownloadsEvent((event) => received.push(event));
    const offError = client.onError((error) => errors.push(error));
    client.start();
    const deadline = Date.now() + 1000;
    while (
      (received.length < 1 || errors.length < 1) &&
      Date.now() < deadline
    ) {
      await new Promise((resolve) => setTimeout(resolve, 10));
    }
    client.close();
    off();
    offError();
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(received).toEqual([
      {
        event: "pending_downloads_changed",
        profile_id: "p1",
        change: "added",
        count: 1,
      },
    ]);
    expect(errors).toHaveLength(1);
    expect(String(errors[0])).toContain(
      "Malformed pending_downloads_changed event payload",
    );
  });
});
