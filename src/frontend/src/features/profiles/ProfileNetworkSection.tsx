import { useRef, useState, type Dispatch, type SetStateAction } from "react";
import {
  Checkbox,
  FieldLabel,
  SearchableSelect,
  Select,
  type SelectOption,
} from "../../shared/ui";
import { useI18n, type TranslationKey } from "../../i18n";
import { proxyProbeErrorLabelKey } from "../../shared/presentation";
import { DEFAULT_PROFILE_CREATE_VALUES } from "../../shared/api/types";
import type { ProfileCreateRequest, ProxyResponse } from "../../shared/api/types";
import {
  defaultIncludeCjkForLocale,
  localeForTimezone,
  resolveClientEffectiveTimezone,
  timezoneForProxy,
  type EffectiveTimezoneSource,
} from "./profile_locale";
import { TimezoneCombobox } from "./TimezoneCombobox";

export interface ProfileNetworkSectionProps {
  values: ProfileCreateRequest;
  setValues: Dispatch<SetStateAction<ProfileCreateRequest>>;
  proxies: ProxyResponse[];
  effectiveTimezone?: string | null;
  timezoneSource?: EffectiveTimezoneSource | null;
}

function buildProxySelectOption(
  proxy: ProxyResponse,
  t: (key: TranslationKey) => string,
): SelectOption {
  if (proxy.observation_status === "ok") {
    const okLabel =
      proxy.latency_ms != null ? `${proxy.latency_ms}ms` : t("proxyAvailable");
    return {
      value: proxy.id,
      label: proxy.name,
      suffixTitle: okLabel,
      suffix: (
        <span className="font-mono text-label-sm text-success">{okLabel}</span>
      ),
    };
  }
  if (proxy.observation_status === "failed") {
    const errLabel = t(proxyProbeErrorLabelKey(proxy.observation_error_code));
    return {
      value: proxy.id,
      label: proxy.name,
      suffixTitle: errLabel,
      suffix: (
        <span
          className="font-ui text-label-sm text-danger"
          title={proxy.observation_error_code ?? undefined}
        >
          {errLabel}
        </span>
      ),
    };
  }
  if (proxy.observation_status === "pending") {
    const pendingLabel = t("proxyStatusPending");
    return {
      value: proxy.id,
      label: proxy.name,
      suffixTitle: pendingLabel,
      suffix: (
        <span className="font-ui text-label-sm text-on-surface-muted">
          {pendingLabel}
        </span>
      ),
    };
  }
  const unknownLabel = t("proxyStatusUnknown");
  return {
    value: proxy.id,
    label: proxy.name,
    suffixTitle: unknownLabel,
    suffix: (
      <span className="font-ui text-label-sm text-on-surface-muted">
        {unknownLabel}
      </span>
    ),
  };
}

