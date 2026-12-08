import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "@testing-library/jest-dom/vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { I18nProvider, en } from "../../i18n";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type { ProfileResponse, RuntimeCapabilitiesResponse } from "../../shared/api/types";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { AuthProvider } from "../auth/useAuth";
import { ProfileDetailPage } from "../profiles/ProfileDetailPage";
import { EnvironmentTable } from "../profiles/EnvironmentTable";
import { EnvironmentCard } from "../profiles/EnvironmentCard";

function stubClient(profile: ProfileResponse, caps: RuntimeCapabilitiesResponse) {
  const rt = {
    profile_id: profile.id,
    display_number: profile.display_number,
    desired_state: "stopped" as const,
    observed_state: "stopped" as const,
    runtime_instance_id: null,
    config_version: 1,
    config_pending: false,
    state_revision: 1,
    failure_count: 0,
    restart_blocked: false,
    last_exit_event_id: null,
    last_started_at: null,
    last_stopped_at: null,
    last_coordinator_error: null,
    updated_at: "2026-12-08T00:00:00Z",
  };
  return {
    setOnUnauthorized: vi.fn(),
    setCsrfToken: vi.fn(),
    request: vi.fn(async () => []),
    health: { check: vi.fn(async () => undefined) },
    auth: {
      login: vi.fn(async () => ({ csrf_token: "c" })),
      logout: vi.fn(async () => undefined),
      session: vi.fn(async () => ({ authenticated: true, csrf_token: "c" })),
    },
    system: {
      capabilities: vi.fn(async () => caps),
    },
    profiles: {
      listCollection: vi.fn(async () => ({ items: [], total: 0, page: 1, page_size: 50 })),
      getRuntimeAlerts: vi.fn(async () => ({ entries: [] })),
      listCandidates: vi.fn(async () => []),
      get: vi.fn(async () => profile),
      getRuntime: vi.fn(async () => rt),
      activate: vi.fn(async () => ({ profile_id: profile.id, activated: true })),
      setDesiredState: vi.fn(async () => rt),
      stop: vi.fn(async () => rt),
      create: vi.fn(async () => profile),
      update: vi.fn(async () => profile),
      duplicate: vi.fn(async () => profile),
      reset: vi.fn(async () => profile),
      delete: vi.fn(async () => undefined),
      listArtifacts: vi.fn(async () => []),
      listAutomationEndpoints: vi.fn(async () => []),
    },
    groups: { list: vi.fn(async () => []) },
    proxies: { list: vi.fn(async () => []) },
    fontSets: { list: vi.fn(async () => ({ items: [], default_font_set_id: { windows: null, macos: null } })) },
    extensions: { list: vi.fn(async () => ({ items: [] })), getUsedBy: vi.fn(async () => ({ asset_id: "", entries: [] })) },
    settings: { get: vi.fn(async () => ({ theme: "dark", locale: "en", idle_sleep_enabled: true, idle_sleep_minutes: 15 })) },
    restorePoints: { list: vi.fn(async () => ({ items: [] })) },
  };
}

