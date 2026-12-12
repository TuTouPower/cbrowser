/**
 * t131 identity model purification & follow-proxy timezone UX tests (AC-002, AC-003, AC-004).
 *
 * Replaces retired `ProfileForm.t124.test.tsx` (deleted as a whole per AGENTS.md
 * when `include_cjk_fonts`, `geoip`, and `profile-form-alignment-summary` were
 * retired in favor of independent `locale` and direct `inferred_timezone` display).
 */

import { beforeAll, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type {
  ProfileCreateRequest,
  ProfileResponse,
  ProfileRuntimeProjection,
  ProfileUpdateRequest,
  ProxyResponse,
} from "../../shared/api/types";
import { ProfileForm } from "./ProfileForm";
import { resolveClientEffectiveTimezone } from "./profile_locale";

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
  if (!HTMLElement.prototype.hasPointerCapture) {
    HTMLElement.prototype.hasPointerCapture = () => false;
  }
  if (!HTMLElement.prototype.releasePointerCapture) {
    HTMLElement.prototype.releasePointerCapture = () => undefined;
  }
});

function makeProxy(overrides: Partial<ProxyResponse> = {}): ProxyResponse {
  return {
    id: "prx-jp",
    name: "🇯🇵 日本实验性 IEPL 专线 1",
    proxy_url: "http://127.0.0.1:21001",
    scheme: "http",
    host: "127.0.0.1",
    port: 21001,
    username: null,
    has_password: false,
    observation_status: "ok",
    latency_ms: 82,
    country_code: "JP",
    country_name: "Japan",
    city: "Tokyo",
    egress_ip: "1.1.1.1",
    inferred_timezone: "Asia/Tokyo",
    observation_error_code: null,
    observed_at: "2026-01-01T00:00:00Z",
    region_label: null,
    notes: null,
    used_by_count: 1,
    credential_revision: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeProfile(
  overrides: Partial<ProfileResponse> & { runtime?: ProfileRuntimeProjection | null } = {},
): ProfileResponse & { runtime?: ProfileRuntimeProjection | null } {
  return {
    id: "prf-176",
    name: "176",
    display_number: 95,
    fingerprint_seed: 728003,
    group_id: null,
    proxy_id: null,
    timezone: null,
    effective_timezone: "Asia/Shanghai",
    timezone_source: "host",
    locale: "zh-CN",
    screen_width: 1920,
    screen_height: 1080,
    clipboard_sync: true,
    color_scheme: "dark",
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
    user_data_dir: "/data/storage/profiles/prf-176",
    sort_order: 0,
    current_config_version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function renderWithProviders(
  ui: React.ReactElement,
  client: ApiClient,
  locale: "zh" | "en" = "zh",
) {
  window.localStorage.setItem("cbrowser.locale", locale);
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={client}>
                {ui}
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

describe("t131 profile identity purification and follow-proxy timezone UX", () => {
  it("AC-002, AC-003 & AC-004: never mutates locale when changing proxy or timezone, displays proxy inferred_timezone directly when following, omits geoip/include_cjk_fonts, and renders zero summary/effective subtext", async () => {
    const jpProxy = makeProxy({
      id: "prx-jp",
      name: "Opaque Proxy Label",
      country_code: null,
      region_label: null,
      inferred_timezone: "Asia/Tokyo",
    });
    const cnProxy = makeProxy({
      id: "prx-cn",
      name: "CN Node",
      country_code: "CN",
      inferred_timezone: "Asia/Shanghai",
    });
    const onSubmit = vi.fn(
      async (_vals: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    const client = {
      profiles: { list: vi.fn(async () => []) },
      groups: { list: vi.fn(async () => []) },
      proxies: { list: vi.fn(async () => [jpProxy, cnProxy]) },
      extensions: { list: vi.fn(async () => ({ items: [] })) },
    } as unknown as ApiClient;

    renderWithProviders(
      <ProfileForm
        mode="edit"
        initial={makeProfile({ locale: "zh-CN", proxy_id: null, timezone: null })}
        onSubmit={onSubmit}
      />,
      client,
    );

    const proxyTrigger = within(screen.getByTestId("profile-form-proxy")).getByRole("combobox");
    fireEvent.click(proxyTrigger);
    const jpOption = await screen.findByRole("option", {
      name: /Opaque Proxy Label/,
    });
    fireEvent.click(jpOption);

    const localeTrigger = within(screen.getByTestId("profile-form-locale")).getByRole("combobox");
    expect(localeTrigger).toHaveTextContent("中文");

    const followWrap = screen.getByTestId("profile-form-timezone-follow-proxy");
    const followCheckbox = within(followWrap).getByRole("checkbox");
    expect(followCheckbox).toHaveAttribute("aria-checked", "true");
    const tzInput = screen.getByTestId("profile-form-timezone") as HTMLInputElement;
    expect(tzInput.value).toBe("Asia/Tokyo");

    expect(screen.queryByTestId("profile-form-alignment-summary")).toBeNull();
    expect(screen.queryByTestId("profile-form-effective-timezone")).toBeNull();
    expect(screen.queryByText(/已按代理|已偏离代理|恢复默认对齐/)).toBeNull();

    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit).toHaveBeenLastCalledWith({
      proxy_id: "prx-jp",
    });

    fireEvent.focus(tzInput);
    fireEvent.change(tzInput, { target: { value: "Europe/London" } });
    const londonOpt = await screen.findByTestId("profile-form-timezone-option-Europe/London");
    fireEvent.mouseDown(londonOpt);
    expect(followCheckbox).toHaveAttribute("aria-checked", "false");
    expect(tzInput.value).toBe("Europe/London");
    expect(localeTrigger).toHaveTextContent("中文");

    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(2));
    expect(onSubmit).toHaveBeenLastCalledWith({
      proxy_id: "prx-jp",
      timezone: "Europe/London",
    });

    fireEvent.click(followCheckbox);
    expect(followCheckbox).toHaveAttribute("aria-checked", "true");
    expect(tzInput.value).toBe("Asia/Tokyo");
    expect(localeTrigger).toHaveTextContent("中文");

    // Re-checking follow-proxy submits only proxy_id (timezone reverted back to null)
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(3));
    expect(onSubmit).toHaveBeenLastCalledWith({
      proxy_id: "prx-jp",
    });
  }, 15000);

  it("AC-002 & AC-003: create mode keeps en-US when picking a CN proxy and never emits geoip or include_cjk_fonts", async () => {
    const cnProxy = makeProxy({
      id: "prx-cn",
      name: "Shanghai Line",
      country_code: "CN",
      inferred_timezone: "Asia/Shanghai",
    });
    const onSubmit = vi.fn(
      async (_vals: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    const client = {
      profiles: { list: vi.fn(async () => []) },
      groups: { list: vi.fn(async () => []) },
      proxies: { list: vi.fn(async () => [cnProxy]) },
      extensions: { list: vi.fn(async () => ({ items: [] })) },
    } as unknown as ApiClient;

    renderWithProviders(
      <ProfileForm mode="create" onSubmit={onSubmit} />,
      client,
      "en",
    );

    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "PureCreate" },
    });
    fireEvent.click(within(screen.getByTestId("profile-form-proxy")).getByRole("combobox"));
    fireEvent.click(await screen.findByRole("option", { name: /Shanghai Line/ }));

    const localeTrigger = within(screen.getByTestId("profile-form-locale")).getByRole("combobox");
    expect(localeTrigger).toHaveTextContent("English (en-US)");
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue("Asia/Shanghai");

    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    const payload = onSubmit.mock.calls[0]?.[0] as Record<string, unknown>;
    expect(payload.proxy_id).toBe("prx-cn");
    expect(payload.timezone).toBeNull();
    expect(payload.locale).toBe("en-US");
    expect("geoip" in payload).toBe(false);
    expect("include_cjk_fonts" in payload).toBe(false);
  });

  it("AC-004: unchecking follow-proxy materializes proxy timezone as explicit string; switching back to direct clears follow checkbox", async () => {
    const jpProxy = makeProxy({
      id: "prx-jp",
      name: "Tokyo Line",
      inferred_timezone: "Asia/Tokyo",
    });
    const onSubmit = vi.fn(
      async (_vals: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    const client = {
      profiles: { list: vi.fn(async () => []) },
      groups: { list: vi.fn(async () => []) },
      proxies: { list: vi.fn(async () => [jpProxy]) },
      extensions: { list: vi.fn(async () => ({ items: [] })) },
    } as unknown as ApiClient;

    renderWithProviders(
      <ProfileForm
        mode="edit"
        initial={makeProfile({ proxy_id: "prx-jp", timezone: null })}
        onSubmit={onSubmit}
      />,
      client,
    );

    const followWrap = await screen.findByTestId("profile-form-timezone-follow-proxy");
    const followCheckbox = within(followWrap).getByRole("checkbox");
    const localeTrigger = within(screen.getByTestId("profile-form-locale")).getByRole("combobox");
    await waitFor(() => expect(screen.getByTestId("profile-form-timezone")).toHaveValue("Asia/Tokyo"));
    expect(followCheckbox).toHaveAttribute("aria-checked", "true");
    expect(localeTrigger).toHaveTextContent("中文");

    fireEvent.click(followCheckbox);
    expect(followCheckbox).toHaveAttribute("aria-checked", "false");
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue("Asia/Tokyo");
    expect(localeTrigger).toHaveTextContent("中文");
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ timezone: "Asia/Tokyo" }));

    fireEvent.click(within(screen.getByTestId("profile-form-proxy")).getByRole("combobox"));
    fireEvent.click(await screen.findByRole("option", { name: /直连/ }));
    expect(screen.queryByTestId("profile-form-timezone-follow-proxy")).toBeNull();
  });

  it("AC-004: TimezoneCombobox displayValue clears on focus for filtering, restores on Escape or blur without selection, and commits on Enter", async () => {
    const jpProxy = makeProxy({
      id: "prx-jp",
      name: "Tokyo Line",
      inferred_timezone: "Asia/Tokyo",
    });
    const client = {
      profiles: { list: vi.fn(async () => []) },
      groups: { list: vi.fn(async () => []) },
      proxies: { list: vi.fn(async () => [jpProxy]) },
      extensions: { list: vi.fn(async () => ({ items: [] })) },
    } as unknown as ApiClient;

    renderWithProviders(
      <ProfileForm
        mode="edit"
        initial={makeProfile({ proxy_id: "prx-jp", timezone: null })}
        onSubmit={vi.fn(async () => undefined)}
      />,
      client,
    );

    const tzInput = (await screen.findByTestId(
      "profile-form-timezone",
    )) as HTMLInputElement;
    await waitFor(() => expect(tzInput.value).toBe("Asia/Tokyo"));

    fireEvent.focus(tzInput);
    expect(tzInput.value).toBe("");
    fireEvent.change(tzInput, { target: { value: "America/Chicago" } });

    fireEvent.keyDown(tzInput, { key: "Escape" });
    expect(tzInput.value).toBe("Asia/Tokyo");
    const followCheckbox = within(
      screen.getByTestId("profile-form-timezone-follow-proxy"),
    ).getByRole("checkbox");
    expect(followCheckbox).toHaveAttribute("aria-checked", "true");

    // ArrowDown after Escape reopens the full unfiltered candidate list
    fireEvent.keyDown(tzInput, { key: "ArrowDown" });
    expect(
      await screen.findByTestId("profile-form-timezone-option-Europe/London"),
    ).toBeInTheDocument();
    fireEvent.keyDown(tzInput, { key: "Escape" });

    fireEvent.focus(tzInput);
    fireEvent.change(tzInput, { target: { value: "America/New_York" } });
    fireEvent.keyDown(tzInput, { key: "Enter" });
    expect(tzInput.value).toBe("America/New_York");
    expect(followCheckbox).toHaveAttribute("aria-checked", "false");
  });

  it("AC-003 & AC-004: switching locale never mutates auto timezone (null) or manual timezone in create/edit, and re-checking follow-proxy on explicit timezone submits timezone: null", async () => {
    const jpProxy = makeProxy({ id: "prx-jp", inferred_timezone: "Asia/Tokyo" });
    const onCreate = vi.fn(
      async (_vals: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    const client = {
      profiles: { list: vi.fn(async () => []) },
      groups: { list: vi.fn(async () => []) },
      proxies: { list: vi.fn(async () => [jpProxy]) },
      extensions: { list: vi.fn(async () => ({ items: [] })) },
    } as unknown as ApiClient;

    const { unmount } = renderWithProviders(
      <ProfileForm mode="create" onSubmit={onCreate} />,
      client,
      "zh",
    );
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "DirectSwitchLocale" },
    });
    fireEvent.click(within(screen.getByTestId("profile-form-locale")).getByRole("combobox"));
    fireEvent.click(await screen.findByRole("option", { name: /中文/ }));
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onCreate).toHaveBeenCalledTimes(1));
    expect(onCreate.mock.calls[0]?.[0]).toMatchObject({
      locale: "zh-CN",
      timezone: null,
    });
    unmount();

    const onEdit = vi.fn(async () => undefined);
    renderWithProviders(
      <ProfileForm
        mode="edit"
        initial={makeProfile({
          proxy_id: "prx-jp",
          timezone: "Europe/London",
          locale: "zh-CN",
        })}
        onSubmit={onEdit}
      />,
      client,
      "zh",
    );
    const followWrap = await screen.findByTestId("profile-form-timezone-follow-proxy");
    const followCheckbox = within(followWrap).getByRole("checkbox");
    expect(followCheckbox).toHaveAttribute("aria-checked", "false");
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue("Europe/London");

    // Switching locale on manual timezone preserves Europe/London
    fireEvent.click(within(screen.getByTestId("profile-form-locale")).getByRole("combobox"));
    fireEvent.click(await screen.findByRole("option", { name: /英文/ }));
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue("Europe/London");

    // Re-checking follow-proxy restores Asia/Tokyo display and submits explicit timezone: null diff
    fireEvent.click(followCheckbox);
    await waitFor(() => expect(screen.getByTestId("profile-form-timezone")).toHaveValue("Asia/Tokyo"));
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() =>
      expect(onEdit).toHaveBeenCalledWith({
        locale: "en-US",
        timezone: null,
      }),
    );
  }, 15000);

  it("AC-004: unprobed proxy with null inferred_timezone keeps follow-proxy checked with blank input and placeholder", async () => {
    const unprobedProxy = makeProxy({
      id: "prx-unprobed",
      name: "Unprobed SOCKS5",
      observation_status: "unknown",
      country_code: null,
      egress_ip: null,
      inferred_timezone: null,
    });
    const client = {
      profiles: { list: vi.fn(async () => []) },
      groups: { list: vi.fn(async () => []) },
      proxies: { list: vi.fn(async () => [unprobedProxy]) },
      extensions: { list: vi.fn(async () => ({ items: [] })) },
    } as unknown as ApiClient;

    renderWithProviders(
      <ProfileForm
        mode="edit"
        initial={makeProfile({ proxy_id: "prx-unprobed", timezone: null })}
        onSubmit={vi.fn(async () => undefined)}
      />,
      client,
    );

    const followWrap = await screen.findByTestId("profile-form-timezone-follow-proxy");
    expect(within(followWrap).getByRole("checkbox")).toHaveAttribute(
      "aria-checked",
      "true",
    );
    const tzInput = screen.getByTestId("profile-form-timezone") as HTMLInputElement;
    expect(tzInput.value).toBe("");
    expect(tzInput.placeholder).not.toBe("");
  });

  it("AC-003: resolveClientEffectiveTimezone follows manual -> proxy.inferred_timezone -> serverEffectiveTimezone -> browser Intl fallback", () => {
    const jpProxy = makeProxy({ inferred_timezone: "Asia/Tokyo" });
    expect(
      resolveClientEffectiveTimezone({
        timezone: "Europe/Berlin",
        proxy: jpProxy,
        serverEffectiveTimezone: "Asia/Shanghai",
      }),
    ).toEqual({
      effectiveTimezone: "Europe/Berlin",
      timezoneSource: "manual",
    });

    expect(
      resolveClientEffectiveTimezone({
        timezone: null,
        proxy: jpProxy,
        serverEffectiveTimezone: "Asia/Shanghai",
      }),
    ).toEqual({
      effectiveTimezone: "Asia/Tokyo",
      timezoneSource: "proxy",
    });

    expect(
      resolveClientEffectiveTimezone({
        timezone: null,
        proxy: null,
        serverEffectiveTimezone: "America/Los_Angeles",
      }),
    ).toEqual({
      effectiveTimezone: "America/Los_Angeles",
      timezoneSource: "host",
    });
  });

  it("AC-003: resolveClientEffectiveTimezone falls back cleanly when unprobed proxy has null inferred_timezone and no server timezone", () => {
    const unprobed = makeProxy({ inferred_timezone: null });
    const resolved = resolveClientEffectiveTimezone({
      timezone: null,
      proxy: unprobed,
      serverEffectiveTimezone: null,
    });
    expect(resolved.timezoneSource).toBe("host");
    expect(resolved.effectiveTimezone.length).toBeGreaterThan(0);
  });
});
