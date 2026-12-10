import { beforeAll, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider, en } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type { ImportBindingResponse } from "../../shared/api/types";
import { ProfileImportBindingSection } from "./ProfileImportBindingSection";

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

function binding(): ImportBindingResponse {
  return {
    profile_id: "p1",
    browser: "chrome",
    profile_identifier: "Default",
    source_platform: "windows",
    chrome_version: "158.0.8127.108",
    last_imported_at: "2026-12-09T05:00:00+08:00",
    type_counts: {
      cookies: { imported: 3, skipped: 1, failed: 0 },
      indexed_db: { imported: 1, skipped: 0, failed: 1 },
    },
    created_at: "2026-12-09T05:00:00+08:00",
    updated_at: "2026-12-09T05:00:00+08:00",
  };
}

function makeStub(initial: ImportBindingResponse | null) {
  let current = initial;
  const getBinding = vi.fn(async () => current);
  const deleteBinding = vi.fn(async () => {
    current = null;
    return { profile_id: "p1", unbound: true };
  });
  const stub = {
    chromeImport: { getBinding, deleteBinding },
    system: {
      capabilities: vi.fn(async () => ({
        runtime_mode: "container",
        container_mode: true,
        remote_display_supported: true,
        window_activation_supported: false,
        runnable_platforms: ["windows", "macos"],
        ip_protection_level: "container_netns",
        import_port: 56662,
      })),
    },
  } as unknown as ApiClient;
  return { stub, getBinding, deleteBinding };
}

function renderSection(stub: ApiClient, platform = "macos") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={stub}>
              <ProfileImportBindingSection
                profileId="p1"
                platform={platform}
              />
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

describe("ProfileImportBindingSection", () => {
  it("renders the import source, per-type counts and cross-platform risk", async () => {
    const { stub } = makeStub(binding());
    renderSection(stub);

    expect(await screen.findByTestId("profile-import-binding-source")).toHaveTextContent(
      "chrome",
    );
    expect(screen.getByTestId("profile-import-binding-source")).toHaveTextContent(
      "Default",
    );
    expect(screen.getByTestId("profile-import-binding-source")).toHaveTextContent(
      "158.0.8127.108",
    );
    const counts = screen.getByTestId("profile-import-binding-counts");
    expect(counts).toHaveTextContent(en.importTypeCookies);
    expect(counts).toHaveTextContent("imported 3 · skipped 1 · failed 0");
    expect(counts).toHaveTextContent("imported 1 · skipped 0 · failed 1");
    expect(
      screen.getByTestId("profile-import-binding-platform-warning"),
    ).toHaveTextContent(
      en.importBindingPlatformMismatch
        .replace("{source}", "windows")
        .replace("{target}", "macos"),
    );
    expect(
      screen.getByTestId("profile-import-binding-egress-warning"),
    ).toHaveTextContent(en.importBindingEgressWarning);
    expect(
      screen.getByTitle("2026-12-09T05:00:00+08:00"),
    ).toBeInTheDocument();
    expect(screen.getByText(en.importBindingConflictHint)).toBeInTheDocument();
    // t0368: Chrome 重新导入入口仅桌面 APP 显示，容器模式隐藏（桩为 container）。
    expect(screen.queryByTestId("profile-import-binding-reimport")).toBeNull();
  });

  it("does not warn about the platform when source and target agree", async () => {
    const { stub } = makeStub(binding());
    renderSection(stub, "windows");
    await screen.findByTestId("profile-import-binding-source");
    expect(
      screen.queryByTestId("profile-import-binding-platform-warning"),
    ).not.toBeInTheDocument();
  });

  it("unbinds after explicit confirmation and keeps the environment", async () => {
    const { stub, deleteBinding, getBinding } = makeStub(binding());
    renderSection(stub);
    await screen.findByTestId("profile-import-binding-source");

    fireEvent.click(screen.getByTestId("profile-import-binding-unbind"));
    expect(
      screen.getByTestId("profile-import-binding-unbind-confirm-panel"),
    ).toHaveTextContent(en.importBindingUnbindConfirm);
    fireEvent.click(
      screen.getByTestId("profile-import-binding-unbind-confirm"),
    );

    await waitFor(() => expect(deleteBinding).toHaveBeenCalledWith("p1"));
    expect(
      await screen.findByTestId("profile-import-binding-empty"),
    ).toHaveTextContent(en.importBindingNone);
    expect(getBinding).toHaveBeenCalled();
  });

  it("renders the unbound state when no source is linked", async () => {
    const { stub } = makeStub(null);
    renderSection(stub);
    expect(
      await screen.findByTestId("profile-import-binding-empty"),
    ).toHaveTextContent(en.importBindingNone);
    expect(
      screen.queryByTestId("profile-import-binding-source"),
    ).not.toBeInTheDocument();
  });
});
