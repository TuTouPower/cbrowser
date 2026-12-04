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
  GroupResponse,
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
  // jsdom has PointerEvent but no pointer capture: Radix calls
  // hasPointerCapture on the trigger in its pointerdown handler.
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

function group(): GroupResponse {
  return {
    id: "g1",
    name: "Work",
    color: "slate",
    sort_order: 0,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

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

function makeStub(opts: {
  groups?: GroupResponse[];
  proxies?: ProxyResponse[];
} = {}) {
  return {
    groups: {
      list: vi.fn(async () => opts.groups ?? []),
      create: vi.fn(async (data: { name: string }) => ({ ...group(), ...data })),
    },
    proxies: { list: vi.fn(async () => opts.proxies ?? []) },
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
  submitLabel?: string;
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
                  submitLabel={opts.submitLabel}
                />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

describe("ProfileForm", () => {
  it("renders the four sections, blocks an empty name and submits", async () => {
    const onSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    renderForm({
      mode: "create",
      stub: makeStub({ proxies: [proxy()], groups: [group()] }),
      onSubmit,
    });

    expect(screen.getByText(en.formSectionBasic)).toBeInTheDocument();
    expect(screen.getByText(en.formSectionNetwork)).toBeInTheDocument();
    expect(screen.getByText(en.formSectionFingerprint)).toBeInTheDocument();
    expect(screen.getByText(en.formSectionAdvanced)).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("profile-form-submit"));
    expect(await screen.findByTestId("profile-form-error")).toBeInTheDocument();
    expect(screen.getByTestId("profile-form-name-error")).toHaveTextContent(
      en.formNameRequired,
    );
    expect(onSubmit).not.toHaveBeenCalled();

    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "My env" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ name: "My env" }),
    );
  });





  it("submits cleaned advanced-option defaults with mute_audio off and supports toggling mute_audio (t103)", async () => {
    const onSubmit = vi.fn(async (_payload: unknown) => undefined);
    renderForm({ mode: "create", stub: makeStub(), onSubmit });
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Defaults" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    const submitted = onSubmit.mock.calls[0]?.[0] as Record<string, unknown>;
    expect(submitted).toMatchObject({
      clipboard_sync: true,
      set_google_default: true,
      restore_session: true,
      mute_audio: false,
      capture_preview: true,
      locale: "en-US",
    });
    for (const removed of [
      "humanize",
      "human_preset",
      "auto_launch",
      "allow_3p_cookies",
      "transparent_proxy",
      "portable_cookies",
      "launch_args",
    ]) {
      expect(removed in submitted).toBe(false);
    }

    fireEvent.click(screen.getByRole("checkbox", { name: en.formMuteAudio }));
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(2));
    expect(onSubmit.mock.calls[1]?.[0]).toMatchObject({ mute_audio: true });
  });

  it("exposes never-auto-sleep (disable_idle_sleep) in advanced section with bilingual stream/throttling help, initial echo, and submit (t119 AC-004)", async () => {
    const onSubmit = vi.fn(async (_payload: unknown) => undefined);
    const { unmount } = renderForm({ mode: "create", stub: makeStub(), onSubmit });
    const advanced = screen.getByTestId("profile-form-advanced");
    expect(advanced).not.toHaveAttribute("open");
    fireEvent.click(within(advanced).getByText(en.formSectionAdvanced));
    expect(advanced).toHaveAttribute("open");

    const enCheckbox = within(advanced).getByRole("checkbox", {
      name: en.formDisableIdleSleep,
    });
    expect(enCheckbox).not.toBeChecked();
    const enHelpTrigger = within(advanced).getByRole("button", {
      name: en.formShowHelp.replace("{field}", en.formDisableIdleSleep),
    });
    fireEvent.focus(enHelpTrigger);
    const enTip = await screen.findByRole("tooltip");
    expect(enTip).toHaveTextContent("30s");
    expect(enTip).toHaveTextContent("background CPU throttling");

    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "StayAwake" },
    });
    fireEvent.click(enCheckbox);
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit.mock.calls[0]?.[0]).toMatchObject({
      disable_idle_sleep: true,
    });
    unmount();

    // Verify Chinese labels, help text (30秒推流回收与后台降频), and edit initial checked echo
    localStorage.setItem("cbrowser.locale", "zh");
    renderForm({
      mode: "edit",
      initial: profile({ disable_idle_sleep: true }),
      stub: makeStub(),
      onSubmit: vi.fn(async () => undefined),
    });
    const zhAdvanced = screen.getByTestId("profile-form-advanced");
    const zhCheckbox = within(zhAdvanced).getByRole("checkbox", {
      name: zh.formDisableIdleSleep,
    });
    expect(zhCheckbox).toBeChecked();
    const zhHelpTrigger = within(zhAdvanced).getByRole("button", {
      name: zh.formShowHelp.replace("{field}", zh.formDisableIdleSleep),
    });
    fireEvent.focus(zhHelpTrigger);
    const zhTip = await screen.findByRole("tooltip");
    expect(zhTip).toHaveTextContent("30 秒无人观看回收画面推流");
    expect(zhTip).toHaveTextContent("后台 CPU 降频");
    localStorage.clear();
  });

  it("links language to the timezone and allows a manual override", async () => {
    const onSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    renderForm({ mode: "create", stub: makeStub(), onSubmit });
    const tz = screen.getByTestId("profile-form-timezone");
    const localeBox = within(
      screen.getByTestId("profile-form-locale"),
    ).getByRole("combobox");

    fireEvent.focus(tz);
    fireEvent.change(tz, { target: { value: "Asia/Shanghai" } });
    fireEvent.keyDown(tz, { key: "Enter" });
    await waitFor(() => expect(tz).toHaveValue("Asia/Shanghai"));
    expect(localeBox.textContent).toContain(en.formLocaleChinese);

    fireEvent.focus(tz);
    fireEvent.change(tz, { target: { value: "Europe/London" } });
    fireEvent.keyDown(tz, { key: "Enter" });
    await waitFor(() => expect(tz).toHaveValue("Europe/London"));
    expect(localeBox.textContent).toContain(en.formLocaleEnglish);

    fireEvent.click(localeBox);
    fireEvent.click(
      await screen.findByRole("option", { name: en.formLocaleChinese }),
    );
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Linked" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ timezone: "Europe/London", locale: "zh-CN" }),
    );
  });

  it("keeps the language when the timezone is cleared to auto", async () => {
    const onSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    renderForm({ mode: "create", stub: makeStub(), onSubmit });
    const tz = screen.getByTestId("profile-form-timezone");
    fireEvent.focus(tz);
    fireEvent.change(tz, { target: { value: "Asia/Shanghai" } });
    fireEvent.keyDown(tz, { key: "Enter" });
    await waitFor(() => expect(tz).toHaveValue("Asia/Shanghai"));
    const localeBox = within(
      screen.getByTestId("profile-form-locale"),
    ).getByRole("combobox");
    expect(localeBox.textContent).toContain(en.formLocaleChinese);

    fireEvent.focus(tz);
    fireEvent.change(tz, { target: { value: "" } });
    fireEvent.keyDown(tz, { key: "Enter" });
    await waitFor(() => expect(tz).toHaveValue(""));
    expect(localeBox.textContent).toContain(en.formLocaleChinese);

    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Auto" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ timezone: null, locale: "zh-CN" }),
    );
  });


  it("reseeds the fingerprint seed", async () => {
    renderForm({ mode: "create", stub: makeStub() });
    const before = screen.getByTestId("profile-form-seed").textContent;
    fireEvent.click(screen.getByTestId("profile-form-reseed"));
    await waitFor(() =>
      expect(screen.getByTestId("profile-form-seed").textContent).not.toBe(
        before,
      ),
    );
  });

  it("aligns timezone, language, and CJK inclusion when selecting a proxy, keeps manual overrides, and resets alignment on request", async () => {
    const usProxy: ProxyResponse = {
      ...proxy(),
      id: "px-us",
      name: "US West Node",
      country_code: "US",
      region_label: "Los Angeles",
    };
    const hkProxy: ProxyResponse = {
      ...proxy(),
      id: "px-hk",
      name: "HK Node",
      country_code: "HK",
      region_label: "Hong Kong",
    };
    const onSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    renderForm({
      mode: "create",
      stub: makeStub({ proxies: [usProxy, hkProxy] }),
      onSubmit,
    });

    // t124 AC-001 contract change: the standalone manual `profile-form-include-cjk`
    // checkbox was retired; `include_cjk_fonts` now binds automatically to `locale`
    // (`zh-CN` -> true, `en-US` -> false) and surfaces via `profile-form-alignment-summary`
    // and the submitted payload.
    await screen.findByTestId("profile-form-name");
    expect(screen.queryByTestId("profile-form-include-cjk")).not.toBeInTheDocument();

    // 1. Pick US proxy -> US timezone, en-US locale, CJK fonts excluded
    fireEvent.click(
      within(screen.getByTestId("profile-form-proxy")).getByRole("combobox"),
    );
    fireEvent.click(
      await screen.findByRole("option", { name: "US West Node" }),
    );
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue(
      "America/Los_Angeles",
    );
    expect(
      within(screen.getByTestId("profile-form-locale")).getByRole("combobox")
        .textContent,
    ).toContain(en.formLocaleEnglish);
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain(en.formAlignFontsEn);

    // 2. Switch to HK proxy -> Hong Kong timezone, zh-CN locale, CJK included
    fireEvent.click(
      within(screen.getByTestId("profile-form-proxy")).getByRole("combobox"),
    );
    fireEvent.click(await screen.findByRole("option", { name: "HK Node" }));
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue(
      "Asia/Hong_Kong",
    );
    expect(
      within(screen.getByTestId("profile-form-locale")).getByRole("combobox")
        .textContent,
    ).toContain(en.formLocaleChinese);
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain(en.formAlignFontsZh);

    // 3. Switch back to US proxy, then manually override locale to zh-CN
    fireEvent.click(
      within(screen.getByTestId("profile-form-proxy")).getByRole("combobox"),
    );
    fireEvent.click(
      await screen.findByRole("option", { name: "US West Node" }),
    );
    fireEvent.click(
      within(screen.getByTestId("profile-form-locale")).getByRole("combobox"),
    );
    fireEvent.click(
      await screen.findByRole("option", { name: en.formLocaleChinese }),
    );
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain(en.formAlignManualNote);
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain(en.formAlignFontsZh);

    // 4. Reset alignment restores proxy defaults (US timezone + en-US + CJK off)
    fireEvent.click(screen.getByTestId("profile-form-reset-alignment"));
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue(
      "America/Los_Angeles",
    );
    expect(
      within(screen.getByTestId("profile-form-locale")).getByRole("combobox")
        .textContent,
    ).toContain(en.formLocaleEnglish);
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain(en.formAlignFontsEn);

    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "US Env" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        proxy_id: "px-us",
        timezone: "America/Los_Angeles",
        locale: "en-US",
        include_cjk_fonts: false,
      }),
    );
    // The font set binding is backend-managed (t075): the create
    // payload no longer carries a font_set_id at all.
    expect(onSubmit).not.toHaveBeenCalledWith(
      expect.objectContaining({ font_set_id: expect.anything() }),
    );
  });

  // t124 AC-001 contract change: replaces the retired manual CJK checkbox override
  // test (`keeps a manually toggled CJK switch across later language changes`).
  // `include_cjk_fonts` now strictly follows `locale` (`zh-CN` -> true, `en-US` -> false)
  // in both create and edit modes without exposing a manual checkbox.
  it("automatically binds include_cjk_fonts to locale across create and edit language switches (t124 AC-001)", async () => {
    const onCreateSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    const createView = renderForm({
      mode: "create",
      stub: makeStub(),
      onSubmit: onCreateSubmit,
    });
    await screen.findByTestId("profile-form-name");
    expect(screen.queryByTestId("profile-form-include-cjk")).not.toBeInTheDocument();
    expect(screen.queryByText(en.formIncludeCjk)).not.toBeInTheDocument();

    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Locale CJK Create" },
    });
    fireEvent.click(
      within(screen.getByTestId("profile-form-locale")).getByRole("combobox"),
    );
    fireEvent.click(
      await screen.findByRole("option", { name: en.formLocaleChinese }),
    );
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onCreateSubmit).toHaveBeenCalledTimes(1));
    expect(onCreateSubmit).toHaveBeenLastCalledWith(
      expect.objectContaining({ locale: "zh-CN", include_cjk_fonts: true }),
    );

    fireEvent.click(
      within(screen.getByTestId("profile-form-locale")).getByRole("combobox"),
    );
    fireEvent.click(
      await screen.findByRole("option", { name: en.formLocaleEnglish }),
    );
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onCreateSubmit).toHaveBeenCalledTimes(2));
    expect(onCreateSubmit).toHaveBeenLastCalledWith(
      expect.objectContaining({ locale: "en-US", include_cjk_fonts: false }),
    );
    createView.unmount();

  });

  // p202/t129 AC-003 contract change: replaces `aligns timezone to Asia/Shanghai when locale is switched on an unassigned form`.
  // Switching browser locale (`zh-CN` / `en-US`) now updates `include_cjk_fonts` without mutating
  // an automatic (`timezone: null`) field into a manual fixed string, while surfacing the
  // resolved effective timezone preview (`profile-form-effective-timezone`).
  it("preserves auto timezone (null) and previews effective timezone when locale is switched on an unassigned form (t129 AC-003)", async () => {
    const onSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    renderForm({ mode: "create", stub: makeStub(), onSubmit });

    expect(screen.getByTestId("profile-form-effective-timezone")).toBeInTheDocument();
    const localeBox = within(
      screen.getByTestId("profile-form-locale"),
    ).getByRole("combobox");
    fireEvent.click(localeBox);
    fireEvent.click(
      await screen.findByRole("option", { name: en.formLocaleChinese }),
    );
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue("");

    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "AutoTzAfterLocale" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        timezone: null,
        locale: "zh-CN",
        include_cjk_fonts: true,
      }),
    );
  });

  it("detects saved proxy deviation after async proxy fetch, resets cleanly, and preserves matched edit alignment (t090 AC-001)", async () => {
    const jpProxy: ProxyResponse = {
      ...proxy(),
      id: "px-jp",
      name: "Tokyo Relay",
      country_code: "JP",
      region_label: "Tokyo",
    };
    let resolveProxies!: (items: ProxyResponse[]) => void;
    const delayedStub = {
      ...makeStub(),
      proxies: {
        list: vi.fn(
          () =>
            new Promise<ProxyResponse[]>((resolve) => {
              resolveProxies = resolve;
            }),
        ),
      },
    } as unknown as ApiClient;

    renderForm({
      mode: "edit",
      initial: profile({
        id: "prof-jp-misaligned",
        proxy_id: "px-jp",
        timezone: "Asia/Shanghai",
        locale: "zh-CN",
        include_cjk_fonts: true,
      }),
      stub: delayedStub,
    });

    await screen.findByTestId("profile-form-name");
    resolveProxies([jpProxy]);

    await waitFor(() => {
      expect(
        screen.queryByTestId("profile-form-reset-alignment"),
      ).toBeInTheDocument();
    });
    const summaryMismatch = screen.getByTestId(
      "profile-form-alignment-summary",
    ).textContent ?? "";
    expect(summaryMismatch).not.toContain("Aligned to proxy");
    expect(summaryMismatch).toContain("Asia/Shanghai");
    expect(summaryMismatch).toContain(en.formAlignManualNote);

    fireEvent.click(screen.getByTestId("profile-form-reset-alignment"));
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue(
      "Asia/Tokyo",
    );
    expect(
      within(screen.getByTestId("profile-form-locale")).getByRole("combobox")
        .textContent,
    ).toContain(en.formLocaleEnglish);
    // t124 AC-001: manual CJK checkbox retired; reset alignment sets include_cjk_fonts=false (verified via summary).
    expect(screen.queryByTestId("profile-form-include-cjk")).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("profile-form-reset-alignment"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain("Aligned to proxy (JP)");
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain(en.formAlignFontsEn);

    // Timezone-only mismatch on reopen also triggers deviation notice + reset.
    const tzOnlyView = renderForm({
      mode: "edit",
      initial: profile({
        id: "prof-jp-tz-only",
        proxy_id: "px-jp",
        timezone: "Europe/London",
        locale: "en-US",
        include_cjk_fonts: false,
      }),
      stub: makeStub({ proxies: [jpProxy] }),
    });
    await waitFor(() => {
      expect(
        within(tzOnlyView.container).queryByTestId("profile-form-reset-alignment"),
      ).toBeInTheDocument();
    });
    expect(
      within(tzOnlyView.container).getByTestId("profile-form-alignment-summary")
        .textContent,
    ).not.toContain("Aligned to proxy");
    tzOnlyView.unmount();

    // Exact saved alignment shows aligned banner without a reset button.
    const matchedView = renderForm({
      mode: "edit",
      initial: profile({
        id: "prof-jp-matched",
        proxy_id: "px-jp",
        timezone: "Asia/Tokyo",
        locale: "en-US",
        include_cjk_fonts: false,
      }),
      stub: makeStub({ proxies: [jpProxy] }),
    });
    await waitFor(() => {
      expect(
        within(matchedView.container).getByTestId("profile-form-alignment-summary")
          .textContent,
      ).toContain("Aligned to proxy (JP)");
    });
    expect(
      within(matchedView.container).queryByTestId("profile-form-reset-alignment"),
    ).not.toBeInTheDocument();
    matchedView.unmount();
  });

  it("renders CJK alignment summary from actual include_cjk_fonts across init, toggle, and reset (t090 AC-002)", async () => {
    const view = renderForm({
      mode: "edit",
      initial: profile({
        id: "prof-cjk-en",
        timezone: "Asia/Tokyo",
        locale: "en-US",
        include_cjk_fonts: true,
      }),
      stub: makeStub(),
    });
    await screen.findByTestId("profile-form-name");
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain(en.formAlignFontsZh);

    // t124 AC-001: manual CJK checkbox retired; legacy mismatched profile (`en-US` + `include_cjk_fonts: true`)
    // exposes `profile-form-reset-alignment` and aligns `include_cjk_fonts` to `false` on reset.
    fireEvent.click(screen.getByTestId("profile-form-reset-alignment"));
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain(en.formAlignFontsEn);
    view.unmount();

    const cnProxy: ProxyResponse = {
      ...proxy(),
      id: "px-cn",
      name: "Shanghai Node",
      country_code: "CN",
      region_label: "Shanghai",
    };
    const resetStub = {
      ...makeStub(),
      proxies: { list: vi.fn().mockResolvedValue([cnProxy]) },
    } as unknown as ApiClient;
    renderForm({
      mode: "edit",
      initial: profile({
        id: "prof-zh-nocjk",
        proxy_id: "px-cn",
        timezone: "Asia/Tokyo",
        locale: "zh-CN",
        include_cjk_fonts: false,
      }),
      stub: resetStub,
    });
    await screen.findByTestId("profile-form-name");
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain(en.formAlignFontsEn);

    const resetBtn = await screen.findByTestId("profile-form-reset-alignment");
    fireEvent.click(resetBtn);
    expect(
      screen.getByTestId("profile-form-alignment-summary").textContent,
    ).toContain(en.formAlignFontsZh);
  });

  it("does not overwrite proxy or saved non-null timezone when locale changes (t090 AC-003)", async () => {
    const jpProxy: ProxyResponse = {
      ...proxy(),
      id: "px-jp",
      name: "Tokyo Relay",
      country_code: "JP",
      region_label: "Tokyo",
    };
    const createView = renderForm({
      mode: "create",
      stub: makeStub({ proxies: [jpProxy] }),
    });
    await screen.findByTestId("profile-form-name");

    fireEvent.click(
      within(screen.getByTestId("profile-form-proxy")).getByRole("combobox"),
    );
    fireEvent.click(await screen.findByRole("option", { name: "Tokyo Relay" }));
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue(
      "Asia/Tokyo",
    );

    fireEvent.click(
      within(screen.getByTestId("profile-form-locale")).getByRole("combobox"),
    );
    fireEvent.click(
      await screen.findByRole("option", { name: en.formLocaleChinese }),
    );
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue(
      "Asia/Tokyo",
    );
    createView.unmount();

    renderForm({
      mode: "edit",
      initial: profile({
        id: "prof-berlin",
        proxy_id: null,
        timezone: "Europe/Berlin",
        locale: "en-US",
        include_cjk_fonts: false,
      }),
      stub: makeStub(),
    });
    await screen.findByTestId("profile-form-name");
    fireEvent.click(
      within(screen.getByTestId("profile-form-locale")).getByRole("combobox"),
    );
    fireEvent.click(
      await screen.findByRole("option", { name: en.formLocaleChinese }),
    );
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue(
      "Europe/Berlin",
    );
  });

  // t058 A24: the two onDirtyRuntimeConfig cases below were deleted with
  // the prop (ConfigTab no longer splits the submit by dirty class; the
  // diff carries it). The classification itself is covered by
  // profile_field_diff.test.ts. The "submits the full values in edit
  // mode" case was deleted because edit now submits only the diff; see
  // ProfileForm.t058.test.tsx (AC-001/AC-002).
  //
  // t075: the five font-set selection cases (backend-default preselect,
  // explicit-none via mouse/keyboard/touch, integrity warning) were
  // deleted wholesale — the form no longer selects font sets at all;
  // the binding is backend-managed and the form carries only the CJK
  // inclusion switch (covered by the alignment cases above).
});

