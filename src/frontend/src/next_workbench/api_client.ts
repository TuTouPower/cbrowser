/**
 * Same-origin single-core API client & incremental SSE stream consumer.
 *
 * Enforces strict same-origin resolution before attaching credentials, attaches
 * X-CSRF-Token and Idempotency-Key on mutations, parses unified ErrorResponse,
 * and feeds live view_delta + intent_progress SSE frames into StreamedViewStore.
 */

import { StreamedViewStore, type ViewDeltaMessage } from "./streamed_workbench";

export class SingleCoreApiError extends Error {
  readonly status: number;
  readonly errorCode: string;
  readonly retryable: boolean;
  readonly details: unknown;

  constructor(status: number, errorCode: string, message: string, retryable: boolean, details?: unknown) {
    super(message);
    this.name = "SingleCoreApiError";
    this.status = status;
    this.errorCode = errorCode;
    this.retryable = retryable;
    this.details = details;
  }
}

export function resolveSameOriginUrl(pathOrUrl: string, currentOrigin: string): string {
  if (!pathOrUrl.startsWith("/") || pathOrUrl.startsWith("//") || pathOrUrl.startsWith("/\\")) {
    throw new SingleCoreApiError(0, "cross_origin_blocked", "禁止向跨源地址发送携带凭据的请求", false);
  }
  const resolved = new URL(pathOrUrl, currentOrigin);
  if (resolved.origin !== currentOrigin) {
    throw new SingleCoreApiError(0, "cross_origin_blocked", "解析后的请求源与当前站点不一致", false);
  }
  return resolved.toString();
}

export function parseSseBuffer(
  chunkText: string,
  carry: string,
  onEvent: (eventType: string, eventId: string, dataJson: string) => void,
  flushRemainder = false,
): string {
  const combined = carry + chunkText.replace(/\r\n/g, "\n");
  const blocks = combined.split("\n\n");
  const remainder = flushRemainder ? "" : (blocks.pop() ?? "");

  for (const block of blocks) {
    if (!block.trim()) {
      continue;
    }
    let eventType = "message";
    let eventId = "";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) {
        eventType = line.slice("event:".length).trim();
      } else if (line.startsWith("id:")) {
        eventId = line.slice("id:".length).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice("data:".length).trim());
      }
    }
    if (dataLines.length > 0) {
      onEvent(eventType, eventId, dataLines.join("\n"));
    }
  }
  return remainder;
}

export interface IntentSubmitResponse {
  readonly job_id: string;
  readonly state: "running" | "done";
  readonly total: number;
  readonly processed: number;
}

export interface RestorePointSummary {
  readonly snapshot_id: string;
  readonly created_at: string;
  readonly mechanism: string;
  readonly logical_bytes: number;
  readonly checkpoint_seq: number;
  readonly profile_count: number;
  readonly elapsed_ms: number;
}

export class SingleCoreApiClient {
  private csrfToken: string | null = null;
  private readonly origin: string;
  private readonly fetchImpl: typeof fetch;

  constructor(options?: { origin?: string; fetchImpl?: typeof fetch; initialCsrfToken?: string }) {
    this.origin = options?.origin ?? (typeof window !== "undefined" ? window.location.origin : "https://127.0.0.1:56661");
    this.fetchImpl =
      options?.fetchImpl && options.fetchImpl !== globalThis.fetch
        ? options.fetchImpl
        : (input, init) => globalThis.fetch(input, init);
    this.csrfToken = options?.initialCsrfToken ?? null;
  }

  setCsrfToken(token: string | null): void {
    this.csrfToken = token;
  }

  async request<T>(
    method: "GET" | "POST" | "PATCH" | "DELETE",
    path: string,
    options?: { body?: Record<string, unknown>; idempotencyKey?: string; signal?: AbortSignal },
  ): Promise<T> {
    const url = resolveSameOriginUrl(path, this.origin);
    const headers: Record<string, string> = {
      Accept: "application/json",
    };
    if (method !== "GET") {
      headers["Content-Type"] = "application/json";
      if (this.csrfToken) {
        headers["X-CSRF-Token"] = this.csrfToken;
      }
      headers["Idempotency-Key"] = options?.idempotencyKey ?? `idem_${ cryptoRandomHex(12) }`;
    }

    const resp = await this.fetchImpl(url, {
      method,
      headers,
      credentials: "same-origin",
      body: options?.body ? JSON.stringify(options.body) : undefined,
      signal: options?.signal,
    });

    const json = (await resp.json()) as Record<string, unknown>;
    if (!resp.ok) {
      const code = typeof json.error === "string" ? json.error : "protocol_error";
      const msg = typeof json.message === "string" ? json.message : "服务端返回非标准错误";
      const retryable = Boolean(json.retryable);
      throw new SingleCoreApiError(resp.status, code, msg, retryable, json.details);
    }
    return json as T;
  }

  async login(credential: string): Promise<{ authenticated: boolean; csrf_token: string }> {
    const res = await this.request<{ authenticated: boolean; csrf_token: string }>("POST", "/api/v1/auth/login", {
      body: { password: credential },
    });
    this.csrfToken = res.csrf_token;
    return res;
  }

  async me(): Promise<{ authenticated: boolean; csrf_token: string }> {
    const res = await this.request<{ authenticated: boolean; csrf_token: string }>("GET", "/api/v1/auth/me");
    this.csrfToken = res.csrf_token;
    return res;
  }

  async logout(): Promise<{ authenticated: boolean }> {
    const res = await this.request<{ authenticated: boolean }>("POST", "/api/v1/auth/logout");
    this.csrfToken = null;
    return res;
  }

