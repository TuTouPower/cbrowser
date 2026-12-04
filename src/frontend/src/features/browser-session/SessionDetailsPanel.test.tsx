import { beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider, en, zh } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import type { ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ArtifactResponse } from "../../shared/api/types";
import type {
  FontSetInfo,
  GroupResponse,
  ProfileResponse,
  ProfileRuntimeResponse,
  ProxyResponse,
} from "../../shared/api/types";
import {
  SessionDetailsPanel,
  type SessionDetailsPanelProps,
} from "./SessionDetailsPanel";
import { SESS_COPY_VALUE, SESS_DETAILS_PANEL, SESS_DETAILS_TOGGLE } from "./session_keys";

const artifact: ArtifactResponse = {
  id: "a1",
  profile_id: "p1",
  name: "report.csv",
  size: 2048,
  kind: "upload",
  state: "ready",
  content_type: "text/csv",
  sha256: "0".repeat(64),
  container_path: "/exchange/uploads/a1/report.csv",
  created_at: "2026-01-01T00:00:00Z",
};

function makeStubClient() {
  return {
    artifacts: {
      list: vi.fn(async () => [artifact]),
      upload: vi.fn(async (_profileId: string, file: File) => ({
        ...artifact,
        id: "a2",
        name: file.name,
        size: file.size,
      })),
      delete: vi.fn(async () => undefined),
      downloadUrl: vi.fn(
        (profileId: string, artifactId: string) =>
          `/api/v1/profiles/${profileId}/artifacts/${artifactId}`,
      ),
    },
  } as unknown as ApiClient & {
    artifacts: {
      list: ReturnType<typeof vi.fn>;
      upload: ReturnType<typeof vi.fn>;
      delete: ReturnType<typeof vi.fn>;
      downloadUrl: ReturnType<typeof vi.fn>;
    };
  };
}

let stub: ReturnType<typeof makeStubClient>;

