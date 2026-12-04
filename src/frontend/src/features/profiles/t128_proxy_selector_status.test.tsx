import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { I18nProvider } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { DEFAULT_PROFILE_CREATE_VALUES } from "../../shared/api/types";
import type { ProfileCreateRequest, ProxyResponse } from "../../shared/api/types";
import { ProfileNetworkSection } from "./ProfileNetworkSection";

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

function makeProxy(
  id: string,
  name: string,
  overrides: Partial<ProxyResponse> = {},
): ProxyResponse {
  return {
    id,
    name,
    scheme: "http",
    host: "198.51.100.10",
    port: 8080,
    username: null,
    has_password: false,
    credential_revision: 1,
    proxy_url: "socks5://198.51.100.10:8080",
    country_code: "JP",
    country_name: "Japan",
    city: "Tokyo",
    egress_ip: "203.0.113.5",
    observation_status: "unknown",
    latency_ms: null,
    observation_error_code: null,
    observed_at: null,
    region_label: "JP",
    notes: null,
    used_by_count: 0,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

function Harness({
  proxies,
  initialProxyId = null,
}: {
  proxies: ProxyResponse[];
  initialProxyId?: string | null;
}) {
  const [values, setValues] = useState<ProfileCreateRequest>({
    ...DEFAULT_PROFILE_CREATE_VALUES,
    name: "Test Profile",
    proxy_id: initialProxyId,
  });
  return (
    <I18nProvider>
      <ThemeProvider>
        <ProfileNetworkSection
          values={values}
          setValues={setValues}
          proxies={proxies}
        />
      </ThemeProvider>
    </I18nProvider>
  );
}

describe("t128 proxy selector status, latency, and search isolation", () => {
  beforeEach(() => {
    localStorage.setItem("cbrowser.locale", "zh");
  });

  const proxies: ProxyResponse[] = [
    makeProxy("prx-ok-ms", "Tokyo-Fast", {
      observation_status: "ok",
      latency_ms: 42,
    }),
    makeProxy("prx-ok-noms", "Osaka-Ready", {
      observation_status: "ok",
      latency_ms: null,
    }),
    makeProxy("prx-fail", "Broken-Line", {
      observation_status: "failed",
      observation_error_code: "proxy_unreachable",
    }),
    makeProxy("prx-auth", "Auth-Bad", {
      observation_status: "failed",
      observation_error_code: "proxy_auth_rejected",
    }),
    makeProxy("prx-pending", "Checking-Line", {
      observation_status: "pending",
    }),
    makeProxy("prx-unknown", "Fresh-Line", {
      observation_status: "unknown",
    }),
  ];

  it("renders latency/status badges per proxy in dropdown, keeps Direct clean, and echoes status in trigger", async () => {
    render(<Harness proxies={proxies} initialProxyId="prx-ok-ms" />);

    const triggerWrapper = screen.getByTestId("profile-form-proxy");
    const trigger = within(triggerWrapper).getByRole("combobox");

    // AC-002: Selected proxy trigger shows both name and status/latency
    expect(trigger).toHaveTextContent("Tokyo-Fast");
    expect(trigger).toHaveTextContent("42ms");

    // Open dropdown
    fireEvent.click(trigger);

    const options = await screen.findAllByRole("option");
    const directOpt = options.find((el) => el.textContent?.includes("直连"));
    const fastOpt = options.find((el) => el.textContent?.includes("Tokyo-Fast"));
    const readyOpt = options.find((el) => el.textContent?.includes("Osaka-Ready"));
    const failOpt = options.find((el) => el.textContent?.includes("Broken-Line"));
    const authOpt = options.find((el) => el.textContent?.includes("Auth-Bad"));
    const pendingOpt = options.find((el) => el.textContent?.includes("Checking-Line"));
    const unknownOpt = options.find((el) => el.textContent?.includes("Fresh-Line"));

    expect(directOpt).toBeDefined();
    expect(directOpt!.textContent).toBe("直连（不使用代理）");

    expect(fastOpt).toHaveTextContent("42ms");
    expect(readyOpt).toHaveTextContent("可用");
    expect(failOpt).toHaveTextContent("代理不可达");
    expect(within(failOpt!).getByTitle("proxy_unreachable")).toBeInTheDocument();
    expect(authOpt).toHaveTextContent("代理认证失败");
    expect(within(authOpt!).getByTitle("proxy_auth_rejected")).toBeInTheDocument();
    expect(pendingOpt).toHaveTextContent("探测中");
    expect(unknownOpt).toHaveTextContent("未测速");
  });

  it("filters strictly by proxy name label and never matches status/latency text", async () => {
    render(<Harness proxies={proxies} />);

    const trigger = within(screen.getByTestId("profile-form-proxy")).getByRole("combobox");
    fireEvent.click(trigger);

    const searchInput = await screen.findByPlaceholderText("搜索代理...");

    for (const statusKeyword of ["42ms", "可用", "代理不可达", "未测速", "探测中"]) {
      fireEvent.change(searchInput, { target: { value: statusKeyword } });
      expect(screen.queryAllByRole("option")).toHaveLength(0);
      expect(screen.getByText("没有匹配的代理")).toBeInTheDocument();
    }

    fireEvent.change(searchInput, { target: { value: "Tokyo" } });
    const matched = screen.getAllByRole("option");
    expect(matched).toHaveLength(1);
    expect(matched[0]).toHaveTextContent("Tokyo-Fast");
    expect(matched[0]).toHaveTextContent("42ms");
  });
});
