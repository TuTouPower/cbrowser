import { describe, expect, it, vi } from "vitest";
import { ApiClient } from "./client";

describe("ApiClient pending download endpoints", () => {
  it("lists pending downloads with a GET", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify([]), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    const client = new ApiClient();
    try {
      expect(await client.pendingDownloads.list()).toEqual([]);
      const [url, init] = fetchSpy.mock.calls[0]!;
      expect(new URL(String(url)).pathname).toBe("/api/v1/pending-downloads");
      expect(init?.method).toBe("GET");
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("claims, fetches content with the claim token, and acknowledges with CSRF", async () => {
    const calls: Array<{ url: string; init: RequestInit }> = [];
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(
      async (url, init) => {
        calls.push({ url: String(url), init: init ?? {} });
        if (String(url).includes("/content")) {
          return new Response("payload-bytes", {
            status: 200,
            headers: { "content-type": "application/octet-stream" },
          });
        }
        return new Response(
          JSON.stringify({
            id: "dl_111111111111",
            profile_id: "p1",
            name: "报告.pdf",
            size: 13,
            state: "claimed",
            created_at: "2026-12-21T00:00:00Z",
            claim_token: "claim-token",
            claim_expires_at: "2026-12-21T00:02:00Z",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      },
    );
    const client = new ApiClient();
    client.setCsrfToken("csrf-token");
    try {
      const claim = await client.pendingDownloads.claim("dl_111111111111");
      expect(claim.claim_token).toBe("claim-token");
      const blob = await client.pendingDownloads.content(
        claim.id,
        claim.claim_token,
      );
      expect(await blob.text()).toBe("payload-bytes");
      const renewed = await client.pendingDownloads.renew(
        claim.id,
        claim.claim_token,
      );
      expect(renewed.claim_expires_at).toBe("2026-12-21T00:02:00Z");
      await client.pendingDownloads.ack(claim.id, claim.claim_token);
      await client.pendingDownloads.release(claim.id, claim.claim_token);

      expect(calls.map((call) => new URL(call.url).pathname)).toEqual([
        "/api/v1/pending-downloads/dl_111111111111/claim",
        "/api/v1/pending-downloads/dl_111111111111/content",
        "/api/v1/pending-downloads/dl_111111111111/renew",
        "/api/v1/pending-downloads/dl_111111111111/ack",
        "/api/v1/pending-downloads/dl_111111111111/release",
      ]);
      expect(new Headers(calls[0]!.init.headers).get("X-CSRF-Token")).toBe(
        "csrf-token",
      );
      expect(new Headers(calls[1]!.init.headers).get("X-Download-Claim")).toBe(
        "claim-token",
      );
      expect(new Headers(calls[2]!.init.headers).get("X-Download-Claim")).toBe(
        "claim-token",
      );
      expect(new Headers(calls[2]!.init.headers).get("X-CSRF-Token")).toBe(
        "csrf-token",
      );
      expect(new Headers(calls[3]!.init.headers).get("X-Download-Claim")).toBe(
        "claim-token",
      );
      expect(new Headers(calls[3]!.init.headers).get("X-CSRF-Token")).toBe(
        "csrf-token",
      );
      expect(new Headers(calls[4]!.init.headers).get("X-Download-Claim")).toBe(
        "claim-token",
      );
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("returns an empty Blob for a zero-byte pending download", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("", {
        status: 200,
        headers: {
          "content-type": "application/octet-stream",
          "content-length": "0",
        },
      }),
    );
    const client = new ApiClient();
    try {
      const blob = await client.pendingDownloads.content("dl_111111111111", "tok");
      expect(blob).toBeInstanceOf(Blob);
      expect(blob.size).toBe(0);
    } finally {
      fetchSpy.mockRestore();
    }
  });
});
