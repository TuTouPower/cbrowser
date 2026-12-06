import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "../../i18n";
import type { ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ProxyResponse } from "../../shared/api/types";
import {
  isKnownRegion,
  regionDisplayName,
  regionEnglishName,
  regionFlagEmoji,
} from "../../shared/presentation";
import { RegionBadge, ToastProvider } from "../../shared/ui";
import { ThemeProvider } from "../../theme";
import { ProxyFormDialog } from "./ProxyFormDialog";
import { ProxyListPage } from "./ProxyListPage";

const testDir = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(testDir, "../../..");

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

function makeTwProxy(overrides: Partial<ProxyResponse> = {}): ProxyResponse {
  return {
    id: "prx_tw_1",
    name: "【1x】HY2|台湾HiNet家宽-01🇹🇼",
    scheme: "http",
    host: "127.0.0.1",
    port: 21168,
    username: null,
    has_password: false,
    proxy_url: "http://127.0.0.1:21168",
    country_code: "TW",
    country_name: "Taiwan",
    city: "Taipei",
    egress_ip: "1.161.57.91",
    inferred_timezone: "Asia/Taipei",
    observation_status: "ok",
    latency_ms: 82,
    observation_error_code: null,
    observed_at: "2026-12-06T00:00:00Z",
    region_label: null,
    notes: "mihomo_proxy",
    credential_revision: 1,
    used_by_count: 0,
    created_at: "2026-12-06T00:00:00Z",
    updated_at: "2026-12-06T00:00:00Z",
    ...overrides,
  };
}

function makeStubClient(allProxies: ProxyResponse[]): ApiClient {
  return {
    proxies: {
      list: vi.fn(async () => allProxies),
      listCollection: vi.fn(async (params?: Record<string, unknown>) => {
        const cc = params?.country_code as string | undefined;
        const items = cc
          ? allProxies.filter((item) => item.country_code === cc)
          : allProxies;
        return { items, total: items.length, page: 1, page_size: 50 };
      }),
      listCountries: vi.fn(async () => [
        { country_code: "TW", country_name: "Taiwan", cities: ["Taipei"] },
        { country_code: "JP", country_name: "Japan", cities: ["Tokyo"] },
      ]),
      get: vi.fn(async (id: string) => allProxies.find((p) => p.id === id) ?? allProxies[0]!),
      getUsedBy: vi.fn(async (id: string) => ({ proxy_id: id, entries: [] })),
      create: vi.fn(async () => allProxies[0]!),
      update: vi.fn(async () => allProxies[0]!),
      remove: vi.fn(async () => undefined),
    },
    probes: {
      createProbeJob: vi.fn(async () => ({ job_id: "job-1", total: 1 })),
      getProbeJob: vi.fn(async () => ({
        job_id: "job-1",
        state: "done",
        total: 1,
        completed: 1,
        failed: 0,
        processed: 1,
        created_at: "2026-12-06T00:00:00Z",
        updated_at: "2026-12-06T00:00:00Z",
        members: [],
      })),
    },
  } as unknown as ApiClient;
}