function profile(overrides: Partial<ProfileResponse> = {}): ProfileResponse {
  return {
    id: "p1",
    name: "Alpha",
    display_number: 1,
    fingerprint_seed: 101,
    group_id: "g1",
    proxy_id: "px1",
    timezone: null,
    locale: null,
    screen_width: 1920,
    screen_height: 1080,
    include_cjk_fonts: false,
    geoip: true,
    clipboard_sync: true,
    color_scheme: "light",
    fingerprint_platform: "windows",
    font_set_id: "fs-1",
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

function runtime(
  overrides: Partial<ProfileRuntimeResponse> = {},
): ProfileRuntimeResponse {
  return {
    profile_id: "p1",
    display_number: 1,
    desired_state: "running",
    observed_state: "running",
    runtime_instance_id: "inst-1",
    config_version: 1,
    config_pending: false,
    state_revision: 1,
    failure_count: 0,
    restart_blocked: false,
    last_exit_event_id: null,
    last_started_at: "2026-01-01T10:00:00Z",
    last_coordinator_error: null,
    browser_product: "Chrome 131",
    browser_user_agent: "Mozilla/5.0 Test",
    font_set_id: "fs-1",
    missing_fonts: [],
    transport: {
      profile_id: "p1",
      browser_state: "running",
      stream_state: "running",
      transport_state: "ready",
      gateway_endpoint: "gateway.local:8080",
    },
    updated_at: "2026-01-01T10:00:00Z",
    ...overrides,
  };
}

function group(overrides: Partial<GroupResponse> = {}): GroupResponse {
  return {
    id: "g1",
    name: "Work",
    color: "blue",
    sort_order: 0,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function proxy(overrides: Partial<ProxyResponse> = {}): ProxyResponse {
  const { proxy_url, observation_status, ...rest } = overrides;
  return {
    id: "px1",
    name: "US Proxy",
    scheme: "socks5",
    host: "1.2.3.4",
    port: 1080,
    username: null,
    has_password: false,
    credential_revision: 1,
    proxy_url: proxy_url ?? "socks5://1.2.3.4:1080",
    country_code: "US",
    observation_status: observation_status ?? "ok",
    region_label: "California",
    notes: null,
    used_by_count: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...rest,
  };
}

function fontSet(overrides: Partial<FontSetInfo> = {}): FontSetInfo {
  return {
    platform: "windows",
    set_id: "fs-1",
    integrity: { ok: true, file_count: 3 },
    file_count: 3,
    used_by_count: 1,
    state: "verified",
    revision: 1,
    verified_at: "2026-11-18T00:00:00+00:00",
    audited_at: null,
    ...overrides,
  };
}

function makeClipboard() {
  const writeText = vi.fn(async (_value: string) => undefined);
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
  return writeText;
}

function renderPanel(overrides: Partial<SessionDetailsPanelProps> = {}) {
  const props: SessionDetailsPanelProps = {
    profile: profile(),
    runtime: runtime(),
    groups: [group()],
    proxies: [proxy()],
    fontSets: [fontSet()],
    open: true,
    onApplyConfig: vi.fn(),
    ...overrides,
  };
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={stub}>
              <SessionDetailsPanel {...props} />
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
  return { ...view, props };
}

function copyable(view: ReturnType<typeof renderPanel>, key: string): HTMLElement {
  return view.container.querySelector(`[data-copy-key="${key}"]`) as HTMLElement;
}

let clipboardWriteText: ReturnType<typeof makeClipboard>;

beforeEach(() => {
  localStorage.clear();
  Object.defineProperty(window, "isSecureContext", { configurable: true, value: true });
  clipboardWriteText = makeClipboard();
  stub = makeStubClient();
});

describe("SessionDetailsPanel", () => {
  it("renders all four sections with localized values and without exposing raw internal IDs", () => {
    renderPanel();
    const panel = screen.getByTestId(SESS_DETAILS_PANEL);
    expect(panel.textContent).toContain(en.navEnvironments);
    expect(panel.textContent).toContain(en.envColNetwork);
    expect(panel.textContent).toContain(en.envColFingerprint);
    expect(panel.textContent).toContain(en.automationRuntimeState);

    expect(panel.textContent).toContain("Alpha");
    expect(panel.textContent).toContain("Work");
    expect(panel.textContent).toContain("US Proxy");
    expect(panel.textContent).toContain("1.2.3.4:1080");
    expect(panel.textContent).toContain("US");
    expect(panel.textContent).toContain("gateway.local:8080");
    expect(panel.textContent).toContain("Windows");
    expect(panel.textContent).toContain(en.fontSetWindowsCore);
    expect(panel.textContent).toContain(en.fontSetIntegrityOk);
    expect(panel.textContent).toContain("Chrome 131");
    expect(panel.textContent).toContain("Mozilla/5.0 Test");
    expect(panel.textContent).toContain(en.transportStateReady);
    expect(panel.textContent).not.toContain("ready");
    expect(panel.textContent).not.toContain("inst-1");
  });

  it.each([
    [null, "undefined"],
    ["half_open", "half_open"],
  ] as const)(
    "transport 原始值 %s 时详情 transport_state 回落本地化 unknown（AC-004）",
    (rawState, leakedRaw) => {
      renderPanel({
        runtime: runtime({
          transport:
            rawState === null
              ? null
              : {
                  profile_id: "p1",
                  browser_state: "running",
                  stream_state: "running",
                  transport_state: rawState as never,
                },
        }),
      });
      const panel = screen.getByTestId(SESS_DETAILS_PANEL);
      expect(panel.textContent).toContain(en.transportStateUnknown);
      expect(panel.textContent).not.toContain(leakedRaw);
    },
  );

  it("renders nothing at all when closed (AC-001)", () => {
    renderPanel({ open: false });
    expect(screen.queryByTestId(SESS_DETAILS_PANEL)).toBeNull();
    expect(screen.queryAllByTestId(SESS_COPY_VALUE)).toHaveLength(0);
  });

  it("carries no internal title or second toggle (AC-001)", () => {
    renderPanel({ open: true });
    expect(screen.queryByTestId(SESS_DETAILS_TOGGLE)).toBeNull();
    expect(screen.queryByText(en.sessDetails)).toBeNull();
  });

  it("shows detecting region while the proxy observation is pending", () => {
    renderPanel({
      proxies: [
        proxy({ observation_status: "pending", country_code: null }),
      ],
    });
    const panel = screen.getByTestId(SESS_DETAILS_PANEL);
    expect(panel.textContent).toContain(en.proxyCountryProbing);
    expect(panel.textContent).not.toContain(en.proxyCountryUnknown);
  });

  it("renders the shared file management in the expanded sidebar (AC-001)", async () => {
    renderPanel();
    const panel = screen.getByTestId(SESS_DETAILS_PANEL);
    expect(panel.textContent).toContain(en.profileFiles);
    expect(screen.getByTestId("profile-files-tab")).toBeInTheDocument();
    expect(await screen.findByTestId("artifact-item")).toHaveTextContent("report.csv");
    expect(screen.getByTestId("files-layout-list")).toBeInTheDocument();
    expect(screen.getByTestId("files-layout-card")).toBeInTheDocument();
    expect(screen.getByTestId("artifact-upload")).toBeInTheDocument();
  });

  it("binds file management to the current session profile (AC-002)", async () => {
    renderPanel({ profile: profile({ id: "p2" }) });
    await screen.findByTestId("artifact-item");
    expect(stub.artifacts.list).toHaveBeenCalledWith("p2");
    expect(screen.getByTestId("artifact-download")).toHaveAttribute(
      "href",
      "/api/v1/profiles/p2/artifacts/a1",
    );
  });

  it("renders no file management while the sidebar is closed (AC-003)", () => {
    renderPanel({ open: false });
    expect(screen.queryByTestId("profile-files-tab")).toBeNull();
  });

  it("uses localized file labels in both locales (AC-004)", async () => {
    const enView = renderPanel();
    expect((await enView.findByTestId("profile-files-tab")).textContent).toContain(
      en.profileFiles,
    );
    enView.unmount();

    localStorage.setItem("cbrowser.locale", "zh");
    const zhView = renderPanel();
    expect((await zhView.findByTestId("profile-files-tab")).textContent).toContain(
      zh.profileFiles,
    );
  });

  it("copies the displayed value on a single click with no standalone copy button", async () => {
    const view = renderPanel();
    const buttons = screen.getAllByTestId(SESS_COPY_VALUE);
    expect(buttons.length).toBeGreaterThan(0);
    for (const button of buttons) expect(button.textContent).not.toBe(en.sessCopy);

    fireEvent.click(copyable(view, "profile.name"));
    await waitFor(() => expect(clipboardWriteText).toHaveBeenCalledWith("Alpha"));
  });

  it("shows transient feedback in place while keeping the value in the DOM", async () => {
    const view = renderPanel();
    const nameValue = copyable(view, "profile.name");
    fireEvent.click(nameValue);

    expect(await screen.findByText(en.sessCopied)).toBeInTheDocument();
    expect(nameValue.textContent).toContain("Alpha");
    await waitFor(() => expect(screen.queryByText(en.sessCopied)).toBeNull(), {
      timeout: 2500,
    });
  });

  it("copies missing fonts by clicking the text rather than a button", async () => {
    const view = renderPanel({
      runtime: runtime({ missing_fonts: ["Noto Sans CJK SC"] }),
    });
    fireEvent.click(copyable(view, "missing_fonts"));
    await waitFor(() =>
      expect(clipboardWriteText).toHaveBeenCalledWith("Noto Sans CJK SC"),
    );
  });

  it("silently disables click-to-copy and renders plain static values without warning banners in non-secure LAN HTTP context (t126 AC-004)", () => {
    Object.defineProperty(window, "isSecureContext", {
      configurable: true,
      value: false,
    });
    const view = renderPanel();
    expect(screen.getByTestId(SESS_DETAILS_PANEL)).toHaveTextContent("Alpha");
    expect(screen.getByTestId(SESS_DETAILS_PANEL)).toHaveTextContent("1.2.3.4:1080");
    expect(screen.queryAllByTestId(SESS_COPY_VALUE)).toHaveLength(0);
    expect(view.container.querySelector("[data-copy-key]")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(screen.getByText("Alpha"));
    expect(clipboardWriteText).not.toHaveBeenCalled();
  });
});
