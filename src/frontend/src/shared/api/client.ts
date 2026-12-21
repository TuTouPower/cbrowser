import type {
  ArtifactBatchResponse,
  ArtifactCollectionPage,
  ArtifactResponse,
  AutomationEndpointResponse,
  CandidateEntry,
  GroupCollectionPage,
  ProfileCollectionPage,
  ProfileControlStateData,
  ProfileResponse,
  ProfileCreateRequest,
  ProfileDeletionBatchResponse,
  ProfileDeletionOperation,
  ProfileUpdateRequest,
  ProfileRuntimeResponse,
  LoginRequest,
  LoginResponse,
  SessionResponse,
  GroupResponse,
  GroupCreateRequest,
  GroupUpdateRequest,
  GroupReorderRequest,
  ProxyCandidateEntry,
  ProxyCollectionPage,
  ProxyCountryRange,
  ProxyResponse,
  ProxyCreateRequest,
  ProxyUpdateRequest,
  ProxyUsedByResponse,
  ProxyProbeJob,
  ProxyProbeJobAccepted,
  ProxyProbeJobRequest,
  ProfileBatchJobRequest,
  RuntimeAlertsResponse,
  FontSetListResponse,
  ExtensionAssetListResponse,
  ExtensionAssetResponse,
  ExtensionUsedByResponse,
  UserSettingsResponse,
  UserSettingsUpdateRequest,
  ImportTokenCreateRequest,
  ImportTokenResponse,
  ImportBindingResponse,
  ImportBindingDeleteResponse,
  PendingDownloadResponse,
  PendingDownloadClaimResponse,
} from "./types";
import { resolveSameOriginUrl } from "./same_origin";

/** t076: build a query string from defined params only.
 * Takes `object` (not a Record): collection param types are interfaces,
 * which carry no index signature and would otherwise be rejected. */
export function buildQuery(params: object): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      query.set(key, String(value));
    }
  }
  const text = query.toString();
  return text ? `?${text}` : "";
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public data?: unknown,
    public errorCode?: string,
    public retryable: boolean = false,
    public details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function getCsrfTokenFromCookie(): string | null {
  if (typeof document === "undefined" || !document.cookie) return null;
  const match = document.cookie.match(/(?:^|;\s*)cbrowser_csrf=([^;]*)/);
  return match && match[1] ? decodeURIComponent(match[1]) : null;
}

export function shouldRetryRequest(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError) {
    return error.retryable && failureCount < 2;
  }
  return failureCount < 1;
}

export function newIdempotencyKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export interface ApiClientOptions {
  onUnauthorized?: () => void;
  defaultTimeoutMs?: number;
  uploadTimeoutMs?: number;
  longOperationTimeoutMs?: number;
  fetchImpl?: typeof fetch;
}

export class ApiClient {
  private onUnauthorized?: () => void;
  private inMemoryCsrfToken: string | null = null;
  private readonly fetchImpl?: typeof fetch;
  readonly defaultTimeoutMs: number;
  readonly uploadTimeoutMs: number;
  readonly longOperationTimeoutMs: number;

  constructor(options: ApiClientOptions = {}) {
    this.onUnauthorized = options.onUnauthorized;
    this.fetchImpl = options.fetchImpl;
    this.defaultTimeoutMs = options.defaultTimeoutMs ?? 30_000;
    this.uploadTimeoutMs = options.uploadTimeoutMs ?? 5 * 60_000;
    this.longOperationTimeoutMs = options.longOperationTimeoutMs ?? 120_000;
  }

  setCsrfToken(token: string | null): void {
    this.inMemoryCsrfToken = token;
  }

  getCsrfToken(): string | null {
    return getCsrfTokenFromCookie() || this.inMemoryCsrfToken;
  }

  setOnUnauthorized(callback?: () => void): void {
    this.onUnauthorized = callback;
  }

  private async requestWithParser<T>(
    endpoint: string,
    init: RequestInit = {},
    timeoutMs: number = this.defaultTimeoutMs,
    parse: (response: Response) => Promise<T>,
  ): Promise<T> {
    // The same-origin decision is made on the final resolved URL, never
    // on the raw endpoint prefix: backslash and protocol-relative
    // variants normalize to a cross-origin target inside the URL parser
    // and must be refused before credentials or CSRF are attached.
    const target = resolveSameOriginUrl(endpoint);
    if (!target) {
      throw new ApiError("Cross-origin API requests are not allowed", 0);
    }
    const url = target.href;

    const method = (init.method || "GET").toUpperCase();
    const headers = new Headers(init.headers || {});

    // All requests include credentials
    const credentials = init.credentials || "include";

    // For write requests, include X-CSRF-Token
    if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
      const csrf = this.getCsrfToken();
      if (csrf) {
        headers.set("X-CSRF-Token", csrf);
      }
    }