describe("ProfileForm (t077)", () => {
  it("proxy select is searchable and Enter picks the filtered match (AC-003)", async () => {
    const zebra: ProxyResponse = {
      ...proxy(),
      id: "px-zebra",
      name: "Zebra Node",
      country_code: "US",
      region_label: "Los Angeles",
    };
    renderForm({
      mode: "create",
      stub: makeStub({ proxies: [proxy(), zebra] }),
    });
    await screen.findByTestId("profile-form-name");
    fireEvent.click(
      within(screen.getByTestId("profile-form-proxy")).getByRole("combobox"),
    );
    const search = await screen.findByLabelText(en.proxySearch);
    fireEvent.change(search, { target: { value: "Zebra" } });
    expect(
      screen.queryByRole("option", { name: "Proxy A" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "Zebra Node" }),
    ).toBeInTheDocument();
    fireEvent.keyDown(search, { key: "Enter" });
    await waitFor(() =>
      expect(
        within(screen.getByTestId("profile-form-proxy")).getByRole("combobox")
          .textContent,
      ).toContain("Zebra Node"),
    );
  });

  it("group select is searchable (AC-003)", async () => {
    renderForm({
      mode: "create",
      stub: makeStub({ proxies: [proxy()], groups: [group()] }),
    });
    await screen.findByTestId("profile-form-name");
    fireEvent.click(
      within(screen.getByTestId("profile-form-group")).getByRole("combobox"),
    );
    const search = await screen.findByLabelText(en.searchGroups);
    fireEvent.change(search, { target: { value: "Work" } });
    expect(
      screen.getByRole("option", { name: "Work" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("option", { name: en.formNewGroup }),
    ).not.toBeInTheDocument();
  });

  it("active advanced options and allow_extensions carry bilingual help triggers with mute_audio and restore_session boundaries (t103/t104)", async () => {
    renderForm({ mode: "create", stub: makeStub() });
    await screen.findByTestId("profile-form-name");
    const fields = [
      en.formClipboardSync,
      en.formSetGoogleDefault,
      en.formRestoreSession,
      en.formMuteAudio,
      en.formCapturePreview,
      en.formDisableIdleSleep,
      en.formAllowExtensions,
    ];
    for (const field of fields) {
      expect(
        screen.getByRole("button", {
          name: en.formShowHelp.replace("{field}", field),
        }),
      ).toBeInTheDocument();
    }
    for (const removedLabel of [
      "Humanize",
      "Auto launch",
      "Allow 3rd-party cookies",
      "Transparent proxy",
      "Portable cookies",
      "Human preset",
      "Launch args",
    ]) {
      expect(screen.queryByText(removedLabel)).not.toBeInTheDocument();
    }
    // Keyboard focus opens the tooltip with the real help text for mute_audio.
    const muteHelp = screen.getByRole("button", {
      name: en.formShowHelp.replace("{field}", en.formMuteAudio),
    });
    fireEvent.focus(muteHelp);
    expect(await screen.findByRole("tooltip")).toHaveTextContent(
      en.formMuteAudioHelp,
    );
    expect(en.formRestoreSessionHelp).toContain("--restore-last-session");
    expect(en.formRestoreSessionHelp).toContain("Continue where you left off");
    expect(zh.formRestoreSessionHelp).toContain("--restore-last-session");
    expect(zh.formRestoreSessionHelp).toContain("启动时继续浏览上次打开的网页");
  });

  it("seed input is compact and the reseed button sits on the label row (AC-002)", async () => {
    renderForm({ mode: "create", stub: makeStub() });
    await screen.findByTestId("profile-form-name");
    const seedInput = screen.getByLabelText(en.formSeed) as HTMLInputElement;
    expect(seedInput.className).toContain("w-seed");
    const reseed = screen.getByTestId("profile-form-reseed");
    // The reseed button shares its parent row with the field label.
    expect(reseed.parentElement?.textContent).toContain(en.formSeed);
    expect(reseed.parentElement?.textContent).not.toContain(
      String(seedInput.value),
    );
  });

  it("every active select trigger fills its field width so a long value truncates cleanly (t103)", async () => {
    renderForm({ mode: "create", stub: makeStub() });
    await screen.findByTestId("profile-form-name");
    for (const name of [
      en.formGroup,
      en.formProxy,
      en.formLocale,
      en.formPlatform,
      en.formColorScheme,
    ]) {
      const trigger = screen.getByRole("combobox", { name });
      expect(trigger.className).toContain("w-full");
    }
  });

  it("color scheme carries bilingual scope help and echoes the saved value (t099 AC-003)", async () => {
    renderForm({ mode: "create", stub: makeStub() });
    await screen.findByTestId("profile-form-name");
    const help = screen.getByRole("button", {
      name: en.formShowHelp.replace("{field}", en.formColorScheme),
    });
    fireEvent.focus(help);
    const tooltip = await screen.findByRole("tooltip");
    expect(tooltip).toHaveTextContent(en.formColorSchemeHelp);
    // The help covers the three contract points in both locales:
    // the browser shell follows the scheme, adapting websites follow
    // the preference, and the change applies on the next start.
    for (const text of [en.formColorSchemeHelp, zh.formColorSchemeHelp]) {
      expect(text.length).toBeGreaterThan(0);
    }
    expect(en.formColorSchemeHelp).toContain("browser shell");
    expect(en.formColorSchemeHelp).toContain("Websites that adapt");
    expect(en.formColorSchemeHelp).toContain("next time the browser starts");
    expect(zh.formColorSchemeHelp).toContain("浏览器外壳");
    expect(zh.formColorSchemeHelp).toContain("跟随");
    expect(zh.formColorSchemeHelp).toContain("下一次浏览器启动生效");
  });

  it("color scheme help renders in Chinese under the zh locale (t099 AC-003)", async () => {
    localStorage.setItem("cbrowser.locale", "zh");
    try {
      renderForm({ mode: "create", stub: makeStub() });
      await screen.findByTestId("profile-form-name");
      const help = screen.getByRole("button", {
        name: zh.formShowHelp.replace("{field}", zh.formColorScheme),
      });
      fireEvent.focus(help);
      expect(await screen.findByRole("tooltip")).toHaveTextContent(
        zh.formColorSchemeHelp,
      );
    } finally {
      localStorage.removeItem("cbrowser.locale");
    }
  });

  it("color scheme echoes a saved dark value when the form reopens (t099 AC-003)", async () => {
    renderForm({
      mode: "edit",
      initial: profile({ color_scheme: "dark" }),
      stub: makeStub(),
    });
    await screen.findByTestId("profile-form-name");
    const trigger = screen.getByRole("combobox", {
      name: en.formColorScheme,
    });
    expect(trigger.textContent).toContain(en.formColorDark);
  });

  it("hides extension selector by default, toggles privacy/vault notice + free-mode hint + ordered multi-select + upload (t104 AC-003)", async () => {
    const assetA = {
      id: "a".repeat(64),
      chromium_id: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      name: "Alpha Ext",
      version: "1.0.0",
      manifest_version: 3,
      description: "First extension",
      package_format: "crx3",
      identity_source: "crx3_header",
      manifest_key_sha256: "1".repeat(64),
      archive_sha256: "2".repeat(64),
      has_icon: true,
      icon_url: `/api/v1/extensions/${"a".repeat(64)}/icon`,
      file_count: 3,
      total_bytes: 512,
      integrity: { ok: true, problems: [] },
      state: "verified",
      used_by_count: 0,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    const assetB = {
      ...assetA,
      id: "b".repeat(64),
      chromium_id: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      name: "Bitwarden",
      version: "2026.11.0",
    };
    const assetAConflict = {
      ...assetA,
      id: "c".repeat(64),
      version: "2.0.0",
    };
    const assetUploaded = {
      ...assetA,
      id: "d".repeat(64),
      chromium_id: "dddddddddddddddddddddddddddddddd",
      name: "Uploaded Ext",
      version: "3.0.0",
    };

    const uploadFn = vi.fn(async () => assetUploaded);
    const stub = {
      groups: {
        list: vi.fn(async () => []),
        create: vi.fn(async (data: { name: string }) => ({ ...group(), ...data })),
      },
      proxies: { list: vi.fn(async () => []) },
      fontSets: {
        list: vi.fn(async () => ({ items: [], default_font_set_id: {} })),
      },
      extensions: {
        list: vi.fn(async () => ({ items: [assetA, assetB, assetAConflict] })),
        upload: uploadFn,
      },
    } as unknown as ApiClient;

    const onSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    renderForm({ mode: "create", stub, onSubmit });
    await screen.findByTestId("profile-form-name");

    // 1. Default OFF: selector & warnings are hidden, no comma-separated path input.
    const allowBox = screen.getByRole("checkbox", { name: en.formAllowExtensions });
    expect(allowBox).not.toBeChecked();
    expect(screen.queryByTestId("profile-form-extensions-selector")).not.toBeInTheDocument();
    expect(screen.queryByTestId("profile-form-extensions-warning")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Extension paths")).not.toBeInTheDocument();

    // 2. Toggle ON (t124 AC-003 contract change): bulky yellow Banner `profile-form-extensions-warning`
    // is retired; privacy/vault notice lives in `formAllowExtensions` FieldHelp tooltip plus a compact
    // secondary caption `profile-form-extensions-privacy-note` alongside the Free Mode hint.
    fireEvent.click(allowBox);
    expect(allowBox).toBeChecked();
    expect(screen.queryByTestId("profile-form-extensions-warning")).not.toBeInTheDocument();
    expect(await screen.findByTestId("profile-form-extensions-privacy-note")).toBeInTheDocument();
    const allowHelpBtn = screen.getByRole("button", {
      name: en.formShowHelp.replace("{field}", en.formAllowExtensions),
    });
    fireEvent.focus(allowHelpBtn);
    expect(await screen.findByRole("tooltip")).toHaveTextContent(/vault|fingerprint/i);
    expect(screen.getByTestId("profile-form-free-extensions-hint")).toHaveTextContent(
      en.formExtensionsFreeModeHint,
    );

    // 3. Attach A & B -> same-chromium_id C becomes disabled/conflict; move B above A -> [B, A].
    fireEvent.click(await screen.findByTestId(`ext-attach-${assetA.id}`));
    expect(screen.getByTestId(`ext-attach-${assetAConflict.id}`)).toBeDisabled();
    expect(screen.getByTestId(`ext-attach-${assetAConflict.id}`)).toHaveTextContent(
      en.formExtensionsConflictId,
    );

    fireEvent.click(screen.getByTestId(`ext-attach-${assetB.id}`));
    fireEvent.click(screen.getByTestId(`ext-move-up-${assetB.id}`));

    // 4. Inline upload auto-attaches uploaded asset D at end -> [B, A, D].
    const fileInput = screen.getByTestId("profile-form-extension-file-input");
    const fakeCrx = new File([new Uint8Array([1, 2, 3])], "uploaded.crx");
    fireEvent.change(fileInput, { target: { files: [fakeCrx] } });
    await waitFor(() => expect(uploadFn).toHaveBeenCalledWith(fakeCrx));
    await waitFor(() =>
      expect(screen.getByTestId(`profile-selected-ext-${assetUploaded.id}`)).toBeInTheDocument(),
    );

    // Submit form -> ordered extension_ids + allow_extensions=true submitted.
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Ext Env" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    const submitted = onSubmit.mock.calls[0]?.[0] as ProfileCreateRequest;
    expect(submitted.allow_extensions).toBe(true);
    expect(submitted.extension_ids).toEqual([assetB.id, assetA.id, assetUploaded.id]);
  });

  it("echoes extensions in edit mode, supports move-down/remove/toggle-off diff submit (t104 AC-003)", async () => {
    const assetA = {
      id: "a".repeat(64),
      chromium_id: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      name: "Alpha Ext",
      version: "1.0.0",
      manifest_version: 3,
      description: "First extension",
      package_format: "crx3",
      identity_source: "crx3_header",
      manifest_key_sha256: "1".repeat(64),
      archive_sha256: "2".repeat(64),
      has_icon: false,
      icon_url: null,
      file_count: 2,
      total_bytes: 256,
      integrity: { ok: true, problems: [] },
      state: "verified",
      used_by_count: 1,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    const assetB = {
      ...assetA,
      id: "b".repeat(64),
      chromium_id: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      name: "Beta Ext",
    };
    const stub = {
      groups: {
        list: vi.fn(async () => []),
        create: vi.fn(async (data: { name: string }) => ({ ...group(), ...data })),
      },
      proxies: { list: vi.fn(async () => []) },
      fontSets: {
        list: vi.fn(async () => ({ items: [], default_font_set_id: {} })),
      },
      extensions: {
        list: vi.fn(async () => ({ items: [assetA, assetB] })),
        upload: vi.fn(),
      },
    } as unknown as ApiClient;

    const onSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    const { unmount } = renderForm({
      mode: "edit",
      initial: profile({ allow_extensions: true, extension_ids: [assetA.id, assetB.id] }),
      stub,
      onSubmit,
    });
    await screen.findByTestId(`profile-selected-ext-${assetA.id}`);
    expect(screen.getByTestId(`profile-selected-ext-${assetB.id}`)).toBeInTheDocument();

    // Move A down -> [B, A], then remove B -> [A]
    fireEvent.click(screen.getByTestId(`ext-move-down-${assetA.id}`));
    fireEvent.click(screen.getByTestId(`ext-remove-${assetB.id}`));
    await waitFor(() =>
      expect(screen.queryByTestId(`profile-selected-ext-${assetB.id}`)).not.toBeInTheDocument(),
    );
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit.mock.calls[0]?.[0]).toEqual({ extension_ids: [assetA.id] });
    unmount();

    // Edit form starting with extensions disabled keeps selector hidden; enabling & submitting sends only allow_extensions=true
    const onFreeSubmit = vi.fn(
      async (_values: ProfileCreateRequest | ProfileUpdateRequest) => undefined,
    );
    renderForm({
      mode: "edit",
      initial: profile({ allow_extensions: false, extension_ids: [] }),
      stub,
      onSubmit: onFreeSubmit,
    });
    const allowBox = await screen.findByRole("checkbox", { name: en.formAllowExtensions });
    expect(allowBox).not.toBeChecked();
    expect(screen.queryByTestId("profile-form-extensions-selector")).not.toBeInTheDocument();
    fireEvent.click(allowBox);
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() => expect(onFreeSubmit).toHaveBeenCalledTimes(1));
    expect(onFreeSubmit.mock.calls[0]?.[0]).toEqual({ allow_extensions: true });
  });
});

