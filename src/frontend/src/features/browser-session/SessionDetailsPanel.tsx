import { useEffect, useRef, useState, type JSX, type ReactNode } from "react";
import { motion } from "motion/react";
import { useI18n } from "../../i18n";
import type {
  FontSetInfo,
  GroupResponse,
  ProfileResponse,
  ProfileRuntimeResponse,
  ProxyResponse,
} from "../../shared/api/types";
import { canWriteClipboard } from "../../shared/clipboard";
import {
  Banner,
  ConfigPendingNotice,
  MonoValue,
  Presence,
  SPRING_CRISP,
  cn,
} from "../../shared/ui";
import { proxyProbeErrorLabelKey } from "../../shared/presentation";
import { ProfileFilesTab } from "../artifacts/ProfileFilesTab";
import { formatFontSetDisplayName } from "../settings/fontSetDisplayName";
import {
  formatEffectiveTimezoneLabel,
  formatPlatformLabel,
} from "../profiles/EnvironmentTable";
import { SESS_COPY_VALUE, SESS_DETAILS_PANEL, sessId } from "./session_keys";
import { transportStateLabelKey } from "./transport_state";

export interface SessionDetailsPanelProps {
  profile: ProfileResponse;
  runtime: ProfileRuntimeResponse | null;
  groups: GroupResponse[];
  proxies: ProxyResponse[];
  fontSets: FontSetInfo[];
  open: boolean;
  showActiveIdentity?: boolean;
  onApplyConfig: () => void;
  applyPending?: boolean;
}

function display(value: unknown): string {
  return value === null || value === undefined || value === "" ? "-" : String(value);
}

interface ValueRowProps {
  label: string;
  value: string;
  copyKey: string;
  mono?: boolean;
  copySupported: boolean;
  onCopy: (key: string, value: string) => void;
  copied: boolean;
  copyLabel: string;
  copiedLabel: string;
}

interface CopyableValueProps {
  value: string;
  copyKey: string;
  onCopy: (key: string, value: string) => void;
  copied: boolean;
  copyLabel: string;
  copiedLabel: string;
  className?: string;
  children?: ReactNode;
}

function CopyableValue({
  value,
  copyKey,
  onCopy,
  copied,
  copyLabel,
  copiedLabel,
  className = "",
  children,
}: CopyableValueProps) {
  return (
    <button
      type="button"
      data-testid={SESS_COPY_VALUE}
      data-copy-key={copyKey}
      aria-label={`${copyLabel}: ${value}`}
      title={copyLabel}
      onClick={() => onCopy(copyKey, value)}
      className={cn(
        "tactile-press copy-sweep relative min-w-none cursor-pointer rounded-sm px-2xs transition-colors hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
        copied && "copy-sweep-active",
        className,
      )}
    >
      <span className={copied ? "invisible" : ""}>{children ?? value}</span>
      <Presence initial={false}>
        {copied ? (
          <motion.span
            key="copied"
            aria-live="polite"
            initial={{ opacity: 0, scale: 0.9, filter: "blur(2px)" }}
            animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
            exit={{ opacity: 0, scale: 0.92, filter: "blur(2px)" }}
            transition={SPRING_CRISP}
            className="absolute inset-none flex items-center justify-center rounded-sm bg-surface-raised font-ui text-label-sm text-accent shadow-pill"
          >
            {copiedLabel}
          </motion.span>
        ) : null}
      </Presence>
    </button>
  );
}

function ValueRow({
  label,
  value,
  copyKey,
  mono = false,
  copySupported,
  onCopy,
  copied,
  copyLabel,
  copiedLabel,
}: ValueRowProps) {
  const inner = mono ? (
    <MonoValue>{value}</MonoValue>
  ) : (
    <span className="font-ui text-body-sm text-on-surface tabular-nums">
      {value}
    </span>
  );
  return (
    <div className="flex items-start justify-between gap-sm">
      <dt className="font-ui text-label-sm text-on-surface-muted">{label}</dt>
      <dd className="min-w-none flex-1 break-words text-right">
        {copySupported ? (
          <CopyableValue
            value={value}
            copyKey={copyKey}
            onCopy={onCopy}
            copied={copied}
            copyLabel={copyLabel}
            copiedLabel={copiedLabel}
            className="block w-full break-words text-right"
          >
            {inner}
          </CopyableValue>
        ) : (
          inner
        )}
      </dd>
    </div>
  );
}

