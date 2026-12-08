import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import {
  createMemoryRouter,
  MemoryRouter,
  Route,
  RouterProvider,
  Routes,
  useLocation,
} from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider, en } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { AuthProvider } from "../auth/useAuth";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type {
  ProfileResponse,
  RuntimeCapabilitiesResponse,
} from "../../shared/api/types";
import { redactLogText } from "../../shared/logging";
import { AppLayout } from "../../app/AppLayout";
import { routes } from "../../app/router";
import { SESS_PAGE } from "../browser-session/session_keys";
import { EnvironmentTable } from "../profiles/EnvironmentTable";
import { EnvironmentListPage } from "../profiles/EnvironmentListPage";
import { ProfileCreateDialog } from "../profiles/ProfileCreateDialog";

const DESKTOP_CAPABILITIES: RuntimeCapabilitiesResponse = {
  runtime_mode: "desktop",
  container_mode: false,
  remote_display_supported: false,
  window_activation_supported: true,
  runnable_platforms: ["macos"],
  ip_protection_level: "browser_args_only",
};

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
  if (!Element.prototype.scrollIntoView) {
    Element.prototype.scrollIntoView = () => undefined;
  }
  if (!HTMLElement.prototype.hasPointerCapture) {
    HTMLElement.prototype.hasPointerCapture = () => false;
  }
  if (!HTMLElement.prototype.setPointerCapture) {
    HTMLElement.prototype.setPointerCapture = () => undefined;
  }
  if (!HTMLElement.prototype.releasePointerCapture) {
    HTMLElement.prototype.releasePointerCapture = () => undefined;
  }
  if (!window.DOMRect) {
    vi.stubGlobal(
      "DOMRect",
      class {
        constructor(
          public x = 0,
          public y = 0,
          public width = 0,
          public height = 0,
        ) {}
        top = 0;
        left = 0;
        right = 0;
        bottom = 0;
        toJSON() {
          return {};
        }
      },
    );
  }
});

