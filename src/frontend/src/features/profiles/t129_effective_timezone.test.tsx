import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { render, screen } from "@testing-library/react";
import { I18nProvider, zh } from "../../i18n";
import { ThemeProvider } from "../../theme";
import type { ProfileResponse } from "../../shared/api/types";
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
});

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
    clipboard_sync: true,
    color_scheme: "light",
    fingerprint_platform: "windows",
    font_set_id: "default_windows",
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

// Retired in t131: removed the two `profile-form-effective-timezone` subtext cases
// because `ProfileNetworkSection` now displays the bound proxy's `inferred_timezone`
// directly inside `TimezoneCombobox` with zero extra subtext below the field
// (covered by `t131_identity_and_timezone_form.test.tsx`).
describe("t129 effective timezone list and card display", () => {
  beforeEach(() => {
    localStorage.setItem("cbrowser.locale", "zh");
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
});