    if (init.body && typeof init.body === "string" && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }

    const controller = new AbortController();
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
    const externalSignal = init.signal;
    const onExternalAbort = () => controller.abort();
    if (externalSignal) {
      if (externalSignal.aborted) controller.abort();
      else externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
    let response: Response;
    try {
      const fetchFn = this.fetchImpl ?? globalThis.fetch;
      response = await fetchFn.call(globalThis, url, {
        ...init,
        method,
        headers,
        credentials,
        signal: controller.signal,
      });

      if (response.status === 401) {
        if (this.onUnauthorized) {
          this.onUnauthorized();
        }
      }

      if (!response.ok) {
        let errorMessage = response.statusText || `Request failed with status ${response.status}`;
        let errorData: unknown = null;
        try {
          errorData = await response.json();
          if (errorData && typeof errorData === "object") {
            const record = errorData as Record<string, unknown>;
            // t056 A15 unified shape: prefer `message`, then a string
            // `details` (a 422 carries its field errors there as a list).
            if (typeof record.message === "string" && record.message.length > 0) {
              errorMessage = record.message;
            } else if (
              typeof record.details === "string" &&
              record.details.length > 0
            ) {
              errorMessage = record.details;
            }
          }
        } catch (err) {
          // A body read aborted by the timeout/external signal is not a
          // "non-JSON response": let the outer mapping classify it.
          if (controller.signal.aborted) throw err;
          // Non-JSON response
        }
        const payload =
          errorData && typeof errorData === "object"
            ? (errorData as Record<string, unknown>)
            : undefined;
        throw new ApiError(
          errorMessage,
          response.status,
          errorData,
          typeof payload?.error === "string" ? payload.error : undefined,
          Boolean(payload?.retryable),
          payload?.details,
        );
      }

      if (response.status === 204 || response.headers.get("content-length") === "0") {
        return undefined as unknown as T;
      }

      return await parse(response);
    } catch (err) {
      if (err instanceof ApiError) {
        throw err;
      }
      if (timedOut) {
        throw new ApiError("Request timed out", 0, undefined, "timeout", true);
      }
      if (externalSignal?.aborted) {
        // Caller-initiated cancellation is not a timeout and must not be
        // retried: the caller explicitly abandoned this request.
        throw new ApiError("Request cancelled", 0, undefined, "cancelled", false);
      }
      if (controller.signal.aborted) {
        throw new ApiError("Request timed out", 0, undefined, "timeout", true);
      }
      throw err;
    } finally {
      // The request ends only when the response body has been fully read
      // (or the operation failed): keep the timeout armed and the external
      // abort listener attached until this outermost finally (A18).
      clearTimeout(timer);
      if (externalSignal) {
        externalSignal.removeEventListener("abort", onExternalAbort);
      }
    }
  }

  async request<T>(
    endpoint: string,
    init: RequestInit = {},
    timeoutMs: number = this.defaultTimeoutMs,
  ): Promise<T> {
    return this.requestWithParser(endpoint, init, timeoutMs, async (response) => {
      const contentType = response.headers.get("content-type") || "";
      if (contentType.includes("application/json")) {
        return (await response.json()) as T;
      }
      return (await response.text()) as unknown as T;
    });
  }

