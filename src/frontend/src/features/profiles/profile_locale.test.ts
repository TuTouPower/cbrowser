import { describe, expect, it } from "vitest";
import {
  COMMON_TIMEZONES,
  DEFAULT_LOCALE,
  SUPPORTED_LOCALES,
  filterTimezones,
  getTimezones,
  resolveClientEffectiveTimezone,
} from "./profile_locale";

// Retired in t131: removed `localeForTimezone` and `timezoneForProxy` cases because
// language (`zh-CN` / `en-US`) is strictly decoupled from timezone/proxy and proxy
// timezone inference is owned solely by the backend (`ProxyResponse.inferred_timezone`).
describe("profile locale & timezone utilities (t053 / t131)", () => {
  it("supports exactly zh-CN and en-US, defaulting to en-US", () => {
    expect(SUPPORTED_LOCALES).toEqual(["zh-CN", "en-US"]);
    expect(DEFAULT_LOCALE).toBe("en-US");
  });

  it("lists all IANA timezones with the common ones pinned first", () => {
    const zones = getTimezones();
    expect(zones.length).toBeGreaterThan(400);
    expect(zones).toContain("Asia/Shanghai");
    expect(zones).toContain("America/New_York");
    expect(zones).toContain("Europe/London");
    expect(zones.slice(0, COMMON_TIMEZONES.length)).toEqual([
      ...COMMON_TIMEZONES,
    ]);
  });

  it("filters by substring and keeps common zones first", () => {
    const matches = filterTimezones("shang");
    expect(matches).toContain("Asia/Shanghai");
    expect(matches).not.toContain("Europe/London");
    expect(matches[0]).toBe("Asia/Shanghai");

    const all = filterTimezones("");
    expect(all.length).toBeGreaterThan(400);
    expect(filterTimezones("europe/lond")).toEqual(["Europe/London"]);
  });

  it("resolves effective timezone from manual, backend proxy inferred_timezone, or host fallback (t131)", () => {
    expect(
      resolveClientEffectiveTimezone({
        timezone: "Europe/Paris",
        proxy: { inferred_timezone: "Asia/Tokyo" },
      }),
    ).toEqual({ effectiveTimezone: "Europe/Paris", timezoneSource: "manual" });

    expect(
      resolveClientEffectiveTimezone({
        timezone: null,
        proxy: { inferred_timezone: "Asia/Tokyo" },
      }),
    ).toEqual({ effectiveTimezone: "Asia/Tokyo", timezoneSource: "proxy" });

    expect(
      resolveClientEffectiveTimezone({
        timezone: null,
        proxy: { inferred_timezone: null },
        serverEffectiveTimezone: "America/Chicago",
        serverTimezoneSource: "proxy",
      }),
    ).toEqual({ effectiveTimezone: "America/Chicago", timezoneSource: "proxy" });

    expect(
      resolveClientEffectiveTimezone({
        timezone: null,
        proxy: null,
        serverEffectiveTimezone: "Asia/Shanghai",
        serverTimezoneSource: "host",
      }),
    ).toEqual({ effectiveTimezone: "Asia/Shanghai", timezoneSource: "host" });
  });
});
