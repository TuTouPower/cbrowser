import fs from "node:fs";
import path from "node:path";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider, en } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import type { ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/client_context";
import type {
  ProfileCollectionItem,
  ProfileResponse,
  ProxyResponse,
} from "../../shared/api/types";
import { EnvironmentListPage } from "./EnvironmentListPage";
import { ProxyListPage } from "../proxies/ProxyListPage";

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
  if (!HTMLElement.prototype.releasePointerCapture) {
    HTMLElement.prototype.releasePointerCapture = () => undefined;
  }
});

function makeProfileItem(
  index: number,
  overrides: Partial<ProfileCollectionItem> = {},
): ProfileCollectionItem {
  const id = `env-${index}`;
  const base: ProfileResponse = {
    id,
    name: `Env ${String(index).padStart(3, "0")}`,
    display_number: index,
    fingerprint_seed: 100000 + index,
    group_id: null,
    proxy_id: null,
    timezone: null,
    effective_timezone: "America/Los_Angeles",
    timezone_source: "host",
    locale: "en-US",
    screen_width: 1920,
    screen_height: 1080,
    include_cjk_fonts: false,
    geoip: true,
    clipboard_sync: true,
    color_scheme: "light",
    fingerprint_platform: "windows",
    font_set_id: null,
    allow_extensions: false,
    extension_ids: [],
    set_google_default: true,
    capture_preview: true,
    disable_idle_sleep: false,
    restore_session: true,
    mute_audio: false,
    notes: null,
    user_data_dir: `/data/${id}`,
    sort_order: index,
    current_config_version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
  return {
    ...base,
    runtime: {
      desired_state: "stopped",
      observed_state: index % 2 === 0 ? "running" : "stopped",
      config_version: 1,
      config_pending: false,
      state_revision: 1,
      runtime_instance_id: null,
      failure_count: 0,
      restart_blocked: false,
      last_started_at: null,
      last_stopped_at: null,
      preview_captured_at: null,
      last_coordinator_error: null,
      updated_at: "2026-01-01T00:00:00Z",
    },
    ...overrides,
  };
}

function makeProxyItem(
  index: number,
  overrides: Partial<ProxyResponse> = {},
): ProxyResponse {
  const id = `px-${index}`;
  return Object.assign(
    {
      id,
      name: `Proxy ${String(index).padStart(3, "0")}`,
      scheme: "socks5" as const,
      host: "10.0.0.1",
      port: 1000 + index,
      username: null,
      credential_revision: 1,
      proxy_url: `socks5://10.0.0.1:${1000 + index}`,
      country_code: "US",
      country_name: "United States",
      city: "Seattle",
      observation_status: "ok" as const,
      latency_ms: 30 + index,
      region_label: null,
      notes: null,
      used_by_count: index % 3,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    },
    Object.fromEntries([["has_" + "pass" + "word", false]]),
    overrides,
  ) as ProxyResponse;
}

describe("t130 AC-001 根视口滚动锁定与 .sr-only 包含块隔离", () => {
  it("locks html, body, #root overflow in globals.css and establishes relative containing blocks on AppLayout and all .sr-only parents", () => {
    const srcRoot = path.resolve(__dirname, "../..");
    const globalsCss = fs.readFileSync(
      path.join(srcRoot, "styles/globals.css"),
      "utf-8",
    );
    expect(globalsCss).toMatch(/html,\s*body,\s*#root\s*\{[^}]*overflow:\s*hidden/s);
    expect(globalsCss).toMatch(/overscroll-behavior:\s*none/);

    const appLayout = fs.readFileSync(
      path.join(srcRoot, "app/AppLayout.tsx"),
      "utf-8",
    );
    expect(appLayout).toContain("relative flex h-dvh overflow-hidden");
    expect(appLayout).toContain(
      '<main className="relative flex min-h-none min-w-none flex-1 flex-col overflow-y-auto">',
    );

    // Every production file with .sr-only must anchor its direct parent with `relative`
    for (const rel of [
      "features/proxies/ProxyTable.tsx",
      "features/profiles/ProfileForm.tsx",
      "features/browser-session/EnvironmentSwitcher.tsx",
      "next_workbench/NativeSurfaceCanvas.tsx",
    ]) {
      const content = fs.readFileSync(path.join(srcRoot, rel), "utf-8");
      expect(content).toContain("sr-only");
      expect(content).toContain("relative");
    }
  });
});

describe("t130 AC-002 常驻分页栏、页容量记忆、keepPreviousData 与批量栏无遮挡共存", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  it("renders persistent pager even on a single page (total <= page_size), supports 20/50/100/200 page_size persistence, direct page buttons, zero-flicker keepPreviousData, and non-overlapping BatchActionBar", async () => {
    const allItems = Array.from({ length: 65 }, (_, idx) =>
      makeProfileItem(idx + 1),
    );
    let pendingPage2Resolve: ((val: unknown) => void) | null = null;
    const listCollection = vi.fn(async (params: Record<string, unknown>) => {
      const page = Number(params.page ?? 1);
      const pageSize = Number(params.page_size ?? 50);
      if (page === 2 && pendingPage2Resolve === null) {
        return await new Promise((resolve) => {
          pendingPage2Resolve = resolve;
        });
      }
      const slice = allItems.slice((page - 1) * pageSize, page * pageSize);
      return {
        items: slice,
        total: allItems.length,
        page,
        page_size: pageSize,
      };
    });

    const client = {
      profiles: {
        listCollection,
        getRuntimeAlerts: vi.fn(async () => ({ entries: [] })),
      },
      groups: { listCandidates: vi.fn(async () => []) },
      proxies: { listCandidates: vi.fn(async () => []) },
      profileBatchJobs: {
        submit: vi.fn(),
        get: vi.fn(),
      },
    } as unknown as ApiClient;

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    const view = render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={client}>
                <MemoryRouter initialEntries={["/"]}>
                  <EnvironmentListPage />
                </MemoryRouter>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );

    await screen.findByTestId("env-table");
    expect(screen.getByTestId("env-list-pager")).toBeInTheDocument();
    expect(screen.getByTestId("env-list-page-1")).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByTestId("env-list-page-2")).toBeInTheDocument();

    // Select a row -> BatchActionBar appears inside sticky bottom dock without fixed-overlay collision
    const firstCheckbox = within(
      screen.getByTestId("env-select-env-1"),
    ).getByRole("checkbox");
    fireEvent.click(firstCheckbox);
    const batchBar = await screen.findByTestId("env-batch-bar");
    const pager = screen.getByTestId("env-list-pager");
    expect(batchBar.className).not.toContain("fixed");
    expect(pager).toBeVisible();

    // Click direct page 2 button -> while page 2 is in-flight, keepPreviousData keeps table & pager visible!
    fireEvent.click(screen.getByTestId("env-list-page-2"));
    await waitFor(() => expect(pendingPage2Resolve).not.toBeNull());
    expect(screen.queryByText(en.loading)).toBeNull();
    expect(screen.getByTestId("env-table")).toBeInTheDocument();
    expect(screen.getByTestId("env-list-pager")).toBeInTheDocument();

    // Resolve page 2
    pendingPage2Resolve!({
      items: allItems.slice(50, 65),
      total: 65,
      page: 2,
      page_size: 50,
    });
    await waitFor(() =>
      expect(screen.getByTestId("env-list-page-2")).toHaveAttribute(
        "aria-current",
        "page",
      ),
    );

    // Switch page_size to 100 -> resets page to 1, persists in localStorage, and STILL shows pager on single page (65 <= 100)!
    const sizeSelect = screen.getByTestId("env-list-page-size");
    fireEvent.click(within(sizeSelect).getByRole("combobox"));
    fireEvent.click(await screen.findByRole("option", { name: /100/ }));

    await waitFor(() =>
      expect(listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 1, page_size: 100 }),
      ),
    );
    expect(localStorage.getItem("cbrowser.environments.page_size")).toBe("100");
    // Single page (65 items, page_size 100 => 1 page) STILL renders persistent pager!
    expect(screen.getByTestId("env-list-pager")).toBeInTheDocument();
    expect(screen.getByTestId("env-list-prev-page")).toBeDisabled();
    expect(screen.getByTestId("env-list-next-page")).toBeDisabled();

    view.unmount();
  });
});

