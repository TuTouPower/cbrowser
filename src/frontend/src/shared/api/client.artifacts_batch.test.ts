import { describe, expect, it, vi } from "vitest";
import { ApiClient, ApiError } from "./client";

const batchResponse = {
  items: [],
  succeeded: 0,
  failed: 0,
  skipped: 0,
};

describe("ApiClient artifact batch endpoints", () => {
  it("queries the cross-environment collection with filters and pagination", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({ items: [], total: 0, page: 2, page_size: 20 }),
        { status: 200, headers: { "content-type": "application/json" } },
      ),
    );
    const client = new ApiClient();
    try {
      await client.artifacts.listCollection({
        profile_id: "p 1",
        kind: "download",
        search: "报告",
        page: 2,
        page_size: 20,
      });
      const [url, init] = fetchSpy.mock.calls[0]!;
      const parsed = new URL(String(url));
      expect(parsed.pathname + parsed.search).toBe(
        `/api/v1/artifacts/collection?profile_id=p+1&kind=download&search=${encodeURIComponent("报告")}&page=2&page_size=20`,
      );
      expect(init?.method).toBe("GET");
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("posts batch delete/copy/move with idempotency keys and CSRF header", async () => {
    const calls: Array<{ url: string; init: RequestInit }> = [];
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(
      async (url, init) => {
        calls.push({ url: String(url), init: init ?? {} });
        return new Response(JSON.stringify(batchResponse), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      },
    );
    const client = new ApiClient();
    client.setCsrfToken("csrf-token");
    try {
      await client.artifacts.batchDelete(["a1"], "key-del");
      await client.artifacts.batchCopy(["a1", "a2"], "p2", "key-copy");
      await client.artifacts.batchMove(["a3"], "p2", "key-move");
      expect(calls.map((call) => new URL(call.url).pathname)).toEqual([
        "/api/v1/artifacts/batch-delete",
        "/api/v1/artifacts/batch-copy",
        "/api/v1/artifacts/batch-move",
      ]);
      expect(calls[0]!.init.body).toBe(JSON.stringify({ artifact_ids: ["a1"] }));
      expect(calls[1]!.init.body).toBe(
        JSON.stringify({ artifact_ids: ["a1", "a2"], target_profile_id: "p2" }),
      );
      expect(calls[2]!.init.body).toBe(
        JSON.stringify({ artifact_ids: ["a3"], target_profile_id: "p2" }),
      );
      for (const call of calls) {
        const headers = new Headers(call.init.headers);
        expect(headers.get("X-CSRF-Token")).toBe("csrf-token");
        expect(call.init.method).toBe("POST");
      }
      expect(new Headers(calls[0]!.init.headers).get("Idempotency-Key")).toBe(
        "key-del",
      );
      expect(new Headers(calls[1]!.init.headers).get("Idempotency-Key")).toBe(
        "key-copy",
      );
      expect(new Headers(calls[2]!.init.headers).get("Idempotency-Key")).toBe(
        "key-move",
      );
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("downloads a ZIP blob and decodes the UTF-8 attachment filename", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("zip-bytes", {
        status: 200,
        headers: {
          "content-type": "application/zip",
          "content-disposition":
            "attachment; filename=\"cbrowser-files.zip\"; filename*=UTF-8''%E6%96%87%E4%BB%B6.zip",
        },
      }),
    );
    const client = new ApiClient();
    try {
      const archive = await client.artifacts.batchDownload(["a1", "a2"], "key-zip");
      expect(archive.filename).toBe("文件.zip");
      expect(archive.blob).toBeInstanceOf(Blob);
      expect(await archive.blob.text()).toBe("zip-bytes");
      const [url, init] = fetchSpy.mock.calls[0]!;
      expect(new URL(String(url)).pathname).toBe("/api/v1/artifacts/batch-download");
      expect(init?.method).toBe("POST");
      expect(init?.body).toBe(
        JSON.stringify({ artifact_ids: ["a1", "a2"] }),
      );
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("surfaces batch download ErrorResponse details as ApiError", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          error: "artifact_not_found",
          message: "未找到文件 a9",
          retryable: false,
          details: { artifact_id: "a9" },
        }),
        { status: 404, headers: { "content-type": "application/json" } },
      ),
    );
    const client = new ApiClient();
    try {
      await expect(client.artifacts.batchDownload(["a9"])).rejects.toMatchObject(
        {
          name: ApiError.name,
          status: 404,
          message: "未找到文件 a9",
          errorCode: "artifact_not_found",
        },
      );
    } finally {
      fetchSpy.mockRestore();
    }
  });
});