describe("t0350 migrated windows profile detail banner", () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem("cbrowser.locale", "en");
    sessionStorage.clear();
  });

  it("shows a readable unrunnable banner on ProfileDetailPage for migrated windows profiles", async () => {
    const profile: ProfileResponse = {
      id: "win-mig-1",
      display_number: 7,
      name: "Migrated Win Profile",
      fingerprint_seed: 654321,
      group_id: null,
      proxy_id: null,
      timezone: null,
      locale: "en-US",
      screen_width: 1920,
      screen_height: 1080,
      clipboard_sync: true,
      color_scheme: "light",
      fingerprint_platform: "windows",
      font_set_id: "default_windows",
      allow_extensions: false,
      extension_ids: [],
      set_google_default: true,
      capture_preview: true,
      disable_idle_sleep: false,
      restore_session: true,
      mute_audio: false,
      notes: "kept intact",
      user_data_dir: "/data/storage/profiles/win-mig-1",
      sort_order: 0,
      current_config_version: 1,
      created_at: "2026-12-08T00:00:00Z",
      updated_at: "2026-12-08T00:00:00Z",
    };
    const caps: RuntimeCapabilitiesResponse = {
      runtime_mode: "desktop",
      container_mode: false,
      remote_display_supported: false,
      window_activation_supported: true,
      runnable_platforms: ["macos"],
      ip_protection_level: "browser_args_only",
    };

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const client = stubClient(profile, caps);
    render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={client as unknown as ApiClient}>
                <AuthProvider client={client as unknown as ApiClient}>
                  <MemoryRouter initialEntries={["/profiles/win-mig-1/config"]}>
                    <Routes>
                      <Route path="/profiles/:profileId/*" element={<ProfileDetailPage />} />
                    </Routes>
                  </MemoryRouter>
                </AuthProvider>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );

    const banner = await screen.findByTestId("profile-detail-platform-unrunnable");
    expect(banner).toHaveTextContent(en.desktopPlatformNotRunnableReason);
    expect(screen.getByTestId("profile-detail-start")).toBeDisabled();
    expect(screen.getByTestId("profile-detail-activate")).toBeDisabled();
  });

  it("does not show unrunnable banner for macOS profile in desktop mode", async () => {
    const profile: ProfileResponse = {
      id: "mac-mig-1",
      display_number: 8,
      name: "Migrated Mac Profile",
      fingerprint_seed: 246810,
      group_id: null,
      proxy_id: null,
      timezone: null,
      locale: "en-US",
      screen_width: 1920,
      screen_height: 1080,
      clipboard_sync: true,
      color_scheme: "light",
      fingerprint_platform: "macos",
      font_set_id: "default_macos",
      allow_extensions: false,
      extension_ids: [],
      set_google_default: true,
      capture_preview: true,
      disable_idle_sleep: false,
      restore_session: true,
      mute_audio: false,
      notes: null,
      user_data_dir: "/data/storage/profiles/mac-mig-1",
      sort_order: 0,
      current_config_version: 1,
      created_at: "2026-12-08T00:00:00Z",
      updated_at: "2026-12-08T00:00:00Z",
    };
    const caps: RuntimeCapabilitiesResponse = {
      runtime_mode: "desktop",
      container_mode: false,
      remote_display_supported: false,
      window_activation_supported: true,
      runnable_platforms: ["macos"],
      ip_protection_level: "browser_args_only",
    };
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const client = stubClient(profile, caps);
    render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={client as unknown as ApiClient}>
                <AuthProvider client={client as unknown as ApiClient}>
                  <MemoryRouter initialEntries={["/profiles/mac-mig-1/config"]}>
                    <Routes>
                      <Route path="/profiles/:profileId/*" element={<ProfileDetailPage />} />
                    </Routes>
                  </MemoryRouter>
                </AuthProvider>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByTestId("profile-detail-start")).not.toBeDisabled();
    expect(screen.queryByTestId("profile-detail-platform-unrunnable")).not.toBeInTheDocument();
  });

  it("honors the server-side unrunnable_on_host flag even when the platform is runnable", async () => {
    const profile: ProfileResponse = {
      id: "win-forced-1",
      display_number: 9,
      name: "Server Marked Unrunnable",
      fingerprint_seed: 111111,
      group_id: null,
      proxy_id: null,
      timezone: null,
      locale: "en-US",
      screen_width: 1920,
      screen_height: 1080,
      clipboard_sync: true,
      color_scheme: "light",
      fingerprint_platform: "windows",
      font_set_id: "default_windows",
      allow_extensions: false,
      extension_ids: [],
      set_google_default: true,
      capture_preview: true,
      disable_idle_sleep: false,
      restore_session: true,
      mute_audio: false,
      notes: null,
      user_data_dir: "/data/storage/profiles/win-forced-1",
      sort_order: 0,
      current_config_version: 1,
      created_at: "2026-12-08T00:00:00Z",
      updated_at: "2026-12-08T00:00:00Z",
      unrunnable_on_host: true,
      unrunnable_reason: "Platform 'windows' is not runnable on this host",
    };
    const caps: RuntimeCapabilitiesResponse = {
      runtime_mode: "desktop",
      container_mode: false,
      remote_display_supported: false,
      window_activation_supported: true,
      runnable_platforms: ["windows", "macos"],
      ip_protection_level: "browser_args_only",
    };

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const client = stubClient(profile, caps);
    render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={client as unknown as ApiClient}>
                <AuthProvider client={client as unknown as ApiClient}>
                  <MemoryRouter initialEntries={["/profiles/win-forced-1/config"]}>
                    <Routes>
                      <Route path="/profiles/:profileId/*" element={<ProfileDetailPage />} />
                    </Routes>
                  </MemoryRouter>
                </AuthProvider>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );

    const banner = await screen.findByTestId("profile-detail-platform-unrunnable");
    expect(banner).toHaveTextContent(en.desktopPlatformNotRunnableReason);
    expect(screen.getByTestId("profile-detail-start")).toBeDisabled();
    expect(screen.getByTestId("profile-detail-activate")).toBeDisabled();
  });

  it("shows the unrunnable badge in the environment table from unrunnable_on_host", () => {
    const profile: ProfileResponse = {
      id: "win-table-1",
      display_number: 10,
      name: "Table Unrunnable",
      fingerprint_seed: 222222,
      group_id: null,
      proxy_id: null,
      timezone: null,
      locale: "en-US",
      screen_width: 1920,
      screen_height: 1080,
      clipboard_sync: true,
      color_scheme: "light",
      fingerprint_platform: "windows",
      font_set_id: "default_windows",
      allow_extensions: false,
      extension_ids: [],
      set_google_default: true,
      capture_preview: true,
      disable_idle_sleep: false,
      restore_session: true,
      mute_audio: false,
      notes: null,
      user_data_dir: "/data/storage/profiles/win-table-1",
      sort_order: 0,
      current_config_version: 1,
      created_at: "2026-12-08T00:00:00Z",
      updated_at: "2026-12-08T00:00:00Z",
      unrunnable_on_host: true,
      unrunnable_reason: "Platform 'windows' is not runnable on this host",
    };

    render(
      <I18nProvider>
        <ThemeProvider>
          <EnvironmentTable
            rows={[{ profile }]}
            selected={new Set()}
            onToggle={vi.fn()}
            onToggleAll={vi.fn()}
            onAction={vi.fn()}
            onApplyConfig={vi.fn()}
            sort="manual"
            onSortChange={vi.fn()}
            runnablePlatforms={["windows", "macos"]}
          />
        </ThemeProvider>
      </I18nProvider>,
    );

    expect(screen.getByTestId("env-platform-unrunnable-win-table-1")).toBeInTheDocument();
  });

  it("disables card actions and shows the badge from unrunnable_on_host", () => {
    const profile: ProfileResponse = {
      id: "win-card-1",
      display_number: 11,
      name: "Card Unrunnable",
      fingerprint_seed: 333333,
      group_id: null,
      proxy_id: null,
      timezone: null,
      locale: "en-US",
      screen_width: 1920,
      screen_height: 1080,
      clipboard_sync: true,
      color_scheme: "light",
      fingerprint_platform: "windows",
      font_set_id: "default_windows",
      allow_extensions: false,
      extension_ids: [],
      set_google_default: true,
      capture_preview: true,
      disable_idle_sleep: false,
      restore_session: true,
      mute_audio: false,
      notes: null,
      user_data_dir: "/data/storage/profiles/win-card-1",
      sort_order: 0,
      current_config_version: 1,
      created_at: "2026-12-08T00:00:00Z",
      updated_at: "2026-12-08T00:00:00Z",
      unrunnable_on_host: true,
      unrunnable_reason: "Platform 'windows' is not runnable on this host",
    };

    render(
      <I18nProvider>
        <ThemeProvider>
          <EnvironmentCard
            row={{ profile }}
            selected={false}
            onToggle={vi.fn()}
            onAction={vi.fn()}
            onApplyConfig={vi.fn()}
            runnable
          />
        </ThemeProvider>
      </I18nProvider>,
    );

    expect(screen.getByTestId("env-platform-unrunnable-win-card-1")).toBeInTheDocument();
    expect(screen.getByTestId("env-action-start-win-card-1")).toBeDisabled();
  });
});