describe("t133 self-hosted country flag font & Taiwan flag presentation", () => {
  it("declares a local unicode-range @font-face for Twemoji Country Flags with zero external URLs", () => {
    const pkg = JSON.parse(
      fs.readFileSync(path.join(frontendRoot, "package.json"), "utf8"),
    ) as { dependencies?: Record<string, string> };
    expect(pkg.dependencies?.["country-flag-emoji-polyfill"]).toBe("0.1.10");

    const require = createRequire(path.join(frontendRoot, "package.json"));
    const woff2Path = require.resolve(
      "country-flag-emoji-polyfill/dist/TwemojiCountryFlags.woff2",
    );
    const bytes = fs.readFileSync(woff2Path);
    expect(bytes.byteLength).toBeGreaterThan(40_000);
    expect(bytes.subarray(0, 4).toString("ascii")).toBe("wOF2");

    const globalsCss = fs.readFileSync(
      path.join(frontendRoot, "src/styles/globals.css"),
      "utf8",
    );
    expect(globalsCss).toContain("@font-face");
    expect(globalsCss).toContain('font-family: "Twemoji Country Flags"');
    expect(globalsCss).toContain(
      'url("country-flag-emoji-polyfill/dist/TwemojiCountryFlags.woff2") format("woff2")',
    );
    expect(globalsCss).toContain("U+1F1E6-1F1FF");
    expect(globalsCss).toContain("font-display: swap");
    expect(globalsCss).toContain("CC-BY-4.0");
    // Zero external CDN URLs inside CSS url(...) declarations.
    expect(globalsCss).not.toMatch(/url\(\s*['"]?https?:/i);

    const tokensCss = fs.readFileSync(
      path.join(frontendRoot, "src/styles/design_tokens.css"),
      "utf8",
    );
    expect(tokensCss).toContain(
      '--font-ui: "Inter Variable", "Twemoji Country Flags", system-ui,',
    );
    expect(tokensCss).toContain(
      '--font-mono: "JetBrains Mono Variable", "Twemoji Country Flags", ui-monospace,',
    );
  });

  it("maps TW to Taiwan flag emoji and localized/canonical names while keeping unknown sentinels unfabricated", () => {
    expect(isKnownRegion("TW")).toBe(true);
    expect(regionFlagEmoji("TW")).toBe("🇹🇼");
    expect(regionFlagEmoji("tw")).toBe("🇹🇼");
    expect(regionEnglishName("TW")).toBe("Taiwan");
    expect(regionDisplayName("TW", "zh-CN")).toContain("台湾");

    const { unmount } = render(
      <RegionBadge code="TW" name="Taiwan" unknownLabel="未知地区" />,
    );
    expect(screen.getByText("Taiwan")).toBeInTheDocument();
    const flagImg = screen.getByRole("img", { name: "Taiwan" });
    expect(flagImg).toHaveTextContent("🇹🇼");
    // Must not use Tailwind `leading-none` (which resolves to `--spacing-none: 0px`
    // and collapses `[role="img"]` to zero height in real browsers).
    expect(flagImg).not.toHaveClass("leading-none");
    expect(flagImg).toHaveClass("inline-flex", "items-center");
    unmount();

    render(<RegionBadge code="XX" unknownLabel="未知地区" />);
    expect(screen.getByRole("img", { name: "未知地区" })).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("🇽🇽");
  });

  it("renders Taiwan flag in proxy table, card view, country filter combobox, and edit dialog", async () => {
    const twProxy = makeTwProxy();
    const jpProxy = makeTwProxy({
      id: "prx_jp_1",
      name: "日本东京节点🇯🇵",
      port: 21169,
      proxy_url: "http://127.0.0.1:21169",
      country_code: "JP",
      country_name: "Japan",
      city: "Tokyo",
      inferred_timezone: "Asia/Tokyo",
    });
    const client = makeStubClient([twProxy, jpProxy]);
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const router = createMemoryRouter(
      [{ path: "/proxies", element: <ProxyListPage /> }],
      { initialEntries: ["/proxies"] },
    );

    localStorage.setItem("cbrowser.locale", "zh");
    render(
      <QueryClientProvider client={queryClient}>
        <ApiClientContext.Provider value={client}>
          <ThemeProvider>
            <I18nProvider>
              <ToastProvider>
                <RouterProvider router={router} />
              </ToastProvider>
            </I18nProvider>
          </ThemeProvider>
        </ApiClientContext.Provider>
      </QueryClientProvider>,
    );

    await screen.findByTestId("proxy-table");
    const twRow = screen.getByTestId("proxy-row-prx_tw_1");
    expect(twRow.textContent).toContain("【1x】HY2|台湾HiNet家宽-01🇹🇼");
    expect(within(twRow).getByRole("img", { name: "Taiwan" })).toHaveTextContent(
      "🇹🇼",
    );

    // Country SearchableSelect carries "🇹🇼 Taiwan" while keeping country_code="TW" identity
    const countryCombo = within(
      screen.getByTestId("proxy-country-filter"),
    ).getByRole("combobox");
    fireEvent.click(countryCombo);
    const twOption = await screen.findByRole("option", { name: "🇹🇼 Taiwan" });
    fireEvent.click(twOption);
    await waitFor(() => {
      expect(router.state.location.search).toContain("country=TW");
      expect(screen.queryByTestId("proxy-row-prx_jp_1")).toBeNull();
    });

    // Card layout also renders Taiwan RegionBadge
    fireEvent.click(screen.getByTestId("proxy-layout-card"));
    const twCard = await screen.findByTestId("proxy-card-prx_tw_1");
    expect(within(twCard).getByRole("img", { name: "Taiwan" })).toHaveTextContent(
      "🇹🇼",
    );

    // Edit dialog renders Taiwan RegionBadge in observed location
    render(
      <QueryClientProvider client={queryClient}>
        <ApiClientContext.Provider value={client}>
          <ThemeProvider>
            <I18nProvider>
              <ToastProvider>
                <ProxyFormDialog
                  open={true}
                  onOpenChange={vi.fn()}
                  proxy={twProxy}
                />
              </ToastProvider>
            </I18nProvider>
          </ThemeProvider>
        </ApiClientContext.Provider>
      </QueryClientProvider>,
    );
    const dialog = await screen.findByTestId("proxy-form-dialog");
    expect(within(dialog).getByRole("img", { name: "Taiwan" })).toHaveTextContent(
      "🇹🇼",
    );
  });
});
