import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppLayout } from "./AppLayout";
import { I18nProvider } from "../i18n";
import { ThemeProvider } from "../theme";
import { ToastProvider } from "../shared/ui";
import { ApiClientContext } from "../shared/api/client_context";
import { profileKeys } from "../features/profiles/useProfilesQuery";
import type { ApiClient } from "../shared/api/client";
import type { ProfileResponse, ProfileRuntimeResponse } from "../shared/api/types";

vi.mock("../features/auth/useAuth", () => ({
  useAuth: () => ({ logout: vi.fn(async () => undefined) }),
}));

const PROFILES: ProfileResponse[] = [
  { id: "p1", name: "Alpha" } as ProfileResponse,
  { id: "p2", name: "Beta" } as ProfileResponse,
];

function runtimeFor(id: string, observed = "stopped", error: string | null = null) {
  return {
    profile_id: id,
    display_number: 1,
    desired_state: observed,
    observed_state: observed,
    runtime_instance_id: null,
    config_version: 1,
    config_pending: false,
    state_revision: 1,
    failure_count: 0,
    restart_blocked: false,
    last_exit_event_id: null,
    last_coordinator_error: error,
    updated_at: "2026-01-01T00:00:00Z",
  } as ProfileRuntimeResponse;
}

function alertFor(id: string, error: string) {
  return { profile_id: id, last_coordinator_error: error };
}

function installMatchMedia(narrow: boolean) {
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      get matches() {
        if (query === "(max-width: 1023px)") return narrow;
        return false;
      },
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
    })),
  });
}

function renderShell() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const client = {
    profiles: {
      list: vi.fn(async () => PROFILES),
      getRuntime: vi.fn(async (id: string) => runtimeFor(id)),
      // t098: the shell banner reads the compact alerts model, never
      // per-profile runtime endpoints.
      getRuntimeAlerts: vi.fn(async () => ({ entries: [] })),
      update: vi.fn(async () => PROFILES[0]),
    },
    health: { check: vi.fn(async () => undefined) },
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
        theme: "dark",
        locale: "zh",
        idle_sleep_enabled: true,
        idle_sleep_minutes: 15,
      })),
      update: vi.fn(async () => ({
        theme: "dark",
        locale: "zh",
        idle_sleep_enabled: true,
        idle_sleep_minutes: 15,
      })),
    },
  } as unknown as ApiClient;
  const view = render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={client}>
              <MemoryRouter initialEntries={["/"]}>
                <AppLayout />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
  return { ...view, queryClient, client };
}

describe("AppLayout shell contract (t036+)", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    installMatchMedia(false);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("restores collapsed and width from localStorage on mount and expands via brand icon when collapsed", async () => {
    localStorage.setItem("cbrowser.sidebar.collapsed", "1");
    localStorage.setItem("cbrowser.sidebar.width", "300");
    const view = renderShell();
    const sidebar = await view.findByTestId("sidebar");
    expect(sidebar.parentElement).toHaveStyle({ width: "72px" });
    expect(view.queryByTestId("sidebar-collapse-btn")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Expand sidebar" }));
    await waitFor(() =>
      expect(sidebar.parentElement).toHaveStyle({ width: "300px" }),
    );
    expect(localStorage.getItem("cbrowser.sidebar.collapsed")).toBe("0");
    expect(view.getByTestId("sidebar-collapse-btn")).toBeInTheDocument();
  });

  it("renders the brand icon as a theme-aware brand-ink mask", async () => {
    const view = renderShell();
    await view.findByTestId("sidebar");
    const icon = view.getByTestId("sidebar-brand-icon");
    expect(icon).toHaveClass("brand-icon-mask", "bg-brand-ink");
    expect(icon).toHaveAttribute("aria-hidden", "true");
    expect(icon.tagName).toBe("SPAN");
  });

  it("clamps resize to 200-360px, persists width, and resets on double click", async () => {
    const view = renderShell();
    const handle = await view.findByTestId("sidebar-resize-handle");
    fireEvent.pointerDown(handle, { clientX: 100 });
    fireEvent.pointerMove(window, { clientX: 5000 });
    fireEvent.pointerUp(window);
    await waitFor(() =>
      expect(localStorage.getItem("cbrowser.sidebar.width")).toBe("360"),
    );

    fireEvent.pointerDown(handle, { clientX: 100 });
    fireEvent.pointerMove(window, { clientX: -5000 });
    fireEvent.pointerUp(window);
    await waitFor(() =>
      expect(localStorage.getItem("cbrowser.sidebar.width")).toBe("200"),
    );

    fireEvent.doubleClick(handle);
    await waitFor(() =>
      expect(localStorage.getItem("cbrowser.sidebar.width")).toBe("232"),
    );
  });

  it("uses a drawer on narrow layouts", async () => {
    installMatchMedia(true);
    const view = renderShell();
    const open = await view.findByRole("button", { name: "Open navigation" });
    expect(view.queryByTestId("sidebar")).not.toBeInTheDocument();
    fireEvent.click(open);
    expect(await view.findByTestId("sidebar-drawer")).toBeInTheDocument();
    fireEvent.click(view.getByRole("button", { name: "Close navigation" }));
    await waitFor(() =>
      expect(view.queryByTestId("sidebar-drawer")).not.toBeInTheDocument(),
    );
  });

  it("surfaces the authoritative runtime failure banner and clears it with the alert", async () => {
    const view = renderShell();
    await waitFor(() =>
      expect(view.client.profiles.getRuntimeAlerts).toHaveBeenCalledTimes(1),
    );

    // t098: the banner reads the compact alerts cache, which the SSE
    // sync invalidates whenever a profile's runtime error changes.
    // t118 AC-008: the alert carries the runtime row's authoritative
    // start-failure message, not a transport/coordinator error.
    act(() => {
      view.queryClient.setQueryData(profileKeys.runtimeAlerts(), {
        entries: [alertFor("p1", "Runtime start failed; retry required")],
      });
    });
    const banner = await view.findByTestId("runtime-error");
    expect(banner).toHaveAttribute("role", "alert");
    expect(banner).toHaveTextContent("Runtime start failed; retry required");
    expect(banner).not.toHaveTextContent("coordination");

    // New intent or convergence settles the runtime error upstream; the
    // alerts model drops the entry and the banner disappears.
    act(() => {
      view.queryClient.setQueryData(profileKeys.runtimeAlerts(), { entries: [] });
    });
    await waitFor(() =>
      expect(view.queryByTestId("runtime-error")).not.toBeInTheDocument(),
    );
  });

  it("renders a convergence timeout with its own authoritative label", async () => {
    const view = renderShell();
    await waitFor(() =>
      expect(view.client.profiles.getRuntimeAlerts).toHaveBeenCalledTimes(1),
    );

    act(() => {
      view.queryClient.setQueryData(profileKeys.runtimeAlerts(), {
        entries: [alertFor("p1", "Runtime convergence deadline exceeded")],
      });
    });
    const banner = await view.findByTestId("runtime-error");
    expect(banner).toHaveTextContent("Runtime convergence timed out");
    expect(banner).not.toHaveTextContent("Runtime start failed");
  });

  it("opens the settings wide dialog from the sidebar footer without navigating", async () => {
    const view = renderShell();
    const trigger = await view.findByTestId("sidebar-settings-link");
    expect(trigger.tagName).toBe("BUTTON");
    expect(trigger).not.toHaveAttribute("href");
    expect(view.queryByTestId("settings-dialog")).not.toBeInTheDocument();
    fireEvent.click(trigger);
    expect(await view.findByTestId("settings-dialog")).toBeInTheDocument();
  });
});
