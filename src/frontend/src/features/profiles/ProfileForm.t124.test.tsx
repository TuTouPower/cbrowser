import { beforeAll, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider, en, zh } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type {
  ProfileCreateRequest,
  ProfileResponse,
  ProfileUpdateRequest,
  ProxyResponse,
} from "../../shared/api/types";
import { ProfileForm } from "./ProfileForm";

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
  if (typeof Element.prototype.hasPointerCapture !== "function") {
    Element.prototype.hasPointerCapture = () => false;
    Element.prototype.releasePointerCapture = () => undefined;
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

function proxy(): ProxyResponse {
  return {
    id: "px1",
    name: "Proxy A",
    scheme: "http",
    host: "proxy.example",
    port: 8080,
    username: null,
    has_password: false,
    credential_revision: 1,
    proxy_url: "http://proxy.example:8080",
    country_code: "US",
    observation_status: "ok",
    region_label: null,
    notes: null,
    used_by_count: 0,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function profile(overrides: Partial<ProfileResponse> = {}): ProfileResponse {
  return {
    id: "p1",
    name: "Original",
    display_number: 1,
    fingerprint_seed: 101,
    group_id: null,
    proxy_id: null,
    timezone: null,
    locale: null,
    screen_width: 1920,
    screen_height: 1080,
    geoip: true,
    clipboard_sync: true,
    color_scheme: "light",
    include_cjk_fonts: false,
    fingerprint_platform: "windows",
    font_set_id: null,
    allow_extensions: false,
    extension_ids: [],
    set_google_default: true,
    capture_preview: true,
    restore_session: true,
    mute_audio: false,
    disable_idle_sleep: false,
    notes: null,
    user_data_dir: "/data/p1",
    sort_order: 0,
    current_config_version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeStub(proxies: ProxyResponse[] = []) {
  return {
    groups: { list: vi.fn(async () => []) },
    proxies: { list: vi.fn(async () => proxies) },
    fontSets: {
      list: vi.fn(async () => ({ items: [], default_font_set_id: {} })),
    },
    extensions: {
      list: vi.fn(async () => ({ items: [] })),
      upload: vi.fn(),
    },
  } as unknown as ApiClient;
}

function renderForm(opts: {
  mode: "create" | "edit";
  initial?: ProfileResponse;
  onSubmit?: (
    values: ProfileCreateRequest | ProfileUpdateRequest,
  ) => Promise<void>;
  stub: ApiClient;
}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={opts.stub}>
              <MemoryRouter>
                <ProfileForm
                  mode={opts.mode}
                  initial={opts.initial}
                  onSubmit={opts.onSubmit ?? (async () => undefined)}
                />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

describe("ProfileForm UX & alignment (t124 AC-001..AC-003)", () => {
  it("syncs include_cjk_fonts in edit mode diffs when switching locale en-US <-> zh-CN (AC-001)", async () => {
    const onEditSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    renderForm({
      mode: "edit",
      initial: profile({
        locale: "en-US",
        timezone: "America/New_York",
        include_cjk_fonts: false,
      }),
      stub: makeStub(),
      onSubmit: onEditSubmit,
    });
    await screen.findByTestId("profile-form-name");
    expect(screen.queryByTestId("profile-form-include-cjk")).not.toBeInTheDocument();

    fireEvent.click(
      within(screen.getByTestId("profile-form-locale")).getByRole("combobox"),
    );
    fireEvent.click(
      await screen.findByRole("option", { name: en.formLocaleChinese }),
    );
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onEditSubmit).toHaveBeenCalledTimes(1));
    expect(onEditSubmit).toHaveBeenLastCalledWith({
      locale: "zh-CN",
      include_cjk_fonts: true,
    });
  });

  it("removes the unused geoip checkbox and supports proxy-timezone follow vs manual IANA override in en and zh (AC-002/AC-003)", async () => {
    const usProxy: ProxyResponse = {
      ...proxy(),
      id: "px-us",
      name: "US West Node",
      country_code: "US",
      region_label: "Los Angeles",
    };
    const unprobedProxy: ProxyResponse = {
      ...proxy(),
      id: "px-unknown",
      name: "Unprobed Relay",
      country_code: null,
      observation_status: "unknown",
      region_label: null,
    };
    const onSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    const { unmount } = renderForm({
      mode: "create",
      stub: makeStub([usProxy, unprobedProxy]),
      onSubmit,
    });
    await screen.findByTestId("profile-form-name");

    expect(screen.queryByRole("checkbox", { name: en.formGeoip })).not.toBeInTheDocument();
    expect(screen.queryByTestId("profile-form-timezone-follow-proxy")).not.toBeInTheDocument();

    fireEvent.click(
      within(screen.getByTestId("profile-form-proxy")).getByRole("combobox"),
    );
    fireEvent.click(await screen.findByRole("option", { name: "US West Node" }));

    const followToggle = within(
      screen.getByTestId("profile-form-timezone-follow-proxy"),
    ).getByRole("checkbox");
    expect(followToggle).toBeChecked();
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue(
      "America/Los_Angeles",
    );

    fireEvent.click(followToggle);
    expect(followToggle).not.toBeChecked();
    const tzInput = screen.getByTestId("profile-form-timezone");
    fireEvent.focus(tzInput);
    fireEvent.change(tzInput, { target: { value: "Europe/Berlin" } });
    fireEvent.keyDown(tzInput, { key: "Enter" });
    await waitFor(() => expect(tzInput).toHaveValue("Europe/Berlin"));
    expect(followToggle).not.toBeChecked();
    expect(screen.getByTestId("profile-form-reset-alignment")).toBeInTheDocument();

    fireEvent.click(followToggle);
    expect(followToggle).toBeChecked();
    expect(tzInput).toHaveValue("America/Los_Angeles");
    expect(screen.queryByTestId("profile-form-reset-alignment")).not.toBeInTheDocument();

    fireEvent.click(
      within(screen.getByTestId("profile-form-proxy")).getByRole("combobox"),
    );
    fireEvent.click(await screen.findByRole("option", { name: "Unprobed Relay" }));
    expect(
      within(screen.getByTestId("profile-form-timezone-follow-proxy")).getByRole("checkbox"),
    ).toBeChecked();
    expect(tzInput).toHaveValue("");

    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Follow Unprobed" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit).toHaveBeenLastCalledWith(
      expect.objectContaining({
        proxy_id: "px-unknown",
        timezone: null,
        locale: "en-US",
        include_cjk_fonts: false,
      }),
    );
    unmount();

    localStorage.setItem("cbrowser.locale", "zh");
    try {
      renderForm({
        mode: "edit",
        initial: profile({
          proxy_id: "px-us",
          timezone: "America/Los_Angeles",
          locale: "en-US",
          include_cjk_fonts: false,
          allow_extensions: true,
        }),
        stub: makeStub([usProxy]),
      });
      await screen.findByTestId("profile-form-name");
      expect(screen.queryByRole("checkbox", { name: zh.formGeoip })).not.toBeInTheDocument();
      expect(screen.queryByTestId("profile-form-include-cjk")).not.toBeInTheDocument();
      expect(screen.getByTestId("profile-form-timezone-follow-proxy")).toHaveTextContent(
        "跟随代理时区",
      );
      expect(screen.queryByTestId("profile-form-extensions-warning")).not.toBeInTheDocument();
      expect(screen.getByTestId("profile-form-extensions-privacy-note")).toBeInTheDocument();
    } finally {
      localStorage.removeItem("cbrowser.locale");
    }
  });
});