function profile(overrides: Partial<ProfileResponse> = {}): ProfileResponse {
  return {
    id: "p1",
    name: "Alpha",
    display_number: 1,
    fingerprint_seed: 101,
    group_id: null,
    proxy_id: null,
    timezone: null,
    locale: null,
    screen_width: 1440,
    screen_height: 900,
    clipboard_sync: true,
    color_scheme: "light",
    fingerprint_platform: "macos",
    font_set_id: null,
    allow_extensions: false,
    extension_ids: [],
    set_google_default: true,
    capture_preview: true,
    disable_idle_sleep: false,
    restore_session: true,
    mute_audio: false,
    notes: null,
    user_data_dir: "/data/p1",
    sort_order: 0,
    current_config_version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function runtime(profileId: string, observed: "running" | "stopped") {
  return {
    profile_id: profileId,
    display_number: 1,
    desired_state: observed === "running" ? "running" : "stopped",
    observed_state: observed,
    runtime_instance_id: "inst-1",
    config_version: 1,
    config_pending: false,
    state_revision: 1,
    failure_count: 0,
    restart_blocked: false,
    last_exit_event_id: null,
    last_started_at: observed === "running" ? "2026-01-01T10:00:00Z" : null,
    last_stopped_at: observed === "stopped" ? "2026-01-01T09:00:00Z" : null,
    last_coordinator_error: null,
    updated_at: "2026-01-01T10:00:00Z",
  } as const;
}

function projection(rt: ReturnType<typeof runtime>) {
  return {
    desired_state: rt.desired_state,
    observed_state: rt.observed_state,
    config_version: rt.config_version,
    config_pending: rt.config_pending,
    state_revision: rt.state_revision,
    runtime_instance_id: rt.runtime_instance_id,
    failure_count: rt.failure_count,
    restart_blocked: rt.restart_blocked,
    last_started_at: rt.last_started_at,
    last_stopped_at: rt.last_stopped_at,
    preview_captured_at: null,
    last_coordinator_error: null,
    updated_at: rt.updated_at,
  };
}

function desktopStub(
  profiles: ProfileResponse[] = [profile()],
  observedById: Record<string, "running" | "stopped"> = {},
) {
  const items = profiles.map((item) => ({
    ...item,
    runtime: projection(runtime(item.id, observedById[item.id] ?? "running")),
    group_name: null,
    group_color: null,
    proxy_name: null,
  }));
  return {
    setOnUnauthorized: vi.fn(),
    setCsrfToken: vi.fn(),
    request: vi.fn(async () => []),
    auth: {
      session: vi.fn(async () => ({
        authenticated: true,
        csrf_token: "csrf",
      })),
      login: vi.fn(async () => ({ csrf_token: "csrf" })),
      logout: vi.fn(async () => undefined),
    },
    system: {
      capabilities: vi.fn(async () => DESKTOP_CAPABILITIES),
    },
    health: { check: vi.fn(async () => undefined) },
    profiles: {
      listCollection: vi.fn(async () => ({
        items,
        total: items.length,
        page: 1,
        page_size: 50,
      })),
      getRuntimeAlerts: vi.fn(async () => ({ entries: [] })),
      listCandidates: vi.fn(async () => []),
      create: vi.fn(async (data: Record<string, unknown>) => ({
        ...profile(),
        id: "p-new",
        ...data,
      })),
      get: vi.fn(async () => profile()),
      getRuntime: vi.fn(async () => runtime("p1", "running")),
      update: vi.fn(async () => profile()),
      delete: vi.fn(async () => undefined),
      duplicate: vi.fn(async () => profile()),
      reset: vi.fn(async () => profile()),
      stop: vi.fn(async () => runtime("p1", "stopped")),
      setDesiredState: vi.fn(async () => runtime("p1", "running")),
      activate: vi.fn(async (id: string) => ({
        profile_id: id,
        activated: true,
      })),
    },
    groups: {
      list: vi.fn(async () => []),
      listCandidates: vi.fn(async () => []),
      get: vi.fn(async () => ({ id: "", name: "", color: "slate" })),
      create: vi.fn(async () => ({})),
    },
    proxies: {
      list: vi.fn(async () => []),
      listCandidates: vi.fn(async () => []),
      get: vi.fn(async () => ({})),
    },
    profileBatchJobs: { get: vi.fn(async () => ({})) },
    fontSets: {
      list: vi.fn(async () => ({
        items: [],
        default_font_set_id: { windows: null, macos: null },
      })),
    },
    extensions: {
      list: vi.fn(async () => ({ items: [] })),
      getUsedBy: vi.fn(async () => ({ asset_id: "", entries: [] })),
    },
    settings: {
      get: vi.fn(async () => ({
        theme: "light" as const,
        locale: "en" as const,
        idle_sleep_enabled: true,
        idle_sleep_minutes: 15,
      })),
      update: vi.fn(async () => ({
        theme: "light" as const,
        locale: "en" as const,
        idle_sleep_enabled: true,
        idle_sleep_minutes: 15,
      })),
    },
  };
}

function wrap(
  stub: ReturnType<typeof desktopStub>,
  ui: ReactNode,
  initialEntry = "/",
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  return render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={stub as unknown as ApiClient}>
              <AuthProvider client={stub as unknown as ApiClient}>
                <MemoryRouter initialEntries={[initialEntry]}>{ui}</MemoryRouter>
              </AuthProvider>
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
    { container },
  );
}

function LocationProbe() {
  const location = useLocation();
  return <span data-testid="location-probe">{location.pathname}</span>;
}

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("cbrowser.locale", "en");
  sessionStorage.clear();
});

