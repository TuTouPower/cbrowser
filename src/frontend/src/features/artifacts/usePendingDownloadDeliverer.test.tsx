import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ApiClient } from "../../shared/api/client";
import { ApiError } from "../../shared/api/client";
import type {
  PendingDownloadsChangedEvent,
  PendingDownloadsChangedListener,
  ProfileEventsClient,
} from "../../shared/api/sse";
import type {
  PendingDownloadClaimResponse,
  PendingDownloadResponse,
} from "../../shared/api/types";
import { usePendingDownloadDeliverer } from "./usePendingDownloadDeliverer";

function pendingItem(
  id: string,
  name: string,
  size: number,
  state: "pending" | "claimed" = "pending",
): PendingDownloadResponse {
  return {
    id,
    profile_id: "p1",
    name,
    size,
    state,
    created_at: "2026-12-21T00:00:00Z",
  };
}

function claimOf(item: PendingDownloadResponse, token = "claim-token"): PendingDownloadClaimResponse {
  return {
    ...item,
    state: "claimed",
    claim_token: token,
    claim_expires_at: "2026-12-21T00:02:00Z",
  };
}

function makeClient() {
  return {
    pendingDownloads: {
      list: vi.fn<() => Promise<PendingDownloadResponse[]>>(async () => []),
      claim: vi.fn<(id: string) => Promise<PendingDownloadClaimResponse>>(),
      content: vi.fn<(id: string, token: string) => Promise<Blob>>(),
      renew: vi.fn<(id: string, token: string) => Promise<{ claim_expires_at?: string }>>(
        async () => ({ claim_expires_at: "2026-12-21T00:10:00Z" }),
      ),
      ack: vi.fn<(id: string, token: string) => Promise<void>>(async () => undefined),
      release: vi.fn<(id: string, token: string) => Promise<void>>(async () => undefined),
    },
  };
}

function makeSse() {
  let listener: PendingDownloadsChangedListener | null = null;
  const sse = {
    onPendingDownloadsEvent: vi.fn((cb: PendingDownloadsChangedListener) => {
      listener = cb;
      return () => {
        listener = null;
      };
    }),
  };
  return {
    sse: sse as unknown as ProfileEventsClient,
    emit: (event: PendingDownloadsChangedEvent) => listener?.(event),
  };
}

