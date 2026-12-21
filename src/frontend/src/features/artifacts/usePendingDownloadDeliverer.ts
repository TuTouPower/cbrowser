import { useCallback, useEffect, useRef } from "react";
import { ApiError, type ApiClient } from "../../shared/api/client";
import type { ProfileEventsClient } from "../../shared/api/sse";
import type { PendingDownloadResponse } from "../../shared/api/types";

const ACK_RETRY_DELAYS_MS = [150, 300, 600, 1000];
const RENEW_INTERVAL_MS = 30_000;
const DELIVERED_STORAGE_KEY = "cbrowser.pendingDownloads.delivered";
const DELIVERED_TTL_MS = 24 * 60 * 60 * 1000;
const deliveredMemory = new Set<string>();
const cleanupTokens = new Map<string, string>();

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function readDeliveredMap(): Record<string, number> {
  try {
    if (typeof localStorage === "undefined") return {};
    const raw = localStorage.getItem(DELIVERED_STORAGE_KEY);
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return {};
    }
    const now = Date.now();
    const kept: Record<string, number> = {};
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (typeof value === "number" && Number.isFinite(value) && now - value < DELIVERED_TTL_MS) {
        kept[key] = value;
      }
    }
    return kept;
  } catch {
    return {};
  }
}

function writeDeliveredMap(map: Record<string, number>): void {
  try {
    if (typeof localStorage === "undefined") return;
    localStorage.setItem(DELIVERED_STORAGE_KEY, JSON.stringify(map));
  } catch {
    // Storage may be unavailable in private browsing; the in-memory set still prevents repeats in this tab.
  }
}

function markDelivered(downloadId: string): void {
  deliveredMemory.add(downloadId);
  const map = readDeliveredMap();
  map[downloadId] = Date.now();
  writeDeliveredMap(map);
}

function clearDelivered(downloadId: string): void {
  deliveredMemory.delete(downloadId);
  const map = readDeliveredMap();
  delete map[downloadId];
  writeDeliveredMap(map);
}

function wasDelivered(downloadId: string): boolean {
  if (deliveredMemory.has(downloadId)) return true;
  return typeof readDeliveredMap()[downloadId] === "number";
}

export function triggerHostDownload(blob: Blob, filename: string): boolean {
  if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") {
    return false;
  }
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return true;
}

type DeliveryOutcome = "done" | "skip" | "retry";
type AckResult = "ok" | "expired" | "retry";

async function ackWithRetry(
  api: ApiClient,
  downloadId: string,
  claimToken: string,
): Promise<AckResult> {
  for (let attempt = 0; attempt <= ACK_RETRY_DELAYS_MS.length; attempt += 1) {
    try {
      await api.pendingDownloads.ack(downloadId, claimToken);
      return "ok";
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 404) return "ok";
        if (err.status === 409) return "expired";
        if (err.status >= 400 && err.status < 500) return "retry";
      }
      if (attempt < ACK_RETRY_DELAYS_MS.length) {
        await sleep(ACK_RETRY_DELAYS_MS[attempt] ?? 1000);
      }
    }
  }
  return "retry";
}

async function releaseQuietly(
  api: ApiClient,
  downloadId: string,
  claimToken: string,
): Promise<boolean> {
  try {
    await api.pendingDownloads.release(downloadId, claimToken);
    return true;
  } catch {
    // The claim lease expires on the server if release cannot be delivered.
    return false;
  }
}

async function retryDeliveredAck(api: ApiClient, downloadId: string): Promise<DeliveryOutcome> {
  const token = cleanupTokens.get(downloadId);
  if (!token) return "skip";
  const result = await ackWithRetry(api, downloadId, token);
  if (result === "ok") {
    cleanupTokens.delete(downloadId);
    clearDelivered(downloadId);
    return "done";
  }
  if (result === "expired") {
    cleanupTokens.delete(downloadId);
    return "retry";
  }
  const released = await releaseQuietly(api, downloadId, token);
  if (released) cleanupTokens.delete(downloadId);
  return "retry";
}

async function cleanupDelivered(api: ApiClient, downloadId: string): Promise<DeliveryOutcome> {
  let claimed;
  try {
    claimed = await api.pendingDownloads.claim(downloadId);
  } catch (err) {
    if (err instanceof ApiError) {
      if (err.status === 404) {
        clearDelivered(downloadId);
        return "done";
      }
      if (err.status >= 400 && err.status < 500) return "skip";
    }
    return "retry";
  }
  const result = await ackWithRetry(api, claimed.id, claimed.claim_token);
  if (result === "ok") {
    cleanupTokens.delete(downloadId);
    clearDelivered(downloadId);
    return "done";
  }
  if (result === "retry") cleanupTokens.set(downloadId, claimed.claim_token);
  const released = await releaseQuietly(api, claimed.id, claimed.claim_token);
  if (released) cleanupTokens.delete(downloadId);
  return "retry";
}