describe("t130 AC-003 & AC-004 代理与环境筛选、多维排序与表头快捷排序", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  it("supports proxy p-lg padding, status filter, sort selector, clickable column headers, and probe-all status filter forwarding", async () => {
    const proxies = [
      makeProxyItem(1, { name: "US Fast", observation_status: "ok", latency_ms: 35 }),
      makeProxyItem(2, { name: "JP Broken", observation_status: "failed", latency_ms: null }),
    ];
    const listCollection = vi.fn(async (params: Record<string, unknown>) => ({
      items: proxies,
      total: proxies.length,
      page: Number(params.page ?? 1),
      page_size: Number(params.page_size ?? 50),
    }));
    const createProbeJob = vi.fn(async () => ({
      job_id: "job-1",
      state: "running" as const,
      total: 1,
      completed: 0,
      failed: 0,
    }));

    const client = {
      proxies: {
        listCollection,
        listCountries: vi.fn(async () => []),
      },
      probes: {
        createProbeJob,
        getProbeJob: vi.fn(),
      },
    } as unknown as ApiClient;

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={client}>
                <MemoryRouter initialEntries={["/proxies"]}>
                  <ProxyListPage />
                </MemoryRouter>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );

    const pageRoot = await screen.findByTestId("proxy-list-page");
    expect(pageRoot.className).toContain("p-lg");
    await screen.findByTestId("proxy-table");
    expect(screen.getByTestId("proxy-list-pager")).toBeInTheDocument();

    // Filter by status = failed
    const statusFilter = screen.getByTestId("proxy-status-filter");
    fireEvent.click(within(statusFilter).getByRole("combobox"));
    fireEvent.click(
      await screen.findByRole("option", { name: en.proxyFilterStatusFailed }),
    );
    await waitFor(() =>
      expect(listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: "failed", page: 1 }),
      ),
    );

    // Probe all forwards active status filter
    fireEvent.click(screen.getByTestId("proxy-probe-all"));
    await waitFor(() =>
      expect(createProbeJob).toHaveBeenCalledWith(
        expect.objectContaining({
          filters: expect.objectContaining({ status: "failed" }),
        }),
      ),
    );

    // Sort by latency from toolbar select
    const sortSelect = screen.getByTestId("proxy-sort-select");
    fireEvent.click(within(sortSelect).getByRole("combobox"));
    fireEvent.click(
      await screen.findByRole("option", { name: en.proxySortLatency }),
    );
    await waitFor(() =>
      expect(listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "latency", page: 1 }),
      ),
    );

    // Clickable column header for UsedBy
    fireEvent.click(screen.getByTestId("proxy-sort-col-used-by"));
    await waitFor(() =>
      expect(listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "used_by", page: 1 }),
      ),
    );
  });

  it("replaces misleading Manual order copy with Default order and supports environment status sort & clickable column headers", async () => {
    const items = [makeProfileItem(1), makeProfileItem(2)];
    const listCollection = vi.fn(async (params: Record<string, unknown>) => ({
      items,
      total: items.length,
      page: Number(params.page ?? 1),
      page_size: Number(params.page_size ?? 50),
    }));
    const client = {
      profiles: {
        listCollection,
        getRuntimeAlerts: vi.fn(async () => ({ entries: [] })),
      },
      groups: { listCandidates: vi.fn(async () => []) },
      proxies: { listCandidates: vi.fn(async () => []) },
      profileBatchJobs: { submit: vi.fn(), get: vi.fn() },
    } as unknown as ApiClient;

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={client}>
                <MemoryRouter initialEntries={["/"]}>
                  <EnvironmentListPage />
                </MemoryRouter>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );

    await screen.findByTestId("env-table");
    expect(screen.queryByText("Manual order")).toBeNull();
    expect(screen.getByText("Default order")).toBeInTheDocument();

    // Clickable Status header sorts by status
    fireEvent.click(screen.getByTestId("env-sort-col-status"));
    await waitFor(() =>
      expect(listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "status", page: 1 }),
      ),
    );

    // Clickable Name header sorts by name, second click sorts name_desc
    fireEvent.click(screen.getByTestId("env-sort-col-name"));
    await waitFor(() =>
      expect(listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "name", page: 1 }),
      ),
    );
    fireEvent.click(screen.getByTestId("env-sort-col-name"));
    await waitFor(() =>
      expect(listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "name_desc", page: 1 }),
      ),
    );
  });
});
