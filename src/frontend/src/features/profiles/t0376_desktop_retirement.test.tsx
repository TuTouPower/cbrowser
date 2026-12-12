import { beforeAll, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider, en } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { ApiClientContext } from "../../shared/api/client_context";
import { ApiClient } from "../../shared/api/client";
import type {
  ProfileResponse,
  ProfileRuntimeResponse,
} from "../../shared/api/types";
import { AppLayout } from "../../app/AppLayout";
import { SettingsDialog } from "../settings/SettingsDialog";
import { ProfileCreateDialog } from "./ProfileCreateDialog";
import { ProfileDetailPage } from "./ProfileDetailPage";

vi.mock("../auth/useAuth", () => ({
  useAuth: () => ({ logout: vi.fn(async () => undefined) }),
}));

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
});

function makeProfile(platform: "windows" | "macos"): ProfileResponse {
  return {
    id: `prf_${platform}`,
    display_number: 1,
    name: `${platform} env`,
    group_id: null,
    proxy_id: null,
    timezone: null,
    locale: "en-US",
    screen_width: platform === "macos" ? 1440 : 1920,
    screen_height: platform === "macos" ? 900 : 1080,
    clipboard_sync: true,
    color_scheme: "light",
    fingerprint_seed: 123456,
    fingerprint_platform: platform,
    font_set_id: null,
    allow_extensions: false,
    extension_ids: [],
    set_google_default: true,
    capture_preview: true,
    disable_idle_sleep: false,
    restore_session: true,
    mute_audio: false,
    notes: null,
    user_data_dir: `/data/storage/profiles/prf_${platform}`,
    sort_order: 0,
    current_config_version: 1,
    created_at: "2026-12-12T00:00:00Z",
    updated_at: "2026-12-12T00:00:00Z",
  };
}

function makeRuntime(platform: "windows" | "macos"): ProfileRuntimeResponse {
  return {
    profile_id: `prf_${platform}`,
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
    updated_at: "2026-12-12T00:00:00Z",
  } as unknown as ProfileRuntimeResponse;
}

function makeStubClient(platform: "windows" | "macos" = "windows") {
  const prof = makeProfile(platform);
  const rt = makeRuntime(platform);
  const requestSpy = vi.fn();
  const stub = {
    request: requestSpy,
    health: { check: vi.fn(async () => undefined) },
    fontSets: {
      list: vi.fn(async () => ({
        items: [],
        default_font_set_id: { windows: null, macos: null },
      })),
    },
    extensions: { list: vi.fn(async () => ({ items: [] })) },
    settings: {
      get: vi.fn(async () => ({
        theme: "dark" as const,
        locale: "en" as const,
        idle_sleep_enabled: true,
        idle_sleep_minutes: 15,
      })),
      update: vi.fn(async () => ({
        theme: "dark" as const,
        locale: "en" as const,
        idle_sleep_enabled: true,
        idle_sleep_minutes: 15,
      })),
    },
    groups: { list: vi.fn(async () => []), listCandidates: vi.fn(async () => []) },
    proxies: { list: vi.fn(async () => []), listCandidates: vi.fn(async () => []) },
    profiles: {
      get: vi.fn(async () => prof),
      getRuntime: vi.fn(async () => rt),
      list: vi.fn(async () => [prof]),
      create: vi.fn(async (body: Record<string, unknown>) => ({
        ...makeProfile((body.fingerprint_platform as "windows" | "macos") ?? "windows"),
        name: String(body.name ?? "Created"),
      })),
      runtimeAlerts: vi.fn(async () => ({ items: [] })),
    },
    chromeImport: {
      getBinding: vi.fn(async () => null),
    },
  } as unknown as ApiClient;
  return { stub, requestSpy };
}

function renderWithProviders(client: ApiClient, ui: React.ReactElement, route = "/") {
  localStorage.setItem("cbrowser.locale", "en");
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={client}>
              <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

describe("t0376 container-only frontend UI (desktop retired)", () => {
  it("does not expose desktop capabilities or activate helpers on ApiClient", () => {
    const client = new ApiClient();
    expect("system" in client).toBe(false);
    expect("activate" in client.profiles).toBe(false);
  });

  it("always renders remote sessions nav link in AppLayout without querying capabilities", async () => {
    const { stub, requestSpy } = makeStubClient("windows");
    renderWithProviders(
      stub,
      <Routes>
        <Route element={<AppLayout />}>
          <Route path="/" element={<div data-testid="home-slot" />} />
        </Route>
      </Routes>,
    );
    const sessionsLabel = await screen.findByText(en.navSessions);
    expect(sessionsLabel).toBeInTheDocument();
    expect(sessionsLabel.closest("a")).toHaveAttribute("href", "/session");
    expect(requestSpy).not.toHaveBeenCalled();
  });

  it("renders SettingsDialog with container deploy-time note and no desktop LAN/IP-protection blocks", async () => {
    const { stub } = makeStubClient();
    renderWithProviders(stub, <SettingsDialog open onOpenChange={() => undefined} />);
    await waitFor(() => expect(stub.health.check).toHaveBeenCalled());
    expect(screen.getByText(en.networkDeployTimeNote)).toBeInTheDocument();
    expect(screen.queryByTestId("settings-ip-protection")).toBeNull();
    expect(screen.queryByTestId("lan-access-toggle")).toBeNull();
  });

  it("allows starting both windows and macos profiles on ProfileDetailPage with session link", async () => {
    for (const platform of ["windows", "macos"] as const) {
      const { stub } = makeStubClient(platform);
      const { unmount } = renderWithProviders(
        stub,
        <Routes>
          <Route path="/profiles/:profileId/:tab" element={<ProfileDetailPage />} />
        </Routes>,
        `/profiles/prf_${platform}/config`,
      );
      const openSession = await screen.findByTestId("profile-detail-open-session");
      expect(openSession).toHaveAttribute("href", `/session/prf_${platform}`);
      expect(screen.getByTestId("profile-detail-start")).not.toBeDisabled();
      expect(screen.queryByTestId("profile-detail-activate")).toBeNull();
      expect(screen.queryByTestId("profile-detail-platform-unrunnable")).toBeNull();
      unmount();
    }
  });

  it("does not lock fingerprint platform on ProfileCreateDialog and submits macos selection", async () => {
    const { stub } = makeStubClient();
    renderWithProviders(stub, <ProfileCreateDialog open onOpenChange={() => undefined} />);
    expect(await screen.findByTestId("env-new-dialog")).toBeInTheDocument();
    expect(screen.queryByTestId("profile-form-platform-locked")).toBeNull();

    const platformGroup = screen.getByTestId("profile-form-platform");
    const platformSelect = within(platformGroup).getByRole("combobox");
    expect(platformSelect).not.toBeDisabled();
    fireEvent.click(platformSelect);
    fireEvent.click(await screen.findByRole("option", { name: en.formPlatformMacos }));

    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Mac Container" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(stub.profiles.create).toHaveBeenCalledTimes(1));
    expect(stub.profiles.create).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Mac Container",
        fingerprint_platform: "macos",
      }),
      expect.any(String),
    );
  });
});