  async listProfiles(query?: { q?: string; state?: string; group_id?: string; platform?: string; proxy_id?: string }): Promise<{
    total: number;
    seq: number;
    items: Record<string, unknown>[];
  }> {
    const params = new URLSearchParams();
    if (query?.q) params.set("q", query.q);
    if (query?.state) params.set("state", query.state);
    if (query?.group_id) params.set("group_id", query.group_id);
    if (query?.platform) params.set("platform", query.platform);
    if (query?.proxy_id) params.set("proxy_id", query.proxy_id);
    const suffix = params.toString() ? `?${params.toString()}` : "";
    return this.request("GET", `/api/v1/profiles/collection${suffix}`);
  }

  async getProfile(profileId: string): Promise<Record<string, unknown>> {
    return this.request("GET", `/api/v1/profiles/${encodeURIComponent(profileId)}`);
  }

  async createProfile(body: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.request("POST", "/api/v1/profiles", { body });
  }

  async updateProfile(profileId: string, patch: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.request("PATCH", `/api/v1/profiles/${encodeURIComponent(profileId)}`, { body: patch });
  }

  async resetProfile(profileId: string): Promise<Record<string, unknown>> {
    return this.request("POST", `/api/v1/profiles/${encodeURIComponent(profileId)}/reset`);
  }

  async listGroups(): Promise<{ items: Record<string, unknown>[] }> {
    return this.request("GET", "/api/v1/groups");
  }

  async createGroup(name: string, color: string): Promise<Record<string, unknown>> {
    return this.request("POST", "/api/v1/groups", { body: { name, color } });
  }

  async listProxies(): Promise<{ total: number; items: Record<string, unknown>[] }> {
    return this.request("GET", "/api/v1/proxies");
  }

  async createProxy(proxyUrl: string, name?: string, notes?: string): Promise<Record<string, unknown>> {
    return this.request("POST", "/api/v1/proxies", { body: { proxy_url: proxyUrl, name, notes } });
  }

  async deleteProxy(proxyId: string): Promise<{ deleted: string }> {
    return this.request("DELETE", `/api/v1/proxies/${encodeURIComponent(proxyId)}`);
  }

  async getSettings(): Promise<Record<string, unknown>> {
    return this.request("GET", "/api/v1/settings");
  }

  async updateSettings(patch: Record<string, unknown>): Promise<Record<string, unknown>> {
    return this.request("PATCH", "/api/v1/settings", { body: patch });
  }

  async getSystemResources(): Promise<Record<string, unknown>> {
    return this.request("GET", "/api/v1/system/resources");
  }

  async listRestorePoints(): Promise<{ items: RestorePointSummary[] }> {
    return this.request("GET", "/api/v1/restore-points");
  }

  buildSurfaceWsUrl(profileId: string): string {
    const httpUrl = new URL(resolveSameOriginUrl(`/stream/${encodeURIComponent(profileId)}/surface`, this.origin));
    httpUrl.protocol = httpUrl.protocol === "https:" ? "wss:" : "ws:";
    return httpUrl.toString();
  }

  async alignProfileIdentity(profileId: string): Promise<Record<string, unknown>> {
    return this.request("POST", `/api/v1/profiles/${encodeURIComponent(profileId)}/align-identity`);
  }

  async cloneProfile(
    profileId: string,
    mode: "template_new_identity" | "stateful_migration",
    name: string,
  ): Promise<Record<string, unknown>> {
    return this.request("POST", `/api/v1/profiles/${encodeURIComponent(profileId)}/clone`, {
      body: { mode, name },
    });
  }

  async submitIntent(
    action: "proxy_probe" | "start" | "stop" | "apply_config_and_restart" | "move_to_group" | "delete_profile",
    targetIds: readonly string[],
    params?: Record<string, unknown>,
    idempotencyKey?: string,
  ): Promise<IntentSubmitResponse> {
    return this.request<IntentSubmitResponse>("POST", "/api/v1/intents", {
      body: { action, target_ids: Array.from(targetIds), params: params ?? {} },
      idempotencyKey,
    });
  }

  async createRestorePoint(): Promise<RestorePointSummary> {
    return this.request<RestorePointSummary>("POST", "/api/v1/restore-points");
  }

  async restoreFromPoint(snapshotId: string): Promise<{ restored: string; seq: number }> {
    return this.request("POST", `/api/v1/restore-points/${encodeURIComponent(snapshotId)}/restore`);
  }

  async consumeEventsStream(viewStore: StreamedViewStore, signal?: AbortSignal): Promise<void> {
    const url = resolveSameOriginUrl("/api/v1/events", this.origin);
    const resp = await this.fetchImpl(url, {
      method: "GET",
      headers: { Accept: "text/event-stream" },
      credentials: "same-origin",
      signal,
    });
    if (!resp.ok || !resp.body) {
      throw new SingleCoreApiError(resp.status, "sse_failed", "无法建立实时状态订阅流", resp.status >= 500);
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let carry = "";

    const handleFrame = (eventType: string, _id: string, dataJson: string): void => {
      const parsed = JSON.parse(dataJson) as Record<string, unknown>;
      if (eventType === "view_delta") {
        viewStore.applyDelta(parsed as unknown as ViewDeltaMessage);
      } else if (eventType === "intent_progress" && typeof parsed.job_id === "string") {
        viewStore.applyDelta({
          seq: viewStore.currentSeq + 1,
          entity_kind: "job",
          entity_id: parsed.job_id,
          change_type: "upserted",
          payload: parsed,
        });
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        const tail = decoder.decode();
        parseSseBuffer(tail, carry, handleFrame, true);
        break;
      }
      carry = parseSseBuffer(decoder.decode(value, { stream: true }), carry, handleFrame, false);
    }
  }
}

function cryptoRandomHex(byteLen: number): string {
  const bytes = new Uint8Array(byteLen);
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < byteLen; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}
