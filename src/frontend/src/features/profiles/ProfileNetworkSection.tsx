import type { Dispatch, SetStateAction } from "react";
import {
  Checkbox,
  FieldLabel,
  SearchableSelect,
  Select,
  type SelectOption,
} from "../../shared/ui";
import { useI18n, type TranslationKey } from "../../i18n";
import { proxyProbeErrorLabelKey } from "../../shared/presentation";
import type {
  ProfileCreateRequest,
  ProxyResponse,
} from "../../shared/api/types";
import {
  resolveClientEffectiveTimezone,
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
        <span className="font-mono text-label-sm text-success tabular-nums">
          {okLabel}
        </span>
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

  const selectedProxy = proxies.find((item) => item.id === values.proxy_id);
  const { effectiveTimezone: resolvedEffectiveTz } =
    resolveClientEffectiveTimezone({
      timezone: values.timezone,
      proxy: selectedProxy,
      serverEffectiveTimezone: effectiveTimezone,
      serverTimezoneSource: timezoneSource,
    });
  const proxyDisplayTimezone = values.proxy_id
    ? selectedProxy
      ? (selectedProxy.inferred_timezone ?? null)
      : timezoneSource === "proxy"
        ? effectiveTimezone
        : null
    : null;
  const isFollowingProxyTimezone =
    Boolean(values.proxy_id) && values.timezone == null;

  const proxyOptions: SelectOption[] = [
    { value: "__direct__", label: t("formDirect") },
    ...proxies.map((item) => buildProxySelectOption(item, t)),
  ];
  const localeOptions: SelectOption[] = [
    { value: "zh-CN", label: t("formLocaleChinese") },
    { value: "en-US", label: t("formLocaleEnglish") },
  ];

  return (
    <section className="flex flex-col gap-md rounded-lg bg-surface p-lg shadow-card">
      <h2 className="font-ui text-headline-md text-balance text-on-surface">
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
                setValues((prev) => ({
                  ...prev,
                  proxy_id: nextProxyId,
                  timezone: null,
                }));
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
                className="relative inline-flex cursor-pointer items-center gap-xs font-ui text-label-sm text-on-surface-muted"
              >
                <Checkbox
                  checked={isFollowingProxyTimezone}
                  onCheckedChange={(checked) => {
                    if (checked) {
                      setValues((prev) => ({
                        ...prev,
                        timezone: null,
                      }));
                    } else {
                      setValues((prev) => ({
                        ...prev,
                        timezone: proxyDisplayTimezone ?? resolvedEffectiveTz,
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
            displayValue={proxyDisplayTimezone}
            onValueChange={(timezone) => {
              setValues((prev) => ({
                ...prev,
                timezone,
              }));
            }}
          />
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
                setValues((prev) => ({
                  ...prev,
                  locale: nextLocale,
                }));
              }}
              options={localeOptions}
              ariaLabel={t("formLocale")}
              className="w-full"
            />
          </div>
        </div>
      </div>
    </section>
  );
}