function Section({
  title,
  id,
  rows,
  extra,
}: {
  title: string;
  id: string;
  rows: ReactNode;
  extra?: ReactNode;
}) {
  return (
    <section
      data-testid={sessId("details-section", id)}
      className="flex flex-col gap-sm rounded-lg bg-surface-raised p-sm shadow-card"
    >
      <h3 className="font-ui text-title-sm text-on-surface">{title}</h3>
      <dl className="flex flex-col gap-xs">{rows}</dl>
      {extra}
    </section>
  );
}

export function SessionDetailsPanel(props: SessionDetailsPanelProps): JSX.Element {
  const { t } = useI18n();
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);
  const { profile, runtime, groups, proxies, fontSets, open, onApplyConfig, applyPending } = props;

  useEffect(
    () => () => {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    },
    [],
  );

  const copySupported = canWriteClipboard();

  const copyValue = (key: string, value: string) => {
    if (!canWriteClipboard()) return;
    const clipboard = navigator.clipboard;
    if (!clipboard?.writeText) return;
    void clipboard.writeText(value).then(
      () => {
        setCopiedKey(key);
        if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
        copyTimerRef.current = window.setTimeout(() => setCopiedKey(null), 1500);
      },
      () => setCopiedKey(null),
    );
  };

  const rowProps = {
    copySupported,
    onCopy: copyValue,
    copyLabel: t("sessCopy"),
    copiedLabel: t("sessCopied"),
  };

  const renderRow = (
    label: string,
    value: string,
    copyKey: string,
    mono = false,
  ) => (
    <ValueRow
      key={copyKey}
      label={label}
      value={value}
      copyKey={copyKey}
      mono={mono}
      copied={copiedKey === copyKey}
      {...rowProps}
    />
  );

  const group = groups.find((item) => item.id === profile.group_id);
  const proxy = proxies.find((item) => item.id === profile.proxy_id);
  const fontSetId = runtime?.font_set_id ?? profile.font_set_id ?? null;
  const fontSet = fontSets.find((item) => item.set_id === fontSetId);
  const missingFonts = runtime?.missing_fonts ?? [];
  const transport = runtime?.transport ?? null;
  const proxySummary = proxy ? proxy.name : t("envDirect");
  const proxyEndpoint = proxy ? `${proxy.host}:${proxy.port}` : "-";
  const proxyRegion = (() => {
    if (!proxy) return "-";
    if (proxy.observation_status === "pending") return t("proxyCountryProbing");
    if (proxy.observation_status === "failed") {
      return t(proxyProbeErrorLabelKey(proxy.observation_error_code));
    }
    if (proxy.observation_status === "ok") {
      const place = [proxy.country_name ?? proxy.country_code, proxy.city]
        .filter(Boolean)
        .join(" · ");
      const latency =
        proxy.latency_ms != null ? ` · ${proxy.latency_ms}ms` : "";
      return `${place || t("proxyCountryUnknown")}${latency}`;
    }
    return t("proxyCountryUnknown");
  })();
  const platformLabel = formatPlatformLabel(profile.fingerprint_platform, t);
  const fontSetLabel = fontSet
    ? formatFontSetDisplayName(fontSet, t)
    : t("formFontSetNone");
  const integrity = fontSet
    ? fontSet.integrity.ok
      ? t("fontSetIntegrityOk")
      : t("fontSetIntegrityBad")
    : "-";

  if (!open) return <></>;

  return (
    <aside
      data-testid={SESS_DETAILS_PANEL}
      aria-label={t("sessDetails")}
      className="flex h-full w-details flex-col gap-md border-l border-outline bg-surface p-md"
    >
      {props.showActiveIdentity ? (
        <div
          data-testid="sess-details-active-target"
          className="flex items-center justify-between gap-sm rounded-md bg-surface-raised px-sm py-xs shadow-card"
        >
          <span className="font-ui text-label-sm text-on-surface-muted">
            {t("wbDetailsActiveTarget")}
          </span>
          <span className="truncate font-ui text-label-md text-on-surface">
            {profile.name}
          </span>
        </div>
      ) : null}
      <div className="scroll-fade-y flex flex-col gap-md overflow-y-auto">
        <Section
          title={t("navEnvironments")}
          id="environment"
          rows={[
            renderRow(t("envColName"), display(profile.name), "profile.name"),
            renderRow(
              t("sessGroup"),
              display(group?.name ?? t("sessUngrouped")),
              "group.name",
            ),
            renderRow(
              t("envSortCreated"),
              display(profile.created_at),
              "profile.created_at",
              true,
            ),
          ]}
        />

        <Section
          title={t("envColNetwork")}
          id="network"
          rows={[
            renderRow(t("envColNetwork"), proxySummary, "proxy.summary"),
            renderRow(t("proxyColAddress"), proxyEndpoint, "proxy.endpoint", true),
            renderRow(t("proxyColRegion"), proxyRegion, "proxy.region"),
            renderRow(
              t("sessionDiagRemoteEndpoint"),
              display(transport?.gateway_endpoint),
              "transport.gateway_endpoint",
              true,
            ),
          ]}
        />

        <Section
          title={t("envColFingerprint")}
          id="fingerprint"
          rows={[
            renderRow(
              t("formPlatform"),
              platformLabel,
              "profile.fingerprint_platform",
            ),
            renderRow(
              t("formTimezone"),
              formatEffectiveTimezoneLabel(profile, t) ||
                display(profile.timezone),
              "profile.timezone",
            ),
            renderRow(t("formFontSet"), fontSetLabel, "font_set_id"),
            renderRow(t("fontSetIntegrity"), integrity, "font_set_integrity"),
          ]}
          extra={
            missingFonts.length > 0 ? (
              <Banner
                tone="warning"
                testId={sessId("details", "missing-fonts")}
              >
                <div className="flex flex-wrap items-center gap-sm font-ui text-body-sm">
                  <span>{t("fontSetDetectionMissing")}:</span>
                  <CopyableValue
                    value={missingFonts.join(", ")}
                    copyKey="missing_fonts"
                    onCopy={copyValue}
                    copied={copiedKey === "missing_fonts"}
                    copyLabel={t("sessCopy")}
                    copiedLabel={t("sessCopied")}
                    className="whitespace-nowrap text-accent"
                  >
                    {missingFonts.join(", ")}
                  </CopyableValue>
                </div>
              </Banner>
            ) : undefined
          }
        />

        <Section
          title={t("automationRuntimeState")}
          id="runtime"
          rows={[
            renderRow(
              t("appVersion"),
              display(runtime?.browser_product),
              "browser_product",
              true,
            ),
            renderRow(
              "User-Agent",
              display(runtime?.browser_user_agent),
              "browser_user_agent",
              true,
            ),
            renderRow(
              t("sessTransport"),
              t(transportStateLabelKey(transport?.transport_state)),
              "transport_state",
            ),
            renderRow(
              t("envColLastActive"),
              display(runtime?.last_started_at),
              "last_started_at",
              true,
            ),
          ]}
          extra={
            <ConfigPendingNotice
              pending={Boolean(runtime?.config_pending)}
              isPending={applyPending}
              onApply={onApplyConfig}
              variant="inline"
              testId="sess-details-config-pending"
            />
          }
        />

        <section
          data-testid={sessId("details-section", "files")}
          className="flex flex-col gap-sm rounded-lg bg-surface-raised p-sm shadow-card"
        >
          <ProfileFilesTab profileId={profile.id} />
        </section>
      </div>
    </aside>
  );
}