describe("usePendingDownloadDeliverer", () => {
  let clicked: HTMLAnchorElement[];
  let createObjectURL: ReturnType<typeof vi.fn>;
  let revokeObjectURL: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    localStorage.clear();
    clicked = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicked.push(this);
    });
    createObjectURL = vi.fn(() => "blob:pending-download");
    revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      value: createObjectURL,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      value: revokeObjectURL,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("claims, streams, triggers the host download, and acknowledges once", async () => {
    const item = pendingItem("dl_111111111111", "季度报告 (1).pdf", 11);
    const api = makeClient();
    api.pendingDownloads.list.mockResolvedValue([item]);
    api.pendingDownloads.claim.mockResolvedValue(claimOf(item));
    api.pendingDownloads.content.mockResolvedValue(new Blob(["hello world"]));
    const { sse } = makeSse();

    const { unmount } = renderHook(() =>
      usePendingDownloadDeliverer(api as unknown as ApiClient, sse, {
        pollIntervalMs: 0,
      }),
    );

    await waitFor(() => expect(api.pendingDownloads.ack).toHaveBeenCalledTimes(1));
    expect(clicked).toHaveLength(1);
    expect(api.pendingDownloads.claim).toHaveBeenCalledWith("dl_111111111111");
    expect(api.pendingDownloads.content).toHaveBeenCalledWith(
      "dl_111111111111",
      "claim-token",
    );
    expect(clicked[0]?.download).toBe("季度报告 (1).pdf");
    expect(clicked[0]?.href).toContain("blob:pending-download");
    expect(api.pendingDownloads.ack).toHaveBeenCalledWith(
      "dl_111111111111",
      "claim-token",
    );
    expect(api.pendingDownloads.release).not.toHaveBeenCalled();
    unmount();
  });

  it("delivers a pending item when a pending_downloads_changed SSE event arrives", async () => {
    const item = pendingItem("dl_222222222222", "report.csv", 5);
    const api = makeClient();
    api.pendingDownloads.list
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([item]);
    api.pendingDownloads.claim.mockResolvedValue(claimOf(item));
    api.pendingDownloads.content.mockResolvedValue(new Blob(["csv!!"]));
    const { sse, emit } = makeSse();

    const { unmount } = renderHook(() =>
      usePendingDownloadDeliverer(api as unknown as ApiClient, sse, {
        pollIntervalMs: 0,
      }),
    );
    await waitFor(() => expect(api.pendingDownloads.list).toHaveBeenCalledTimes(1));
    expect(clicked).toHaveLength(0);

    act(() => {
      emit({ event: "pending_downloads_changed", profile_id: "p1", count: 1 });
    });

    await waitFor(() => expect(clicked).toHaveLength(1));
    expect(api.pendingDownloads.list).toHaveBeenCalledTimes(2);
    expect(api.pendingDownloads.ack).toHaveBeenCalledTimes(1);
    unmount();
  });

  it("skips an item claimed by another tab and does not save it twice", async () => {
    const first = pendingItem("dl_333333333333", "first.bin", 4);
    const second = pendingItem("dl_444444444444", "second.bin", 5);
    const api = makeClient();
    api.pendingDownloads.list.mockResolvedValue([first, second]);
    api.pendingDownloads.claim.mockImplementation(async (id) => {
      if (id === first.id) {
        throw new ApiError("already claimed", 409, undefined, "download_already_claimed", true);
      }
      return claimOf(second, "second-token");
    });
    api.pendingDownloads.content.mockResolvedValue(new Blob(["12345"]));
    const { sse } = makeSse();

    const { unmount } = renderHook(() =>
      usePendingDownloadDeliverer(api as unknown as ApiClient, sse, {
        pollIntervalMs: 0,
      }),
    );

    await waitFor(() => expect(clicked).toHaveLength(1));
    expect(clicked[0]?.download).toBe("second.bin");
    expect(api.pendingDownloads.content).toHaveBeenCalledTimes(1);
    expect(api.pendingDownloads.ack).toHaveBeenCalledWith(second.id, "second-token");
    expect(api.pendingDownloads.release).not.toHaveBeenCalled();
    unmount();
  });

  it("releases an incomplete stream and retries successfully without a partial save", async () => {
    const item = pendingItem("dl_555555555555", "partial.bin", 100);
    const api = makeClient();
    api.pendingDownloads.list.mockResolvedValue([item]);
    api.pendingDownloads.claim
      .mockResolvedValueOnce(claimOf(item, "first-token"))
      .mockResolvedValueOnce(claimOf(item, "second-token"));
    api.pendingDownloads.content
      .mockResolvedValueOnce(new Blob(["short"]))
      .mockResolvedValueOnce(new Blob(["x".repeat(100)]));
    const { sse } = makeSse();

    const { unmount } = renderHook(() =>
      usePendingDownloadDeliverer(api as unknown as ApiClient, sse, {
        pollIntervalMs: 0,
        retryDelayMs: 20,
      }),
    );

    await waitFor(() => expect(clicked).toHaveLength(1));
    expect(api.pendingDownloads.release).toHaveBeenCalledWith(
      item.id,
      "first-token",
    );
    expect(api.pendingDownloads.ack).toHaveBeenCalledWith(
      item.id,
      "second-token",
    );
    expect(clicked[0]?.download).toBe("partial.bin");
    unmount();
  });

  it("does not trigger a second host save when ack fails after the save", async () => {
    const item = pendingItem("dl_666666666666", "saved-once.bin", 4);
    const api = makeClient();
    api.pendingDownloads.list.mockResolvedValue([item]);
    api.pendingDownloads.claim
      .mockResolvedValueOnce(claimOf(item, "ack-token-1"))
      .mockResolvedValueOnce(claimOf(item, "ack-token-2"));
    api.pendingDownloads.content.mockResolvedValue(new Blob(["data"]));
    api.pendingDownloads.ack
      .mockRejectedValueOnce(
        new ApiError("claim expired", 409, undefined, "claim_expired", true),
      )
      .mockResolvedValueOnce(undefined);
    const { sse } = makeSse();

    const { unmount } = renderHook(() =>
      usePendingDownloadDeliverer(api as unknown as ApiClient, sse, {
        pollIntervalMs: 0,
        retryDelayMs: 20,
      }),
    );

    await waitFor(() =>
      expect(api.pendingDownloads.ack).toHaveBeenCalledWith(
        item.id,
        "ack-token-2",
      ),
    );
    expect(clicked).toHaveLength(1);
    expect(api.pendingDownloads.content).toHaveBeenCalledTimes(1);
    expect(api.pendingDownloads.release).toHaveBeenCalledWith(
      item.id,
      "ack-token-1",
    );
    unmount();
  });

  it("retries ack with the stored claim token when release also fails", async () => {
    const item = pendingItem("dl_777777777777", "retry-ack.bin", 4);
    const api = makeClient();
    api.pendingDownloads.list
      .mockResolvedValueOnce([item])
      .mockResolvedValue([{ ...item, state: "claimed" }]);
    api.pendingDownloads.claim.mockResolvedValue(claimOf(item, "stored-token"));
    api.pendingDownloads.content.mockResolvedValue(new Blob(["data"]));
    api.pendingDownloads.ack
      .mockRejectedValueOnce(
        new ApiError("temporary failure", 400, undefined, "temporary", true),
      )
      .mockResolvedValueOnce(undefined);
    api.pendingDownloads.release.mockRejectedValueOnce(new Error("release down"));
    const { sse } = makeSse();

    const { unmount } = renderHook(() =>
      usePendingDownloadDeliverer(api as unknown as ApiClient, sse, {
        pollIntervalMs: 0,
        retryDelayMs: 20,
      }),
    );

    await waitFor(() => expect(api.pendingDownloads.ack).toHaveBeenCalledTimes(2));
    expect(api.pendingDownloads.claim).toHaveBeenCalledTimes(1);
    expect(api.pendingDownloads.content).toHaveBeenCalledTimes(1);
    expect(api.pendingDownloads.ack).toHaveBeenNthCalledWith(
      1,
      item.id,
      "stored-token",
    );
    expect(api.pendingDownloads.ack).toHaveBeenNthCalledWith(
      2,
      item.id,
      "stored-token",
    );
    expect(clicked).toHaveLength(1);
    unmount();
  });

  it("does not run when the API stub lacks pendingDownloads", async () => {
    const api = { auth: { session: vi.fn() } } as unknown as ApiClient;
    const { sse } = makeSse();
    const { unmount } = renderHook(() =>
      usePendingDownloadDeliverer(api, sse, { pollIntervalMs: 0 }),
    );
    await act(async () => {
      await Promise.resolve();
    });
    expect(sse.onPendingDownloadsEvent).toHaveBeenCalled();
    unmount();
  });
});
