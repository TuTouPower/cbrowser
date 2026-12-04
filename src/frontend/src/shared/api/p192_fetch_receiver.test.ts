import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiClient } from "./client";
import { ProfileEventsClient } from "./sse";

describe("p192 WebIDL globalThis.fetch receiver guard across production clients", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("binds globalThis as receiver for default ApiClient.auth.login and ProfileEventsClient", async () => {
    let loginReceiver: unknown = null;
    let sseReceiver: unknown = null;

    const strictBrowserFetch = function (this: unknown, input: RequestInfo | URL): Promise<Response> {
      if (this !== globalThis) {
        return Promise.reject(new TypeError("Failed to execute 'fetch' on 'Window': Illegal invocation"));
      }
      const href = String(input);
      if (href.includes("/api/v1/auth/login")) {
        loginReceiver = this;
        return Promise.resolve(
          new Response(JSON.stringify({ authenticated: true, csrf_token: "csrf_192" }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      sseReceiver = this;
      const enc = new TextEncoder();
      const body = new ReadableStream<Uint8Array>({
        start(ctrl) {
          ctrl.enqueue(
            enc.encode(
              'id: 1\nevent: groups_changed\ndata: {"event":"groups_changed","entity_id":"g1"}\n\n',
            ),
          );
          ctrl.close();
        },
      });
      return Promise.resolve(
        new Response(body, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        }),
      );
    };

    vi.stubGlobal("fetch", strictBrowserFetch);

    const api = new ApiClient();
    const res = await api.auth.login({ password: "admin-password-123" });
    expect(res.csrf_token).toBe("csrf_192");
    expect(loginReceiver).toBe(globalThis);

    const sse = new ProfileEventsClient({ reconnectIntervalMs: 60_000 });
    const received: string[] = [];
    sse.onReferenceEvent((ev) => received.push(ev.event));
    sse.start();
    await vi.waitFor(() => {
      expect(received).toEqual(["groups_changed"]);
    });
    sse.stop();
    expect(sseReceiver).toBe(globalThis);
  });
});