async function deliverOne(api: ApiClient, downloadId: string): Promise<DeliveryOutcome> {
  if (wasDelivered(downloadId)) {
    return cleanupDelivered(api, downloadId);
  }
  let claimed;
  try {
    claimed = await api.pendingDownloads.claim(downloadId);
  } catch (err) {
    if (err instanceof ApiError && err.status >= 400 && err.status < 500) {
      return "skip";
    }
    return "retry";
  }

  const claimToken = claimed.claim_token;
  const renew =
    typeof api.pendingDownloads.renew === "function"
      ? setInterval(() => {
          void api.pendingDownloads.renew?.(claimed.id, claimToken).catch(() => undefined);
        }, RENEW_INTERVAL_MS)
      : null;
  try {
    const blob = await api.pendingDownloads.content(claimed.id, claimToken);
    if (blob.size !== claimed.size) {
      throw new Error("incomplete pending download");
    }
    if (!triggerHostDownload(blob, claimed.name || claimed.filename || "download")) {
      throw new Error("host download trigger unavailable");
    }
    markDelivered(claimed.id);
    const result = await ackWithRetry(api, claimed.id, claimToken);
    if (result === "ok") {
      cleanupTokens.delete(claimed.id);
      clearDelivered(claimed.id);
      return "done";
    }
    if (result === "retry") cleanupTokens.set(claimed.id, claimToken);
    const released = await releaseQuietly(api, claimed.id, claimToken);
    if (released) cleanupTokens.delete(claimed.id);
    return "retry";
  } catch {
    await releaseQuietly(api, claimed.id, claimToken);
    return "retry";
  } finally {
    if (renew !== null) clearInterval(renew);
  }
}

async function processItem(api: ApiClient, item: PendingDownloadResponse): Promise<DeliveryOutcome> {
  if (item.state !== "pending") {
    if (wasDelivered(item.id) && cleanupTokens.has(item.id)) {
      return retryDeliveredAck(api, item.id);
    }
    return "skip";
  }
  return wasDelivered(item.id)
    ? cleanupDelivered(api, item.id)
    : deliverOne(api, item.id);
}

export interface PendingDownloadDelivererOptions {
  retryDelayMs?: number;
  pollIntervalMs?: number;
}

export function usePendingDownloadDeliverer(
  client: ApiClient,
  sseClient?: ProfileEventsClient | null,
  options: PendingDownloadDelivererOptions = {},
): void {
  const retryDelayMs = options.retryDelayMs ?? 2000;
  const pollIntervalMs = options.pollIntervalMs ?? 5000;
  const clientRef = useRef(client);
  const runningRef = useRef(false);
  const rerunRef = useRef(false);
  const mountedRef = useRef(true);
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const processRef = useRef<() => Promise<void>>(async () => undefined);
  clientRef.current = client;

  const scheduleRetry = useCallback(() => {
    if (retryTimerRef.current !== null || !mountedRef.current) return;
    retryTimerRef.current = setTimeout(() => {
      retryTimerRef.current = null;
      void processRef.current();
    }, retryDelayMs);
  }, [retryDelayMs]);

  const processQueue = useCallback(async () => {
    if (runningRef.current) {
      rerunRef.current = true;
      return;
    }
    const api = clientRef.current;
    if (!api?.pendingDownloads?.list || typeof api.pendingDownloads.list !== "function") {
      return;
    }
    runningRef.current = true;
    try {
      do {
        rerunRef.current = false;
        let items: PendingDownloadResponse[];
        try {
          items = await api.pendingDownloads.list();
        } catch (err) {
          console.error("Failed to list pending downloads:", err);
          scheduleRetry();
          break;
        }
        let shouldRetry = false;
        for (const item of items) {
          if (!mountedRef.current) break;
          if ((await processItem(api, item)) === "retry") {
            shouldRetry = true;
            break;
          }
        }
        if (shouldRetry) {
          scheduleRetry();
          break;
        }
      } while (rerunRef.current && mountedRef.current);
    } finally {
      runningRef.current = false;
    }
  }, [scheduleRetry]);
  processRef.current = processQueue;

  useEffect(() => {
    mountedRef.current = true;
    void processQueue();

    const unsubscribe = sseClient?.onPendingDownloadsEvent?.(() => {
      void processQueue();
    });
    const onWake = () => {
      if (typeof document === "undefined" || document.visibilityState !== "hidden") {
        void processQueue();
      }
    };
    window.addEventListener("online", onWake);
    window.addEventListener("focus", onWake);
    document.addEventListener("visibilitychange", onWake);
    const interval =
      pollIntervalMs > 0 ? window.setInterval(onWake, pollIntervalMs) : null;

    return () => {
      mountedRef.current = false;
      unsubscribe?.();
      window.removeEventListener("online", onWake);
      window.removeEventListener("focus", onWake);
      document.removeEventListener("visibilitychange", onWake);
      if (interval !== null) window.clearInterval(interval);
      if (retryTimerRef.current !== null) {
        clearTimeout(retryTimerRef.current);
        retryTimerRef.current = null;
      }
    };
  }, [sseClient, processQueue, pollIntervalMs]);
}
