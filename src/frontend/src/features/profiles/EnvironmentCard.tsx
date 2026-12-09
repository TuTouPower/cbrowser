import { useState, type Ref } from "react";
import { AlertCircle } from "lucide-react";
import { useI18n } from "../../i18n";
import {
  Checkbox,
  ConfigPendingNotice,
  GroupChip,
  StatusBadge,
  Tooltip,
  cn,
} from "../../shared/ui";
import { formatRelativeTime } from "./formatRelativeTime";
import {
  DirectNetwork,
  EnvironmentRowActions,
  formatEffectiveTimezoneLabel,
  formatPlatformLabel,
  PlatformIcon,
  ProxyNetwork,
  statusDescriptor,
  type DeletionRowStatus,
  type EnvironmentAction,
  type EnvironmentRow,
} from "./EnvironmentTable";

export function EnvironmentCard({
  row,
  selected,
  onToggle,
  onAction,
  previewCapturedAt,
  onApplyConfig,
  applyPending,
  deletionStatus,
  runnable = true,
  ref,
}: {
  row: EnvironmentRow;
  selected: boolean;
  onToggle: (id: string, checked: boolean) => void;
  onAction: (action: EnvironmentAction, row: EnvironmentRow) => void;
  previewCapturedAt?: string | null;
  onApplyConfig: (id: string) => void;
  applyPending?: boolean;
  deletionStatus?: DeletionRowStatus;
  runnable?: boolean;
  ref?: Ref<HTMLDivElement>;
}) {
  const { t } = useI18n();
  const effectiveRunnable = runnable && !row.profile.unrunnable_on_host;
  const id = row.profile.id;
  const observed = row.runtime?.observed_state ?? "stopped";
  const status = statusDescriptor(row.runtime?.observed_state);
  const running = observed === "running";
  const [failedCapturedAt, setFailedCapturedAt] = useState<string | null>(null);
  const capturedAt = previewCapturedAt ?? null;
  const previewUrl =
    row.profile.capture_preview === true &&
    capturedAt &&
    failedCapturedAt !== capturedAt
      ? `/api/v1/profiles/${id}/preview?v=${encodeURIComponent(capturedAt)}`
      : null;
  const platformLabel = formatPlatformLabel(
    row.profile.fingerprint_platform,
    t,
  );
  const tzLabel = formatEffectiveTimezoneLabel(row.profile, t);

  return (
    <div
      ref={ref}
      data-testid={`env-card-${id}`}
      className={cn(
        "flex flex-col gap-sm rounded-lg bg-surface p-md shadow-card transition-[box-shadow,background-color] duration-150 ease-out-quint hover:shadow-lg",
        selected && "bg-accent-soft ring-2 ring-accent",
      )}
    >
      <div
        data-testid={`env-card-preview-${id}`}
        className="aspect-video w-full overflow-hidden rounded-md bg-surface-subtle"
      >
        {previewUrl ? (
          <img
            src={previewUrl}
            alt={row.profile.name}
            loading="lazy"
            className="h-full w-full object-contain"
            onError={() => setFailedCapturedAt(capturedAt)}
            data-testid={`env-card-preview-img-${id}`}
          />
        ) : null}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-sm">
        <div className="flex min-w-none items-center gap-xs">
          <span className="truncate font-ui text-body-md text-on-surface">
            {row.profile.name}
          </span>
          {row.profile.notes && (
            <Tooltip content={row.profile.notes}>
              <span
                data-testid={`env-note-trigger-${id}`}
                aria-label={row.profile.notes}
                className="inline-flex shrink-0 cursor-help items-center text-on-surface-muted hover:text-on-surface"
              >
                <AlertCircle
                  aria-hidden="true"
                  className="size-(--component-icon-sm-size) shrink-0"
                />
              </span>
            </Tooltip>
          )}
        </div>
        <span data-testid={`env-select-${id}`} className="shrink-0">
          <Checkbox
            checked={selected}
            onCheckedChange={(checked) => onToggle(id, checked)}
            label={row.profile.name}
          />
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-sm">
        <StatusBadge tone={status.tone} label={t(status.label)} />
        {deletionStatus && (
          <span
            data-testid={`env-delete-badge-${id}`}
            className="font-ui text-label-sm text-warning"
          >
            {t("envDeleteInProgress")}
            {deletionStatus.timedOut ? ` · ${t("envDeleteTimeout")}` : ""}
            {deletionStatus.error ? ` · ${deletionStatus.error}` : ""}
          </span>
        )}
        <ConfigPendingNotice
          pending={Boolean(row.runtime?.config_pending)}
          isPending={applyPending}
          variant="inline"
          testId={`env-config-pending-${id}`}
          applyTestId={`env-config-apply-${id}`}
          onApply={() => onApplyConfig(id)}
        />
        {row.group ? (
          <GroupChip label={row.group.name} hue={row.group.color} />
        ) : (
          <span className="font-ui text-label-sm text-on-surface-muted">
            {t("envUngrouped")}
          </span>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-sm">
        {row.proxy ? (
          <ProxyNetwork proxy={row.proxy} />
        ) : (
          <DirectNetwork id={id} />
        )}
      </div>
      <div className="flex flex-wrap items-center gap-sm">
        <PlatformIcon platform={row.profile.fingerprint_platform} />
        <span className="font-ui text-label-sm text-on-surface-muted">
          {platformLabel}
        </span>
        {tzLabel && (
          <span className="truncate font-ui text-label-sm text-on-surface-muted">
            · {tzLabel}
          </span>
        )}
        {!effectiveRunnable && (
          <span
            data-testid={`env-platform-unrunnable-${id}`}
            title={t("desktopPlatformNotRunnableReason")}
            className="rounded-sm bg-warning-soft px-xs py-2xs font-ui text-label-sm text-warning"
          >
            {t("desktopPlatformNotRunnable", { platform: platformLabel })}
          </span>
        )}
      </div>
      <span className="font-ui text-label-sm text-on-surface-muted tabular-nums">
        {running
          ? t("envRunningFor", {
              time: formatRelativeTime(row.runtime?.last_started_at),
            })
          : t("envLastStopped", {
              time: formatRelativeTime(row.runtime?.last_stopped_at),
            })}
      </span>
      <EnvironmentRowActions
        row={row}
        onAction={onAction}
        runnable={effectiveRunnable}
      />
    </div>
  );
}