describe("t0349 desktop capability UI", () => {
  it("hides the remote-view navigation entry in desktop mode", async () => {
    const stub = desktopStub();
    wrap(
      stub,
      <Routes>
        <Route element={<AppLayout />}>
          <Route path="/" element={<div data-testid="child-page" />} />
        </Route>
      </Routes>,
    );
    expect(await screen.findByTestId("child-page")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByText(en.navSessions)).not.toBeInTheDocument(),
    );
    expect(screen.getByText(en.navEnvironments)).toBeInTheDocument();
  });

  it("routes /session through the real router to the environment list", async () => {
    const stub = desktopStub();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const router = createMemoryRouter(routes, {
      initialEntries: ["/session/p1"],
    });
    render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={stub as unknown as ApiClient}>
                <AuthProvider client={stub as unknown as ApiClient}>
                  <RouterProvider router={router} />
                </AuthProvider>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );
    expect(await screen.findByTestId("env-list-page")).toBeInTheDocument();
    expect(screen.queryByTestId(SESS_PAGE)).not.toBeInTheDocument();
  });

  it("activates the native window instead of navigating to /session", async () => {
    const stub = desktopStub();
    wrap(
      stub,
      <>
        <LocationProbe />
        <EnvironmentListPage />
      </>,
    );
    fireEvent.click(await screen.findByTestId("env-action-open-p1"));
    await waitFor(() => expect(stub.profiles.activate).toHaveBeenCalledWith("p1"));
    expect(screen.getByTestId("location-probe")).toHaveTextContent("/");
    expect(screen.getByTestId("location-probe")).not.toHaveTextContent("/session");
  });

  it("marks un-runnable platforms and disables their start action", () => {
    const row = {
      profile: profile({ fingerprint_platform: "windows" }),
      runtime: runtime("p1", "stopped") as unknown as never,
    };
    render(
      <I18nProvider>
        <EnvironmentTable
          rows={[row]}
          selected={new Set()}
          onToggle={() => undefined}
          onToggleAll={() => undefined}
          onAction={() => undefined}
          onApplyConfig={() => undefined}
          runnablePlatforms={["macos"]}
        />
      </I18nProvider>,
    );
    const badge = screen.getByTestId("env-platform-unrunnable-p1");
    expect(badge).toHaveTextContent("Not runnable");
    expect(badge).toHaveAttribute("title", en.desktopPlatformNotRunnableReason);
    expect(screen.getByTestId("env-action-start-p1")).toBeDisabled();
  });

  it("wires capabilities into the list: windows blocked, macOS runnable", async () => {
    const stub = desktopStub(
      [
        profile({ id: "win1", name: "Migrated", fingerprint_platform: "windows" }),
        profile({ id: "mac1", name: "Native", fingerprint_platform: "macos" }),
      ],
      { win1: "stopped", mac1: "stopped" },
    );
    wrap(stub, <EnvironmentListPage />);

    const badge = await screen.findByTestId("env-platform-unrunnable-win1");
    expect(badge).toHaveAttribute("title", en.desktopPlatformNotRunnableReason);
    expect(screen.getByTestId("env-action-start-win1")).toBeDisabled();
    expect(screen.getByTestId("env-action-start-mac1")).not.toBeDisabled();
  });

  it("locks environment creation to macOS and defaults the platform", async () => {
    const stub = desktopStub();
    wrap(stub, <ProfileCreateDialog open onOpenChange={() => undefined} />);
    await screen.findByTestId("env-new-dialog");
    expect(
      await screen.findByTestId("profile-form-platform-locked"),
    ).toHaveTextContent(en.desktopPlatformLocked);
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Desktop env" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(stub.profiles.create).toHaveBeenCalledTimes(1));
    expect(stub.profiles.create).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Desktop env",
        fingerprint_platform: "macos",
      }),
      expect.any(String),
    );
  });
});

describe("t0349 frontend log redaction", () => {
  it("masks cookies, passwords and bearer tokens", () => {
    const cleaned = redactLogText(
      "Cookie: cbrowser_session=abc123 password=hunter2 Authorization: Bearer tok-xyz",
    );
    expect(cleaned).not.toContain("abc123");
    expect(cleaned).not.toContain("hunter2");
    expect(cleaned).not.toContain("tok-xyz");
    expect(cleaned).toContain("<redacted>");
  });
});
