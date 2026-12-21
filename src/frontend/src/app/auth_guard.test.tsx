import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { QueryClient } from "@tanstack/react-query";
import { AppProviders } from "./providers";
import { routes } from "./router";
import { ApiError, type ApiClient } from "../shared/api/client";
import type { ProfileEventsClient } from "../shared/api/sse";
import type { ProfileResponse, ProfileRuntimeResponse } from "../shared/api/types";
import { sanitizeNextPath } from "../features/auth/redirect";
import { SESS_PAGE } from "../features/browser-session/session_keys";

const PROFILE: ProfileResponse = {
  id: "p1",
  name: "Profile Alpha",
  display_number: 1,
  fingerprint_seed: 101,
  screen_width: 1920,
  screen_height: 1080,
  color_scheme: "light",
  clipboard_sync: false,
  allow_extensions: false,
  extension_ids: [],
  set_google_default: true,
  disable_idle_sleep: false,
  restore_session: true,
  mute_audio: false,
  user_data_dir: "/data/p1",
  sort_order: 0,
  current_config_version: 1,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

const RUNTIME: ProfileRuntimeResponse = {
  profile_id: "p1",
  display_number: 1,
  desired_state: "stopped",
  observed_state: "stopped",
  runtime_instance_id: null,
  config_version: 1,
  config_pending: false,
  state_revision: 1,
  failure_count: 0,
  restart_blocked: false,
  last_exit_event_id: null,
  updated_at: "2026-01-01T00:00:00Z",
};

interface MockedApi {
  state: { authenticated: boolean };
  client: ApiClient;
  expireOnNextMutation: () => void;
  triggerUnauthorized: () => void;
}

function makeFakeSse(): ProfileEventsClient & {
  start: ReturnType<typeof vi.fn>;
  stop: ReturnType<typeof vi.fn>;
} {
  return {
    start: vi.fn(),
    stop: vi.fn(),
    onEvent: vi.fn(() => () => {}),
    onError: vi.fn(() => () => {}),
  } as unknown as ProfileEventsClient & {
    start: ReturnType<typeof vi.fn>;
    stop: ReturnType<typeof vi.fn>;
  };
}

/**
 * Builds a fresh stub client per scenario and hands it to AppProviders via
 * its apiClient prop (A22). The production singleton is never mutated, so
 * scenarios cannot leak into each other through shared client state.
 */
let currentApi: MockedApi;

function mockApi(authenticated: boolean): MockedApi {
  const state = { authenticated };
  let unauthorized: (() => void) | undefined;
  let expireNextMutation = false;

  const client = {
    setOnUnauthorized: (callback?: () => void) => {
      unauthorized = callback;
    },
    setCsrfToken: vi.fn(),
    request: vi.fn(async () => []),
    health: { check: vi.fn(async () => undefined) },
    auth: {
      session: vi.fn(async () => {
        if (!state.authenticated) {
          throw new ApiError("Authentication required", 401);
        }
        return { authenticated: true, csrf_token: "mock-csrf-token" };
      }),
      login: vi.fn(async () => {
        state.authenticated = true;
        return { csrf_token: "mock-csrf-token" };
      }),
      logout: vi.fn(async () => {
        state.authenticated = false;
      }),
    },
    profiles: {
      list: vi.fn(async () => [PROFILE]),
      get: vi.fn(async () => PROFILE),
      getRuntime: vi.fn(async () => RUNTIME),
      stop: vi.fn(async () => RUNTIME),
      setDesiredState: vi.fn(async () => {
        if (expireNextMutation) {
          state.authenticated = false;
          unauthorized?.();
          throw new ApiError("Invalid or expired session", 401);
        }
        return RUNTIME;
      }),
    },
    proxies: { list: vi.fn(async () => []) },
    fontSets: {
      list: vi.fn(async () => ({
        items: [],
        default_font_set_id: { windows: null, macos: null },
      })),
    },
    extensions: {
      list: vi.fn(async () => ({ items: [] })),
    },
    settings: {
      get: vi.fn(async () => ({
        theme: "dark" as const,
        locale: "zh" as const,
        idle_sleep_enabled: true,
        idle_sleep_minutes: 15,
      })),
      update: vi.fn(async () => ({
        theme: "dark" as const,
        locale: "zh" as const,
        idle_sleep_enabled: true,
        idle_sleep_minutes: 15,
      })),
    },
  } as unknown as ApiClient;

  currentApi = {
    state,
    client,
    expireOnNextMutation: () => {
      expireNextMutation = true;
    },
    triggerUnauthorized: () => unauthorized?.(),
  };
  return currentApi;
}

function renderApp(initialEntries: string[], sseClient = makeFakeSse()) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter(routes, { initialEntries });
  render(
    <AppProviders
      queryClient={queryClient}
      apiClient={currentApi.client}
      sseClient={sseClient}
    >
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { router, sseClient };
}

describe("auth guard and session expiry", () => {
  beforeEach(() => {
    localStorage.clear();
    mockApi(false);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("redirects unauthenticated app routes to /login and preserves the target", async () => {
    const api = mockApi(false);
    const { router } = renderApp(["/?profileId=p1"]);

    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(new URLSearchParams(router.state.location.search).get("next")).toBe(
      "/?profileId=p1",
    );
    expect(await screen.findByTestId("login-page")).toBeInTheDocument();
    expect(api.state.authenticated).toBe(false);
    expect(api.client.profiles.list).not.toHaveBeenCalled();
  });

  it("guards the global files route until authenticated", async () => {
    mockApi(false);
    const { router } = renderApp(["/files"]);
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(new URLSearchParams(router.state.location.search).get("next")).toBe(
      "/files",
    );
    expect(await screen.findByTestId("login-page")).toBeInTheDocument();
  });

  it("shows a loading state and issues no business requests while the session check is pending", async () => {
    const api = mockApi(false);
    api.client.auth.session = () => new Promise(() => {});
    const sseClient = makeFakeSse();
    renderApp(["/?profileId=p1"], sseClient);

    expect(await screen.findByTestId("auth-loading")).toBeInTheDocument();
    expect(screen.queryByTestId(SESS_PAGE)).not.toBeInTheDocument();
    expect(screen.queryByTestId("sidebar")).not.toBeInTheDocument();
    expect(api.client.profiles.list).not.toHaveBeenCalled();
    expect(sseClient.start).not.toHaveBeenCalled();
  });

  it("renders the app and starts SSE only after authentication", async () => {
    mockApi(true);
    const sseClient = makeFakeSse();
    renderApp(["/?profileId=p1"], sseClient);

    expect(await screen.findByTestId("sidebar")).toBeInTheDocument();
    expect(sseClient.start).toHaveBeenCalledTimes(1);
  });

  it("clears auth, stops SSE and redirects to /login preserving the target on API 401", async () => {
    const api = mockApi(true);
    const sseClient = makeFakeSse();
    const { router } = renderApp(["/?profileId=p1"], sseClient);

    await screen.findByTestId("sidebar");
    expect(sseClient.start).toHaveBeenCalled();

    api.triggerUnauthorized();

    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(new URLSearchParams(router.state.location.search).get("next")).toBe(
      "/?profileId=p1",
    );
    expect(await screen.findByTestId("login-page")).toBeInTheDocument();
    expect(sseClient.stop).toHaveBeenCalled();
  });

  it("logs out through the settings dialog useAuth, stops SSE and redirects to /login", async () => {
    const api = mockApi(true);
    const sseClient = makeFakeSse();
    const { router } = renderApp(["/?profileId=p1"], sseClient);

    // t074: settings is a wide dialog, not a /settings route. Opening it
    // must not leave the current page context.
    await screen.findByTestId("sidebar");
    fireEvent.click(screen.getByTestId("sidebar-settings-link"));
    expect(await screen.findByTestId("settings-dialog")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
    fireEvent.click(screen.getByTestId("settings-logout"));

    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(api.state.authenticated).toBe(false);
    expect(api.client.auth.logout).toHaveBeenCalled();
    expect(sseClient.stop).toHaveBeenCalled();
  });

  it("authenticates through AuthProvider and returns to the original target", async () => {
    const api = mockApi(false);
    const password = globalThis.crypto.randomUUID();
    const { router } = renderApp(["/login?next=%2F%3FprofileId%3Dp1"]);

    await screen.findByTestId("login-page");
    fireEvent.change(screen.getByTestId("login-password"), {
      target: { value: password },
    });
    fireEvent.click(screen.getByTestId("login-submit"));

    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(router.state.location.search).toBe("?profileId=p1");
    expect(api.state.authenticated).toBe(true);
    expect(api.client.auth.login).toHaveBeenCalledWith({ password });
    expect(await screen.findByTestId("sidebar")).toBeInTheDocument();
  });

  it("redirects authenticated visitors away from /login to the target or root", async () => {
    mockApi(true);
    const withTarget = renderApp(["/login?next=%2Fproxies"]);
    await waitFor(() =>
      expect(withTarget.router.state.location.pathname).toBe("/proxies"),
    );
    cleanup();

    const withoutTarget = renderApp(["/login"]);
    await waitFor(() =>
      expect(withoutTarget.router.state.location.pathname).toBe("/"),
    );
  });

  it("rejects open redirect targets", async () => {
    const hostile = [
      "//evil.example",
      "///evil.example",
      "/\\evil.example",
      "\\\\evil.example",
      "https://evil.example",
      "javascript:alert(1)",
    ];
    for (const target of hostile) {
      expect(sanitizeNextPath(target)).toBeNull();
    }
    expect(sanitizeNextPath("/?profileId=p1")).toBe("/?profileId=p1");
    expect(sanitizeNextPath("/settings")).toBe("/settings");
  });

  it("ignores an open redirect next value after login", async () => {
    mockApi(false);
    const password = globalThis.crypto.randomUUID();
    const { router } = renderApp(["/login?next=%2F%2Fevil.example"]);

    await screen.findByTestId("login-page");
    fireEvent.change(screen.getByTestId("login-password"), {
      target: { value: password },
    });
    fireEvent.click(screen.getByTestId("login-submit"));

    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(router.state.location.pathname).not.toContain("evil.example");
  });
});
