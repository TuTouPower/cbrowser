/** t0353: import_bindings_changed frames reach their own listener. */

import { describe, it, expect, beforeAll, afterAll, vi } from "vitest";
import http from "node:http";
import type { AddressInfo } from "node:net";
import {
  ProfileEventsClient,
  parseImportBindingsChangedEvent,
  type ImportBindingsChangedEvent,
} from "./sse";

describe("import_bindings_changed parsing", () => {
  it("accepts a well-formed frame", () => {
    expect(
      parseImportBindingsChangedEvent({
        event: "import_bindings_changed",
        profile_id: "p1",
        change_type: "binding_upsert",
      }),
    ).toEqual({
      event: "import_bindings_changed",
      profile_id: "p1",
      change_type: "binding_upsert",
    });
  });

  it("rejects frames without a profile id", () => {
    expect(
      parseImportBindingsChangedEvent({
        event: "import_bindings_changed",
        profile_id: "",
      }),
    ).toBeNull();
    expect(
      parseImportBindingsChangedEvent({
        event: "import_bindings_changed",
      }),
    ).toBeNull();
  });
});

describe("ProfileEventsClient import binding events", () => {
  let server: http.Server;
  let serverUrl: string;
  let currentRes: http.ServerResponse | null = null;

  beforeAll(async () => {
    server = http.createServer((_req, res) => {
      currentRes = res;
      res.writeHead(200, {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        Connection: "keep-alive",
      });
      res.write(
        `event: import_bindings_changed\ndata: ${JSON.stringify({
          event: "import_bindings_changed",
          profile_id: "p1",
          change_type: "binding_delete",
        })}\n\n`,
      );
      res.write(
        `data: ${JSON.stringify({
          profile_id: "p1",
          display_number: 1,
          desired_state: "stopped",
          observed_state: "stopped",
          failure_count: 0,
          restart_blocked: false,
          updated_at: "2026-01-01T00:00:00Z",
        })}\n\n`,
      );
    });

    await new Promise<void>((resolve) => {
      server.listen(0, "127.0.0.1", () => resolve());
    });

    const addr = server.address() as AddressInfo;
    serverUrl = `http://127.0.0.1:${addr.port}/api/v1/events`;
    const realFetch = globalThis.fetch;
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), serverUrl);
      return realFetch(
        `http://127.0.0.1:${addr.port}${url.pathname}${url.search}`,
        init,
      );
    });
  });

  afterAll(async () => {
    vi.unstubAllGlobals();
    if (currentRes && !currentRes.destroyed) {
      currentRes.destroy();
    }
    await new Promise<void>((resolve) => {
      server.close(() => resolve());
    });
  });

  it("delivers import binding frames to onImportBindingsEvent", async () => {
    const received: ImportBindingsChangedEvent[] = [];
    const runtime: unknown[] = [];
    const client = new ProfileEventsClient();
    client.onImportBindingsEvent((event) => received.push(event));
    client.onEvent((event) => runtime.push(event));
    client.start();
    try {
      await vi.waitFor(() => {
        expect(received).toHaveLength(1);
        expect(runtime).toHaveLength(1);
      });
    } finally {
      client.stop();
    }
    expect(received[0]).toEqual({
      event: "import_bindings_changed",
      profile_id: "p1",
      change_type: "binding_delete",
    });
  });
});
