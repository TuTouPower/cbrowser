import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CleanSlateApp } from "./CleanSlateApp";
import {
  DualModeCloneDialog,
  IdentityGuardBanner,
  ProxyDiagnosticBadge,
  UnifiedIntentProgressBar,
} from "./EnvironmentsAndProxiesView";
import { mapClientPointToRemote } from "./NativeSurfaceCanvas";
import { WorkbenchSessionPage } from "./WorkbenchSessionPage";
import { SingleCoreApiClient, parseSseBuffer, resolveSameOriginUrl } from "./api_client";
import { StreamedViewStore } from "./streamed_workbench";

describe("clean-slate frontend API security, SSE stream, and UI guards", () => {
  it("blocks cross-origin, protocol-relative, and backslash URLs before sending credentials", () => {
    const origin = "https://127.0.0.1:18443";
    expect(resolveSameOriginUrl("/api/v1/profiles", origin)).toBe("https://127.0.0.1:18443/api/v1/profiles");
    expect(() => resolveSameOriginUrl("https://evil.example/api/v1/profiles", origin)).toThrow();
    expect(() => resolveSameOriginUrl("//evil.example/api", origin)).toThrow();
    expect(() => resolveSameOriginUrl("/\\evil.example/api", origin)).toThrow();
  });

  it("parses chunked SSE view_delta and intent_progress frames into StreamedViewStore", async () => {
    const store = new StreamedViewStore();
    const events: string[] = [];
    let carry = parseSseBuffer(
      'id: ep:1\nevent: view_delta\ndata: {"seq":1,"entity_kind":"profile","entity_id":"p1",',
      "",
      (t) => events.push(t),
      false,
    );
    expect(events).toHaveLength(0);

    carry = parseSseBuffer(
      '"change_type":"upserted","payload":{"name":"Alpha"}}\n\nid: ep:job:j1:1\nevent: intent_progress\ndata: {"job_id":"j1","processed":1,"total":2}',
      carry,
      (t, _id, raw) => {
        events.push(t);
        if (t === "view_delta") {
          store.applyDelta(JSON.parse(raw));
        }
      },
      true,
    );
    expect(carry).toBe("");
    expect(events).toEqual(["view_delta", "intent_progress"]);
    expect(store.get("profile", "p1")?.name).toBe("Alpha");

    const stubFetch = vi.fn(async () => {
      return new Response(JSON.stringify({ authenticated: true, csrf_token: "csrf_123" }), { status: 200 });
    });
    const client = new SingleCoreApiClient({
      origin: "https://127.0.0.1:18443",
      fetchImpl: stubFetch as unknown as typeof fetch,
    });
    const auth = await client.login("secret-admin-pass");
    expect(auth.csrf_token).toBe("csrf_123");
  });

  it("invokes globalThis.fetch with globalThis receiver to avoid browser Illegal invocation", async () => {
    const origFetch = globalThis.fetch;
    const strictBrowserFetch = vi.fn(function (this: unknown) {
      if (this !== globalThis) {
        throw new TypeError("Failed to execute 'fetch' on 'Window': Illegal invocation");
      }
      return Promise.resolve(new Response(JSON.stringify({ authenticated: true, csrf_token: "csrf_bound" }), { status: 200 }));
    });
    globalThis.fetch = strictBrowserFetch as unknown as typeof fetch;
    try {
      const client = new SingleCoreApiClient({ origin: "https://127.0.0.1:18443" });
      const res = await client.login("secret-admin-pass");
      expect(res.csrf_token).toBe("csrf_bound");
      expect(strictBrowserFetch).toHaveBeenCalledTimes(1);
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it("renders IdentityGuardBanner, DualModeCloneDialog, and 4-way ProxyDiagnosticBadge cleanly", () => {
    const onAlign = vi.fn();
    const onClone = vi.fn();

    render(
      <div>
        <IdentityGuardBanner
          issues={[
            {
              code: "western_egress_exposes_cjk_fonts",
              message_zh: "欧美代理暴露了中文字体",
              message_en: "Western proxy exposes CJK fonts",
            },
          ]}
          onAlignClick={onAlign}
        />
        <DualModeCloneDialog sourceName="US-Account-1" onConfirm={onClone} />
        <ProxyDiagnosticBadge status="failed" failureKind="proxy_auth_rejected" />
        <UnifiedIntentProgressBar total={4} processed={2} failed={0} sleepDeferReason="active_download" />
      </div>,
    );

    fireEvent.click(screen.getByTestId("env-identity-align-btn"));
    expect(onAlign).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByTestId("env-clone-mode-stateful_migration"));
    fireEvent.click(screen.getByTestId("env-clone-submit"));
    expect(onClone).toHaveBeenCalledWith("stateful_migration", "US-Account-1 - Copy");

    expect(screen.getByTestId("proxy-diagnostic-failed").textContent).toBe("代理账号密码被拒");
    expect(screen.getByTestId("env-sleep-defer-badge").textContent).toContain("正在下载文件");
  });

  it("supports 2-pane split workbench swap, keyboard ratio resize, and fullscreen focus without remount", () => {
    const wireSpy = vi.fn();
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: vi.fn(async () => undefined) },
    });
    render(
      <WorkbenchSessionPage
        environments={[
          {
            profileId: "p1",
            name: "Env-One",
            observedState: "running",
            remoteWidth: 1920,
            remoteHeight: 1080,
            proxyLabel: "US · Seattle · 38ms",
            platformLabel: "Windows",
          },
          {
            profileId: "p2",
            name: "Env-Two",
            observedState: "running",
            remoteWidth: 1440,
            remoteHeight: 900,
            proxyLabel: "JP · Tokyo · 29ms",
            platformLabel: "macOS",
          },
        ]}
        initialOpenIds={["p1", "p2"]}
        sendWireMessage={wireSpy}
      />,
    );

    const divider = screen.getByTestId("sess-split-divider");
    expect(divider.textContent).toBe("50%");
    fireEvent.keyDown(divider, { key: "ArrowRight" });
    expect(divider.textContent).toBe("55%");

    fireEvent.click(screen.getByTestId("sess-focus-enter"));
    expect(screen.getByTestId("sess-surface-p1")).toBeDefined();
    expect(screen.getByTestId("sess-surface-p2")).toBeDefined();
    fireEvent.click(screen.getByTestId("sess-focus-exit"));

    // Details drawer one-click copy
    fireEvent.click(screen.getByTestId("sess-details-toggle"));
    fireEvent.click(screen.getByTestId("sess-copy-proxy"));
    expect(screen.getByTestId("sess-copy-proxy").textContent).toBe("已复制");

    // Remote coordinate mapping preserves locked remote resolution (#05)
    const mapped = mapClientPointToRemote(250, 150, { left: 50, top: 50, width: 400, height: 200 }, 1920, 1080);
    expect(mapped).toEqual({ x: 960, y: 540 });
  });

  it("drives CleanSlateApp login, navigation, settings dialog, and time-machine restore panel", async () => {
    const stubFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/v1/auth/me")) {
        return new Response(JSON.stringify({ error: "unauthorized", message: "请先登录", retryable: false }), { status: 401 });
      }
      if (url.endsWith("/api/v1/auth/login") && method === "POST") {
        return new Response(JSON.stringify({ authenticated: true, csrf_token: "csrf_app" }), { status: 200 });
      }
      if (url.includes("/api/v1/profiles/collection")) {
        return new Response(
          JSON.stringify({
            total: 1,
            seq: 1,
            items: [{ profile_id: "p1", name: "Primary-Env", observed_state: "running", fingerprint_platform: "windows" }],
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/v1/proxies")) {
        return new Response(JSON.stringify({ total: 0, items: [] }), { status: 200 });
      }
      if (url.endsWith("/api/v1/settings")) {
        return new Response(
          JSON.stringify({ theme: "dark", locale: "zh", idle_sleep_enabled: true, idle_sleep_minutes: 15 }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/v1/restore-points")) {
        return new Response(JSON.stringify({ items: [] }), { status: 200 });
      }
      if (url.endsWith("/api/v1/system/resources")) {
        return new Response(
          JSON.stringify({ process_rss_bytes: 64 * 1024 * 1024, disk_free_bytes: 100 * 1024 * 1024 * 1024, active_sandboxes: 1 }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/v1/events")) {
        return new Response("", { status: 200, headers: { "content-type": "text/event-stream" } });
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    });

    const client = new SingleCoreApiClient({
      origin: "https://127.0.0.1:18443",
      fetchImpl: stubFetch as unknown as typeof fetch,
    });

    render(<CleanSlateApp apiClient={client} />);
    await waitFor(() => expect(screen.getByTestId("cs-login-screen")).toBeDefined());

    fireEvent.change(screen.getByTestId("cs-login-password"), { target: { value: "admin-secret-123" } });
    fireEvent.click(screen.getByTestId("cs-login-submit"));

    await waitFor(() => expect(screen.getByTestId("cs-app-shell")).toBeDefined());
    await waitFor(() => expect(screen.getByTestId("cs-env-row-p1")).toBeDefined());

    fireEvent.click(screen.getByTestId("cs-nav-proxies"));
    expect(screen.getByTestId("cs-view-proxies")).toBeDefined();

    fireEvent.click(screen.getByTestId("cs-open-settings"));
    expect(screen.getByTestId("cs-settings-dialog")).toBeDefined();
    expect(screen.getByTestId("settings-timemachine-panel")).toBeDefined();
  });
});
