/** Profile locale constants and IANA timezone candidate utilities (t131).
 *
 * Language (`zh-CN` / `en-US`) is strictly an independent user setting and
 * never mutates from proxy or timezone selection. Proxy timezone inference
 * is owned exclusively by the backend (`ProxyResponse.inferred_timezone`).
 */

export const SUPPORTED_LOCALES = ["zh-CN", "en-US"] as const;
export type SupportedLocale = (typeof SUPPORTED_LOCALES)[number];

export const DEFAULT_LOCALE: SupportedLocale = "en-US";

/** Timezones shown first in the picker, in display order. */
export const COMMON_TIMEZONES: readonly string[] = [
  "Asia/Shanghai",
  "Asia/Taipei",
  "Asia/Hong_Kong",
  "Asia/Tokyo",
  "Asia/Seoul",
  "Asia/Singapore",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "Europe/London",
  "Europe/Paris",
  "Europe/Berlin",
  "Australia/Sydney",
  "UTC",
];

let cachedTimezones: readonly string[] | null = null;

/** All IANA timezones, common ones first. Falls back to the common list
 * when `Intl.supportedValuesOf` is unavailable. */
export function getTimezones(): readonly string[] {
  if (cachedTimezones !== null) {
    return cachedTimezones;
  }
  let all: string[] = [];
  try {
    const supported = (
      Intl as unknown as {
        supportedValuesOf?: (key: string) => string[];
      }
    ).supportedValuesOf;
    if (typeof supported === "function") {
      all = supported.call(Intl, "timeZone");
    }
  } catch {
    all = [];
  }
  if (all.length === 0) {
    cachedTimezones = COMMON_TIMEZONES;
    return cachedTimezones;
  }
  const seen = new Set(all);
  for (const zone of COMMON_TIMEZONES) {
    if (!seen.has(zone)) {
      seen.add(zone);
      all = [...all, zone];
    }
  }
  const common = COMMON_TIMEZONES.filter((zone) => all.includes(zone));
  const rest = all.filter((zone) => !COMMON_TIMEZONES.includes(zone));
  cachedTimezones = [...common, ...rest];
  return cachedTimezones;
}

/** Filter `getTimezones()` by a case-insensitive substring, keeping
 * common timezones first. An empty query returns the full list. */
export function filterTimezones(query: string): readonly string[] {
  const needle = query.trim().toLowerCase();
  const zones = getTimezones();
  if (needle === "") {
    return zones;
  }
  return zones.filter((zone) => zone.toLowerCase().includes(needle));
}

export type EffectiveTimezoneSource = "manual" | "proxy" | "host";

export function detectBrowserLocalTimezone(): string {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (zone && zone.trim() !== "") {
      return zone.trim();
    }
  } catch {
    // ignore
  }
  return "Asia/Shanghai";
}

export function resolveClientEffectiveTimezone(opts: {
  timezone: string | null | undefined;
  proxy?:
    | {
        inferred_timezone?: string | null;
      }
    | null;
  serverEffectiveTimezone?: string | null;
  serverTimezoneSource?: EffectiveTimezoneSource | null;
}): { effectiveTimezone: string; timezoneSource: EffectiveTimezoneSource } {
  const manual = (opts.timezone ?? "").trim();
  if (manual !== "") {
    return { effectiveTimezone: manual, timezoneSource: "manual" };
  }
  if (opts.proxy) {
    const proxyTz = (opts.proxy.inferred_timezone ?? "").trim();
    if (proxyTz !== "") {
      return { effectiveTimezone: proxyTz, timezoneSource: "proxy" };
    }
    if (
      opts.serverTimezoneSource === "proxy" &&
      opts.serverEffectiveTimezone &&
      opts.serverEffectiveTimezone.trim() !== ""
    ) {
      return {
        effectiveTimezone: opts.serverEffectiveTimezone.trim(),
        timezoneSource: "proxy",
      };
    }
    const fallbackHost =
      opts.serverEffectiveTimezone && opts.serverEffectiveTimezone.trim() !== ""
        ? opts.serverEffectiveTimezone.trim()
        : detectBrowserLocalTimezone();
    return { effectiveTimezone: fallbackHost, timezoneSource: "host" };
  }
  if (
    (opts.serverTimezoneSource == null || opts.serverTimezoneSource === "host") &&
    opts.serverEffectiveTimezone &&
    opts.serverEffectiveTimezone.trim() !== ""
  ) {
    return {
      effectiveTimezone: opts.serverEffectiveTimezone.trim(),
      timezoneSource: "host",
    };
  }
  return {
    effectiveTimezone: detectBrowserLocalTimezone(),
    timezoneSource: "host",
  };
}