export function ProfileNetworkSection({
  values,
  setValues,
  proxies,
  effectiveTimezone = null,
  timezoneSource = null,
}: ProfileNetworkSectionProps) {
  const { t } = useI18n();
  const timezoneManualRef = useRef(false);
  const localeManualRef = useRef(false);
  const [manualOverrides, setManualOverrides] = useState({
    timezone: false,
    locale: false,
  });

  const selectedProxy = proxies.find((item) => item.id === values.proxy_id);
  const proxyInferredTz = timezoneForProxy(selectedProxy);
  const {
    effectiveTimezone: resolvedEffectiveTz,
    timezoneSource: resolvedTzSource,
  } = resolveClientEffectiveTimezone({
    timezone: values.timezone,
    proxy: selectedProxy,
    serverEffectiveTimezone: effectiveTimezone,
    serverTimezoneSource: timezoneSource,
  });
  const isFollowingProxyTimezone =
    Boolean(values.proxy_id) &&
    !manualOverrides.timezone &&
    (proxyInferredTz != null
      ? values.timezone === proxyInferredTz
      : values.timezone == null);

  const proxyOptions: SelectOption[] = [
    { value: "__direct__", label: t("formDirect") },
    ...proxies.map((item) => buildProxySelectOption(item, t)),
  ];
  const localeOptions: SelectOption[] = [
    { value: "zh-CN", label: t("formLocaleChinese") },
    { value: "en-US", label: t("formLocaleEnglish") },
  ];

  const expectedProxyLocale =
    proxyInferredTz != null
      ? (localeForTimezone(proxyInferredTz) ?? "en-US")
      : null;
  const proxyRegion =
    selectedProxy?.country_code ||
    selectedProxy?.region_label ||
    selectedProxy?.name ||
    "";
  const activeLocale = values.locale === "zh-CN" ? "zh-CN" : "en-US";
  const localeText =
    activeLocale === "zh-CN"
      ? t("formLocaleChinese")
      : t("formLocaleEnglish");
  const fontRule = values.include_cjk_fonts
    ? t("formAlignFontsZh")
    : t("formAlignFontsEn");
  const tzText = values.timezone ?? t("formTimezoneAuto");
  const cjkMismatch =
    Boolean(values.include_cjk_fonts) !==
    defaultIncludeCjkForLocale(activeLocale);
  const proxyMismatch =
    proxyInferredTz != null &&
    (values.timezone !== proxyInferredTz ||
      activeLocale !== expectedProxyLocale ||
      manualOverrides.timezone);
  const hasOverrides =
    (proxyInferredTz != null
      ? proxyMismatch
      : manualOverrides.timezone || manualOverrides.locale) || cjkMismatch;
  const showSummary = Boolean(
    proxyInferredTz || values.timezone || hasOverrides,
  );
  const summaryMessage = proxyInferredTz
    ? proxyMismatch || cjkMismatch
      ? t("formAlignProxyOverriddenSummary", {
          region: proxyRegion,
          proxyTimezone: proxyInferredTz,
          proxyLocale: expectedProxyLocale ?? "en-US",
          timezone: tzText,
          locale: localeText,
          fontRule,
        })
      : t("formAlignProxySummary", {
          region: proxyRegion,
          timezone: tzText,
          locale: localeText,
          fontRule,
        })
    : t("formAlignLocaleSummary", {
        timezone: tzText,
        locale: localeText,
        fontRule,
      });

  return (
    <section className="flex flex-col gap-md rounded-md border border-outline bg-surface p-md">
      <h2 className="font-ui text-headline-md text-on-surface">
        {t("formSectionNetwork")}
      </h2>
      <div className="grid grid-cols-1 gap-md @[24rem]:grid-cols-2 @[36rem]:grid-cols-3">
        <div className="flex flex-1 flex-col gap-xs">
          <div className="flex items-center gap-xs">
            <FieldLabel>{t("formProxy")}</FieldLabel>
          </div>
          <div data-testid="profile-form-proxy">
            <SearchableSelect
              value={values.proxy_id ?? "__direct__"}
              onValueChange={(value) => {
                const nextProxyId = value === "__direct__" ? null : value;
                const matchedProxy = proxies.find(
                  (item) => item.id === nextProxyId,
                );
                const inferredTz = timezoneForProxy(matchedProxy);
                if (nextProxyId != null) {
                  timezoneManualRef.current = false;
                  if (inferredTz != null) {
                    localeManualRef.current = false;
                    setManualOverrides({ timezone: false, locale: false });
                  } else {
                    setManualOverrides((prev) => ({ ...prev, timezone: false }));
                  }
                }
                setValues((prev) => {
                  const nextTz =
                    inferredTz ??
                    (nextProxyId == null && timezoneManualRef.current
                      ? prev.timezone
                      : null);
                  const nextLocale =
                    inferredTz != null
                      ? localeForTimezone(inferredTz)
                      : prev.locale;
                  return {
                    ...prev,
                    proxy_id: nextProxyId,
                    timezone: nextTz,
                    locale: nextLocale,
                    include_cjk_fonts: defaultIncludeCjkForLocale(nextLocale),
                  };
                });
              }}
              options={proxyOptions}
              ariaLabel={t("formProxy")}
              searchPlaceholder={t("proxySearch")}
              noResultsLabel={t("noMatchingProxies")}
              className="w-full"
            />
          </div>
        </div>

        <div className="flex flex-1 flex-col gap-xs">
          <div className="flex flex-wrap items-center justify-between gap-xs">
            <FieldLabel>{t("formTimezone")}</FieldLabel>
            {values.proxy_id ? (
              <label
                data-testid="profile-form-timezone-follow-proxy"
                className="inline-flex cursor-pointer items-center gap-xs font-ui text-label-sm text-on-surface-muted"
              >
                <Checkbox
                  checked={isFollowingProxyTimezone}
                  onCheckedChange={(checked) => {
                    if (checked) {
                      timezoneManualRef.current = false;
                      setManualOverrides((prev) => ({
                        ...prev,
                        timezone: false,
                      }));
                      setValues((prev) => {
                        const alignedTz = proxyInferredTz ?? null;
                        const alignedLocale =
                          !localeManualRef.current && proxyInferredTz != null
                            ? localeForTimezone(proxyInferredTz)
                            : prev.locale;
                        return {
                          ...prev,
                          timezone: alignedTz,
                          locale: alignedLocale,
                          include_cjk_fonts:
                            defaultIncludeCjkForLocale(alignedLocale),
                        };
                      });
                    } else {
                      timezoneManualRef.current = true;
                      setManualOverrides((prev) => ({
                        ...prev,
                        timezone: true,
                      }));
                    }
                  }}
                  label={t("formTimezoneFollowProxy")}
                />
                <span>{t("formTimezoneFollowProxy")}</span>
              </label>
            ) : null}
          </div>
          <TimezoneCombobox
            testId="profile-form-timezone"
            ariaLabel={t("formTimezone")}
            value={values.timezone ?? null}
            onValueChange={(timezone) => {
              timezoneManualRef.current = true;
              setManualOverrides((prev) => ({ ...prev, timezone: true }));
              setValues((prev) => {
                const nextLocale =
                  !localeManualRef.current && timezone != null
                    ? localeForTimezone(timezone)
                    : prev.locale;
                return {
                  ...prev,
                  timezone,
                  locale: nextLocale,
                  include_cjk_fonts: defaultIncludeCjkForLocale(nextLocale),
                };
              });
            }}
          />
          {!values.timezone ? (
            <span
              data-testid="profile-form-effective-timezone"
              className="font-ui text-label-sm text-on-surface-muted"
            >
              {t(
                resolvedTzSource === "proxy"
                  ? "formEffectiveTimezoneProxy"
                  : "formEffectiveTimezoneHost",
                { timezone: resolvedEffectiveTz },
              )}
            </span>
          ) : null}
        </div>

        <div className="flex flex-1 flex-col gap-xs">
          <div className="flex items-center gap-xs">
            <FieldLabel>{t("formLocale")}</FieldLabel>
          </div>
          <div data-testid="profile-form-locale">
            <Select
              value={values.locale ?? "en-US"}
              onValueChange={(value) => {
                const nextLocale = value === "zh-CN" ? "zh-CN" : "en-US";
                localeManualRef.current = true;
                setManualOverrides((prev) => ({ ...prev, locale: true }));
                setValues((prev) => ({
                  ...prev,
                  locale: nextLocale,
                  include_cjk_fonts: defaultIncludeCjkForLocale(nextLocale),
                }));
              }}
              options={localeOptions}
              ariaLabel={t("formLocale")}
              className="w-full"
            />
          </div>
        </div>

        {showSummary ? (
          <div
            data-testid="profile-form-alignment-summary"
            className="col-span-full flex flex-wrap items-center justify-between gap-sm rounded-md border border-outline bg-surface-subtle px-sm py-xs font-ui text-label-sm text-on-surface-muted"
          >
            <span>{summaryMessage}</span>
            {hasOverrides ? (
              <span className="flex items-center gap-sm">
                <span>{t("formAlignManualNote")}</span>
                <button
                  type="button"
                  data-testid="profile-form-reset-alignment"
                  onClick={() => {
                    const hadManualTimezone = timezoneManualRef.current;
                    timezoneManualRef.current = false;
                    localeManualRef.current = false;
                    setManualOverrides({ timezone: false, locale: false });
                    setValues((prev) => {
                      const resetTz =
                        proxyInferredTz != null
                          ? proxyInferredTz
                          : hadManualTimezone
                            ? null
                            : prev.timezone;
                      const resetLocale =
                        resetTz != null
                          ? (localeForTimezone(resetTz) ?? "en-US")
                          : (DEFAULT_PROFILE_CREATE_VALUES.locale ?? "en-US");
                      return {
                        ...prev,
                        timezone: resetTz,
                        locale: resetLocale,
                        include_cjk_fonts:
                          defaultIncludeCjkForLocale(resetLocale),
                      };
                    });
                  }}
                  className="cursor-pointer font-ui text-label-sm text-primary hover:underline focus-visible:outline-2 focus-visible:outline-focus"
                >
                  {t("formAlignReset")}
                </button>
              </span>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
