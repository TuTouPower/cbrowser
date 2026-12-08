import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider, en } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type { RuntimeCapabilitiesResponse } from "../../shared/api/types";
import { SettingsDialog } from "../settings/SettingsDialog";

vi.mock("../auth/useAuth", () => ({
  useAuth: () => ({ logout: vi.fn(async () => undefined) }),
}));

const DESKTOP: RuntimeCapabilitiesResponse = {
  runtime_mode: "desktop",
  container_mode: false,
  remote_display_supported: false,
  window_activation_supported: true,
  runnable_platforms: ["macos"],
  ip_protection_level: "browser_args_only",
};

function stub(level: string = DESKTOP.ip_protection_level) {
  const capabilities = { ...DESKTOP, ip_protection_level: level };
  return {
    system: { capabilities: vi.fn(async () => capabilities) },
    health: { check: vi.fn(async () => undefined) },
    fontSets: {
      list: vi.fn(async () => ({
        items: [],
        default_font_set_id: { windows: null, macos: null },
      })),
    },
    extensions: { list: vi.fn(async () => ({ items: [] })) },
  };
}

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("cbrowser.locale", "en");
});

function renderSettings(client: ReturnType<typeof stub>) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={client as unknown as ApiClient}>
              <MemoryRouter>
                <SettingsDialog open onOpenChange={() => undefined} />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

describe("t0349 desktop settings", () => {
  it("states the browser-arguments-only IP protection level and the local-only note", async () => {
    renderSettings(stub());
    const badge = await screen.findByTestId("settings-ip-protection");
    expect(badge).toHaveTextContent(en.ipProtectionBrowserArgsOnly);
    expect(screen.getByText(en.desktopNetworkNote)).toBeInTheDocument();
    expect(screen.queryByText(en.networkDeployTimeNote)).not.toBeInTheDocument();
  });

  it("renders the capability-provided IP protection level instead of a constant", async () => {
    renderSettings(stub("container_netns"));
    const badge = await screen.findByTestId("settings-ip-protection");
    expect(badge).toHaveTextContent(en.ipProtectionContainerNetns);
    expect(badge).not.toHaveTextContent(en.ipProtectionBrowserArgsOnly);
  });
});