  readonly profiles = {
    list: async (): Promise<ProfileResponse[]> => {
      return this.request<ProfileResponse[]>("/api/v1/profiles");
    },
    /** t076 AC-001: bounded server-side page (search/filter/sort/paging). */
    listCollection: async (params: {
      search?: string;
      group_id?: string;
      proxy_id?: string;
      status?: string;
      platform?: string;
      sort?:
        | "default"
        | "manual"
        | "status"
        | "name"
        | "name_desc"
        | "recent"
        | "created";
      page?: number;
      page_size?: number;
    } = {}): Promise<ProfileCollectionPage> => {
      return this.request<ProfileCollectionPage>(
        `/api/v1/profiles/collection${buildQuery(params)}`,
      );
    },
    /** t076 AC-006: bounded name search over profiles. */
    listCandidates: async (
      search = "",
      limit = 20,
    ): Promise<CandidateEntry[]> => {
      return this.request<CandidateEntry[]>(
        `/api/v1/profiles/candidates${buildQuery({ search, limit })}`,
      );
    },
    /** t098: compact read model — only profiles with a live
     * coordinator error (drives the global banner). Row runtime state
     * travels with the collection page itself. */
    getRuntimeAlerts: async (): Promise<RuntimeAlertsResponse> => {
      return this.request<RuntimeAlertsResponse>(
        "/api/v1/profiles/runtime-alerts",
      );
    },
    get: async (profileId: string): Promise<ProfileResponse> => {
      return this.request<ProfileResponse>(`/api/v1/profiles/${encodeURIComponent(profileId)}`);
    },
    create: async (data: ProfileCreateRequest, idempotencyKey?: string): Promise<ProfileResponse> => {
      return this.request<ProfileResponse>("/api/v1/profiles", {
        method: "POST",
        body: JSON.stringify(data),
        headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      });
    },
    update: async (profileId: string, data: ProfileUpdateRequest, idempotencyKey?: string): Promise<ProfileResponse> => {
      return this.request<ProfileResponse>(`/api/v1/profiles/${encodeURIComponent(profileId)}`, {
        method: "PATCH",
        body: JSON.stringify(data),
        headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      });
    },
    delete: async (profileId: string, idempotencyKey?: string): Promise<void> => {
      await this.request<void>(`/api/v1/profiles/${encodeURIComponent(profileId)}`, {
        method: "DELETE",
        headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      });
    },
    /** t078: accept an explicit deletion target set; returns the
     * durable per-target operations to poll. */
    createDeletions: async (
      profileIds: string[],
      idempotencyKey?: string,
    ): Promise<ProfileDeletionBatchResponse> => {
      return this.request<ProfileDeletionBatchResponse>(
        "/api/v1/profile-deletions",
        {
          method: "POST",
          headers: idempotencyKey
            ? { "Idempotency-Key": idempotencyKey }
            : undefined,
          body: JSON.stringify({ profile_ids: profileIds }),
        },
      );
    },
    getDeletionBatch: async (
      batchId: string,
    ): Promise<ProfileDeletionBatchResponse> => {
      return this.request<ProfileDeletionBatchResponse>(
        `/api/v1/profile-deletions/batches/${encodeURIComponent(batchId)}`,
      );
    },
    getDeletion: async (
      operationId: string,
    ): Promise<ProfileDeletionOperation> => {
      return this.request<ProfileDeletionOperation>(
        `/api/v1/profile-deletions/${encodeURIComponent(operationId)}`,
      );
    },
    retryDeletion: async (
      operationId: string,
    ): Promise<ProfileDeletionOperation> => {
      return this.request<ProfileDeletionOperation>(
        `/api/v1/profile-deletions/${encodeURIComponent(operationId)}/retry`,
        { method: "POST" },
      );
    },
    getRuntime: async (profileId: string): Promise<ProfileRuntimeResponse> => {
      return this.request<ProfileRuntimeResponse>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/runtime`,
      );
    },
    retrySearchDefaults: async (
      profileId: string,
      idempotencyKey?: string,
    ): Promise<ProfileRuntimeResponse> => {
      // The backend turns the caller's Idempotency-Key into the end-to-end
      // request_id and deduplicates repeats; without a key every call is a
      // fresh execution, so the mutation hook always supplies one (A19).
      return this.request<ProfileRuntimeResponse>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/runtime/search-defaults/retry`,
        {
          method: "POST",
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
    restoreControl: async (
      profileId: string,
      idempotencyKey?: string,
    ): Promise<ProfileControlStateData> => {
      // t031: explicit human restore. Returns the control state; the
      // mutation hook merges it into the cached runtime response.
      return this.request<ProfileControlStateData>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/control/restore`,
        {
          method: "POST",
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
    setDesiredState: async (
      profileId: string,
      desiredState: "running" | "stopped",
      idempotencyKey?: string,
    ): Promise<ProfileRuntimeResponse> => {
      return this.request<ProfileRuntimeResponse>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/runtime/desired-state`,
        {
          method: "PATCH",
          body: JSON.stringify({ desired_state: desiredState }),
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
    stop: async (profileId: string, idempotencyKey?: string): Promise<ProfileRuntimeResponse> => {
      return this.request<ProfileRuntimeResponse>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/stop`,
        {
          method: "POST",
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
        this.longOperationTimeoutMs,
      );
    },
    restart: async (profileId: string, idempotencyKey?: string): Promise<ProfileRuntimeResponse> => {
      return this.request<ProfileRuntimeResponse>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/restart`,
        {
          method: "POST",
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
        this.longOperationTimeoutMs,
      );
    },
    duplicate: async (
      profileId: string,
      data: { include_browser_state: boolean; name?: string },
      idempotencyKey?: string,
    ): Promise<ProfileResponse> => {
      return this.request<ProfileResponse>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/duplicate`,
        {
          method: "POST",
          body: JSON.stringify(data),
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
    reset: async (profileId: string, idempotencyKey?: string): Promise<ProfileResponse> => {
      return this.request<ProfileResponse>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/reset`,
        {
          method: "POST",
          body: JSON.stringify({ confirm: true }),
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
  };

  readonly artifacts = {
    list: async (profileId: string): Promise<ArtifactResponse[]> => {
      return this.request<ArtifactResponse[]>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/artifacts`,
      );
    },
    listCollection: async (params: {
      profile_id?: string;
      kind?: "upload" | "download";
      search?: string;
      page?: number;
      page_size?: number;
    } = {}): Promise<ArtifactCollectionPage> => {
      return this.request<ArtifactCollectionPage>(
        `/api/v1/artifacts/collection${buildQuery(params)}`,
      );
    },
    batchDelete: async (
      artifactIds: string[],
      idempotencyKey?: string,
    ): Promise<ArtifactBatchResponse> => {
      return this.request<ArtifactBatchResponse>(
        "/api/v1/artifacts/batch-delete",
        {
          method: "POST",
          body: JSON.stringify({ artifact_ids: artifactIds }),
          headers: idempotencyKey
            ? { "Idempotency-Key": idempotencyKey }
            : undefined,
        },
      );
    },
    batchCopy: async (
      artifactIds: string[],
      targetProfileId: string,
      idempotencyKey?: string,
    ): Promise<ArtifactBatchResponse> => {
      return this.request<ArtifactBatchResponse>(
        "/api/v1/artifacts/batch-copy",
        {
          method: "POST",
          body: JSON.stringify({
            artifact_ids: artifactIds,
            target_profile_id: targetProfileId,
          }),
          headers: idempotencyKey
            ? { "Idempotency-Key": idempotencyKey }
            : undefined,
        },
      );
    },
    batchMove: async (
      artifactIds: string[],
      targetProfileId: string,
      idempotencyKey?: string,
    ): Promise<ArtifactBatchResponse> => {
      return this.request<ArtifactBatchResponse>(
        "/api/v1/artifacts/batch-move",
        {
          method: "POST",
          body: JSON.stringify({
            artifact_ids: artifactIds,
            target_profile_id: targetProfileId,
          }),
          headers: idempotencyKey
            ? { "Idempotency-Key": idempotencyKey }
            : undefined,
        },
      );
    },
    batchDownload: async (
      artifactIds: string[],
      idempotencyKey?: string,
    ): Promise<{ blob: Blob; filename: string }> => {
      return this.requestWithParser(
        "/api/v1/artifacts/batch-download",
        {
          method: "POST",
          body: JSON.stringify({ artifact_ids: artifactIds }),
          headers: idempotencyKey
            ? { "Idempotency-Key": idempotencyKey }
            : undefined,
        },
        this.longOperationTimeoutMs,
        async (response) => {
          const disposition = response.headers.get("content-disposition") || "";
          const match = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
          let filename = "cbrowser-files.zip";
          if (match?.[1]) {
            try {
              filename = decodeURIComponent(match[1].trim());
            } catch {
              filename = match[1].trim();
            }
          }
          return { blob: await response.blob(), filename };
        },
      );
    },
    upload: async (
      profileId: string,
      file: File,
      idempotencyKey?: string,
    ): Promise<ArtifactResponse> => {
      return this.request<ArtifactResponse>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/artifacts?filename=${encodeURIComponent(file.name)}`,
        {
          method: "POST",
          body: file,
          headers: {
            "Content-Type": file.type || "application/octet-stream",
            ...(idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {}),
          },
        },
        this.uploadTimeoutMs,
      );
    },
    delete: async (
      profileId: string,
      artifactId: string,
      idempotencyKey?: string,
    ): Promise<void> => {
      await this.request<void>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/artifacts/${encodeURIComponent(artifactId)}`,
        {
          method: "DELETE",
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
    downloadUrl: (profileId: string, artifactId: string): string => {
      const path = `/api/v1/profiles/${encodeURIComponent(profileId)}/artifacts/${encodeURIComponent(artifactId)}`;
      const target = resolveSameOriginUrl(path);
      // The path is built only from encoded ids, so it is same-origin by
      // construction; return the path form so the link can never point
      // at a foreign origin.
      return target ? `${target.pathname}${target.search}` : path;
    },
  };

  readonly pendingDownloads = {
    list: async (): Promise<PendingDownloadResponse[]> => {
      return this.request<PendingDownloadResponse[]>(
        "/api/v1/pending-downloads",
      );
    },
    claim: async (downloadId: string): Promise<PendingDownloadClaimResponse> => {
      return this.request<PendingDownloadClaimResponse>(
        `/api/v1/pending-downloads/${encodeURIComponent(downloadId)}/claim`,
        { method: "POST" },
      );
    },
    content: async (
      downloadId: string,
      claimToken: string,
      signal?: AbortSignal,
    ): Promise<Blob> => {
      const blob = await this.requestWithParser<Blob | undefined>(
        `/api/v1/pending-downloads/${encodeURIComponent(downloadId)}/content`,
        {
          method: "GET",
          headers: { "X-Download-Claim": claimToken },
          signal,
        },
        this.longOperationTimeoutMs,
        async (response) => response.blob(),
      );
      return blob ?? new Blob([]);
    },
    renew: async (
      downloadId: string,
      claimToken: string,
    ): Promise<{ claim_expires_at?: string }> => {
      return this.request<{ claim_expires_at?: string }>(
        `/api/v1/pending-downloads/${encodeURIComponent(downloadId)}/renew`,
        {
          method: "POST",
          headers: { "X-Download-Claim": claimToken },
        },
      );
    },
    ack: async (downloadId: string, claimToken: string): Promise<void> => {
      await this.request<void>(
        `/api/v1/pending-downloads/${encodeURIComponent(downloadId)}/ack`,
        {
          method: "POST",
          headers: { "X-Download-Claim": claimToken },
        },
      );
    },
    release: async (downloadId: string, claimToken: string): Promise<void> => {
      await this.request<void>(
        `/api/v1/pending-downloads/${encodeURIComponent(downloadId)}/release`,
        {
          method: "POST",
          headers: { "X-Download-Claim": claimToken },
        },
      );
    },
  };

  readonly automation = {
    status: async (profileId: string): Promise<AutomationEndpointResponse> => {
      return this.request<AutomationEndpointResponse>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/automation`,
      );
    },
  };

  readonly auth = {
    login: async (req: LoginRequest): Promise<LoginResponse> => {
      const res = await this.request<LoginResponse>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify(req),
      });
      if (res?.csrf_token) {
        this.setCsrfToken(res.csrf_token);
      }
      return res;
    },
    logout: async (): Promise<void> => {
      try {
        await this.request<void>("/api/v1/auth/logout", {
          method: "POST",
        });
      } finally {
        // A failed logout request must not leave a usable CSRF token
        // behind: the local session is over either way.
        this.setCsrfToken(null);
      }
    },
    session: async (): Promise<SessionResponse> => {
      const res = await this.request<SessionResponse>("/api/v1/auth/session");
      if (res?.csrf_token) {
        this.setCsrfToken(res.csrf_token);
      }
      return res;
    },
  };

  readonly groups = {
    list: async (): Promise<GroupResponse[]> => {
      return this.request<GroupResponse[]>("/api/v1/groups");
    },
    /** t076 review f006: one group by id, for echoing a selected
     * filter value outside the bounded candidate page. */
    get: async (groupId: string): Promise<GroupResponse> => {
      return this.request<GroupResponse>(
        `/api/v1/groups/${encodeURIComponent(groupId)}`,
      );
    },
    /** t076 AC-001: bounded server-side page. */
    listCollection: async (params: {
      search?: string;
      page?: number;
      page_size?: number;
    } = {}): Promise<GroupCollectionPage> => {
      return this.request<GroupCollectionPage>(
        `/api/v1/groups/collection${buildQuery(params)}`,
      );
    },
    /** t076 AC-006: bounded name search over groups. */
    listCandidates: async (
      search = "",
      limit = 20,
    ): Promise<CandidateEntry[]> => {
      return this.request<CandidateEntry[]>(
        `/api/v1/groups/candidates${buildQuery({ search, limit })}`,
      );
    },
    create: async (
      data: GroupCreateRequest,
      idempotencyKey?: string,
    ): Promise<GroupResponse> => {
      return this.request<GroupResponse>("/api/v1/groups", {
        method: "POST",
        body: JSON.stringify(data),
        headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      });
    },
    update: async (
      groupId: string,
      data: GroupUpdateRequest,
      idempotencyKey?: string,
    ): Promise<GroupResponse> => {
      return this.request<GroupResponse>(
        `/api/v1/groups/${encodeURIComponent(groupId)}`,
        {
          method: "PATCH",
          body: JSON.stringify(data),
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
    remove: async (groupId: string, idempotencyKey?: string): Promise<void> => {
      await this.request<void>(
        `/api/v1/groups/${encodeURIComponent(groupId)}`,
        {
          method: "DELETE",
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
    reorder: async (
      data: GroupReorderRequest,
      idempotencyKey?: string,
    ): Promise<GroupResponse[]> => {
      return this.request<GroupResponse[]>("/api/v1/groups/reorder", {
        method: "POST",
        body: JSON.stringify(data),
        headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      });
    },
  };

  readonly proxies = {
    list: async (): Promise<ProxyResponse[]> => {
      return this.request<ProxyResponse[]>("/api/v1/proxies");
    },
    /** t076 AC-001/AC-006: bounded server-side page. */
    listCollection: async (params: {
      search?: string;
      country_code?: string;
      city?: string;
      scheme?: string;
      status?: "all" | "ok" | "failed" | "pending" | "unknown";
      sort?: "default" | "latency" | "name" | "name_desc" | "used_by" | "status";
      page?: number;
      page_size?: number;
    } = {}): Promise<ProxyCollectionPage> => {
      return this.request<ProxyCollectionPage>(
        `/api/v1/proxies/collection${buildQuery(params)}`,
      );
    },
    /** t076 AC-006: bounded name/host search over proxies. */
    listCandidates: async (
      search = "",
      limit = 20,
    ): Promise<ProxyCandidateEntry[]> => {
      return this.request<ProxyCandidateEntry[]>(
        `/api/v1/proxies/candidates${buildQuery({ search, limit })}`,
      );
    },
    /** t076 AC-006: stable country -> city ranges. */
    listCountries: async (): Promise<ProxyCountryRange[]> => {
      return this.request<ProxyCountryRange[]>("/api/v1/proxies/countries");
    },
    /** t076 AC-004: used-by detail in the same union as the count. */
    getUsedBy: async (proxyId: string): Promise<ProxyUsedByResponse> => {
      return this.request<ProxyUsedByResponse>(
        `/api/v1/proxies/${encodeURIComponent(proxyId)}/used-by`,
      );
    },
    get: async (proxyId: string): Promise<ProxyResponse> => {
      return this.request<ProxyResponse>(
        `/api/v1/proxies/${encodeURIComponent(proxyId)}`,
      );
    },
    create: async (
      data: ProxyCreateRequest,
      idempotencyKey?: string,
    ): Promise<ProxyResponse> => {
      return this.request<ProxyResponse>("/api/v1/proxies", {
        method: "POST",
        body: JSON.stringify(data),
        headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
      });
    },
    update: async (
      proxyId: string,
      data: ProxyUpdateRequest,
      idempotencyKey?: string,
    ): Promise<ProxyResponse> => {
      return this.request<ProxyResponse>(
        `/api/v1/proxies/${encodeURIComponent(proxyId)}`,
        {
          method: "PATCH",
          body: JSON.stringify(data),
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
    remove: async (proxyId: string, idempotencyKey?: string): Promise<void> => {
      await this.request<void>(
        `/api/v1/proxies/${encodeURIComponent(proxyId)}`,
        {
          method: "DELETE",
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
  };

  /** t094: submit a server-owned probe job. Submission is a short
   * request (202 receipt) — it deliberately uses the default timeout,
   * not longOperationTimeoutMs. */
  readonly probes = {
    createProbeJob: async (
      input: ProxyProbeJobRequest,
    ): Promise<ProxyProbeJobAccepted> => {
      return this.request<ProxyProbeJobAccepted>(
        "/api/v1/proxies/probe-jobs",
        { method: "POST", body: JSON.stringify(input) },
      );
    },
    getProbeJob: async (jobId: string): Promise<ProxyProbeJob> => {
      return this.request<ProxyProbeJob>(
        `/api/v1/proxies/probe-jobs/${encodeURIComponent(jobId)}`,
      );
    },
  };

  /** t094 AC-007: server-driven environment batch jobs. */
  readonly profileBatchJobs = {
    submit: async (
      input: ProfileBatchJobRequest,
    ): Promise<ProxyProbeJobAccepted> => {
      return this.request<ProxyProbeJobAccepted>(
        "/api/v1/profile-batch-jobs",
        { method: "POST", body: JSON.stringify(input) },
      );
    },
    get: async (jobId: string): Promise<ProxyProbeJob> => {
      return this.request<ProxyProbeJob>(
        `/api/v1/profile-batch-jobs/${encodeURIComponent(jobId)}`,
      );
    },
  };

  readonly settings = {
    get: async (): Promise<UserSettingsResponse> => {
      return this.request<UserSettingsResponse>("/api/v1/settings");
    },
    update: async (data: UserSettingsUpdateRequest): Promise<UserSettingsResponse> => {
      return this.request<UserSettingsResponse>("/api/v1/settings", {
        method: "PATCH",
        body: JSON.stringify(data),
      });
    },
  };

  readonly fontSets = {
    list: async (): Promise<FontSetListResponse> => {
      return this.request<FontSetListResponse>("/api/v1/font-sets");
    },
  };

  readonly extensions = {
    list: async (): Promise<ExtensionAssetListResponse> => {
      return this.request<ExtensionAssetListResponse>("/api/v1/extensions");
    },
    upload: async (
      file: File,
      idempotencyKey?: string,
    ): Promise<ExtensionAssetResponse> => {
      return this.request<ExtensionAssetResponse>(
        `/api/v1/extensions?filename=${encodeURIComponent(file.name)}`,
        {
          method: "POST",
          body: file,
          headers: {
            "Content-Type": file.type || "application/octet-stream",
            ...(idempotencyKey ? { "Idempotency-Key": idempotencyKey } : {}),
          },
        },
        this.uploadTimeoutMs,
      );
    },
    getUsedBy: async (assetId: string): Promise<ExtensionUsedByResponse> => {
      return this.request<ExtensionUsedByResponse>(
        `/api/v1/extensions/${encodeURIComponent(assetId)}/used-by`,
      );
    },
    remove: async (
      assetId: string,
      idempotencyKey?: string,
    ): Promise<void> => {
      await this.request<void>(
        `/api/v1/extensions/${encodeURIComponent(assetId)}`,
        {
          method: "DELETE",
          headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
        },
      );
    },
  };

  readonly health = {
    check: async (): Promise<void> => {
      await this.request<void>("/api/v1/health");
    },
  };

  /** t0353: Chrome data import token issuance and source-binding management. */
  readonly chromeImport = {
    issueToken: async (
      input: ImportTokenCreateRequest = {},
    ): Promise<ImportTokenResponse> => {
      return this.request<ImportTokenResponse>("/api/v1/import-tokens", {
        method: "POST",
        body: JSON.stringify(input),
      });
    },
    getBinding: async (profileId: string): Promise<ImportBindingResponse | null> => {
      try {
        return await this.request<ImportBindingResponse>(
          `/api/v1/profiles/${encodeURIComponent(profileId)}/import-binding`,
        );
      } catch (err: unknown) {
        if (err instanceof ApiError && err.status === 404) {
          return null;
        }
        throw err;
      }
    },
    deleteBinding: async (
      profileId: string,
    ): Promise<ImportBindingDeleteResponse> => {
      return this.request<ImportBindingDeleteResponse>(
        `/api/v1/profiles/${encodeURIComponent(profileId)}/import-binding`,
        { method: "DELETE" },
      );
    },
  };
}

export const defaultApiClient = new ApiClient();
