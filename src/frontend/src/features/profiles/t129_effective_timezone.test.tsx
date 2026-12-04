import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { I18nProvider, zh } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { DEFAULT_PROFILE_CREATE_VALUES } from "../../shared/api/types";
import type {
  ProfileCreateRequest,
  ProfileResponse,
  ProxyResponse,
} from "../../shared/api/types";
import { ProfileNetworkSection } from "./ProfileNetworkSection";
import {
  EnvironmentTable,
  formatEffectiveTimezoneLabel,
  type EnvironmentRow,
} from "./EnvironmentTable";
import { EnvironmentCard } from "./EnvironmentCard";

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

function makeProxy(overrides: Partial<ProxyResponse> = {}): ProxyResponse {
  return {
    id: "px-jp",
    name: "Tokyo-Line",
    scheme: "socks5",
    host: "198.51.100.20",
    port: 1080,
    username: null,
    has_password: false,
    credential_revision: 1,
    proxy_url: "socks5://198.51.100.20:1080",
    country_code: "JP",
    country_name: "Japan",
    city: "Tokyo",
    egress_ip: "203.0.113.20",
    observation_status: "ok",
    latency_ms: 32,
    observation_error_code: null,
    observed_at: "2026-12-01T00:00:00Z",
    region_label: "JP",
    notes: null,
    used_by_count: 1,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

function makeProfile(overrides: Record<string, unknown> = {}): ProfileResponse {
  return {
    id: "prf-1",
    display_number: 1,
    name: "Direct-188",
    fingerprint_seed: 123456,
    group_id: null,
    proxy_id: null,
    timezone: null,
    locale: "en-US",
    screen_width: 1920,
    screen_height: 1080,
    geoip: true,
    clipboard_sync: true,
    color_scheme: "light",
    fingerprint_platform: "windows",
    font_set_id: "default_windows",
    include_cjk_fonts: false,
    allow_extensions: false,
    extension_ids: [],
    set_google_default: true,
    capture_preview: true,
    disable_idle_sleep: false,
    restore_session: true,
    mute_audio: false,
    notes: null,
    user_data_dir: "/data/prf-1",
    sort_order: 0,
    current_config_version: 1,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  } as ProfileResponse;
}

function NetworkHarness({
  proxies = [],
  initialTimezone = null,
  initialProxyId = null,
  effectiveTimezone,
  timezoneSource,
}: {
  proxies?: ProxyResponse[];
  initialTimezone?: string | null;
  initialProxyId?: string | null;
  effectiveTimezone?: string;
  timezoneSource?: "manual" | "proxy" | "host";
}) {
  const [values, setValues] = useState<ProfileCreateRequest>({
    ...DEFAULT_PROFILE_CREATE_VALUES,
    name: "Env",
    timezone: initialTimezone,
    proxy_id: initialProxyId,
  });
  return (
    <I18nProvider>
      <ThemeProvider>
        <ProfileNetworkSection
          values={values}
          setValues={setValues}
          proxies={proxies}
          effectiveTimezone={effectiveTimezone}
          timezoneSource={timezoneSource}
        />
        <output data-testid="raw-timezone-state">
          {values.timezone === null ? "__NULL__" : values.timezone}
        </output>
      </ThemeProvider>
    </I18nProvider>
  );
}

describe("t129 effective timezone preview, locale decoupling, and list display", () => {
  beforeEach(() => {
    localStorage.setItem("cbrowser.locale", "zh");
  });

  it("switching browser locale does NOT overwrite auto timezone (null) into a manual string and previews effective timezone", async () => {
    render(
      <NetworkHarness
        effectiveTimezone="Asia/Shanghai"
        timezoneSource="host"
      />,
    );

    expect(screen.getByTestId("raw-timezone-state")).toHaveTextContent("__NULL__");
    expect(screen.getByTestId("profile-form-effective-timezone")).toHaveTextContent(
      "Asia/Shanghai",
    );

    const localeTrigger = within(
      screen.getByTestId("profile-form-locale"),
    ).getByRole("combobox");
    fireEvent.click(localeTrigger);
    fireEvent.click(await screen.findByRole("option", { name: /中文/ }));

    // AC-003: timezone remains null (auto), NOT mutated to manual "Asia/Shanghai"
    expect(screen.getByTestId("raw-timezone-state")).toHaveTextContent("__NULL__");
    expect(screen.getByTestId("profile-form-timezone")).toHaveValue("");
    expect(screen.getByTestId("profile-form-effective-timezone")).toHaveTextContent(
      "Asia/Shanghai",
    );
  });

  it("renders effective_timezone for auto-timezone profiles in EnvironmentTable and EnvironmentCard instead of leaving blank", () => {
    const autoRow: EnvironmentRow = {
      profile: makeProfile({
        id: "prf-auto",
        name: "188",
        timezone: null,
        effective_timezone: "Asia/Shanghai",
        timezone_source: "host",
      }),
    };
    const manualRow: EnvironmentRow = {
      profile: makeProfile({
        id: "prf-manual",
        name: "173",
        timezone: "America/New_York",
        effective_timezone: "America/New_York",
        timezone_source: "manual",
      }),
    };

    render(
      <I18nProvider>
        <ThemeProvider>
          <EnvironmentTable
            rows={[autoRow, manualRow]}
            selected={new Set()}
            onToggle={() => undefined}
            onToggleAll={() => undefined}
            onAction={() => undefined}
            onApplyConfig={() => undefined}
          />
          <EnvironmentCard
            row={autoRow}
            selected={false}
            onToggle={() => undefined}
            onAction={() => undefined}
            onApplyConfig={() => undefined}
          />
        </ThemeProvider>
      </I18nProvider>,
    );

    expect(
      formatEffectiveTimezoneLabel(autoRow.profile, (k) => zh[k]),
    ).toBe("Asia/Shanghai (自动)");
    expect(
      formatEffectiveTimezoneLabel(manualRow.profile, (k) => zh[k]),
    ).toBe("America/New_York");

    const tableAuto = screen.getByTestId("env-row-prf-auto");
    expect(tableAuto).toHaveTextContent("Asia/Shanghai");
    expect(tableAuto).toHaveTextContent("自动");

    const tableManual = screen.getByTestId("env-row-prf-manual");
    expect(tableManual).toHaveTextContent("America/New_York");
    expect(tableManual).not.toHaveTextContent("自动");

    const cardAuto = screen.getByTestId("env-card-prf-auto");
    expect(cardAuto).toHaveTextContent("Asia/Shanghai");
  });

  it("previews proxy-derived effective timezone when proxy is selected with auto timezone", () => {
    const bareProxy = makeProxy({
      id: "px-jp-auto",
      country_code: "JP",
      region_label: "JP",
    });
    render(
      <NetworkHarness
        proxies={[bareProxy]}
        initialProxyId="px-jp-auto"
        initialTimezone={null}
      />,
    );

    const preview = screen.getByTestId("profile-form-effective-timezone");
    expect(preview).toHaveTextContent("Asia/Tokyo");
  });
});
