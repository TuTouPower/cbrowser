import {
  AlertCircle,
  AppWindow,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Camera,
  Copy,
  ExternalLink,
  Laptop,
  Monitor,
  Pencil,
  Play,
  SlidersHorizontal,
  Square,
  Trash2,
} from "lucide-react";
import { useI18n, type TranslationKey } from "../../i18n";
import type {
  ProfileResponse,
  ProfileRuntimeResponse,
} from "../../shared/api/types";
import {
  Button,
  Checkbox,
  ConfigPendingNotice,
  GroupChip,
  IconButton,
  StatusBadge,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tooltip,
  type GroupHue,
} from "../../shared/ui";
import type { EnvironmentSort } from "./useEnvironmentFilters";

export interface DeletionRowStatus {
  stage: string;
  error: string | null;
  timedOut: boolean;
  onRetry?: () => void;
}

const DELETION_STAGE_LABEL: Record<string, TranslationKey> = {
  accepted: "envDeleteStageAccepted",
  stopping: "envDeleteStageStopping",
  cleaning: "envDeleteStageCleaning",
  done: "envDeleteStageDone",
  failed: "envDeleteStageFailed",
};

export interface EnvironmentRow {
  profile: ProfileResponse;
  runtime?: ProfileRuntimeResponse;
  /** t076 review f006: only the row's display names travel with the
   * collection page — the row never needs the whole group/proxy row. */
  group?: { id: string; name: string; color: GroupHue };
  proxy?: { id: string; name: string };
}

export type EnvironmentAction =
  | "open"
  | "start"
  | "stop"
  | "capture_preview"
  | "details"
  | "edit"
  | "duplicate"
  | "delete";

/**
 * t079 AC-002: environment status presentation comes from the single
 * shared mapping; a missing observed state is an explicit "unknown",
 * never a disguised "stopped". Re-exported under the historical name
 * for the card and detail page consumers.
 */
import { environmentStatusDescriptor } from "../../shared/presentation";
export const statusDescriptor = environmentStatusDescriptor;
export type { StatusDescriptor } from "../../shared/presentation";

export function PlatformIcon({
  platform,
}: {
  platform: string | null | undefined;
}) {
  const value = platform ?? "windows";
  const Icon =
    value === "macos" ? Laptop : value === "linux" ? Monitor : AppWindow;
  return <Icon aria-hidden="true" className="size-(--component-icon-md-size) text-on-surface-muted" />;
}

export function formatPlatformLabel(
  platform: string | null | undefined,
  t: (key: TranslationKey) => string,
): string {
  return platform === "macos"
    ? t("formPlatformMacos")
    : t("formPlatformWindows");
}

export function formatEffectiveTimezoneLabel(
  profile: Pick<
    ProfileResponse,
    "timezone" | "effective_timezone" | "timezone_source"
  >,
  t: (key: TranslationKey) => string,
): string {
  const explicitTz = (profile.timezone ?? "").trim();
  if (explicitTz !== "") {
    return explicitTz;
  }
  const effective = (profile.effective_timezone ?? "").trim();
  if (effective !== "") {
    return `${effective} (${t("envTimezoneAutoShort")})`;
  }
  return "";
}

export function EnvironmentRowActions({
  row,
  onAction,
  runnable = true,
}: {
  row: EnvironmentRow;
  onAction: (action: EnvironmentAction, row: EnvironmentRow) => void;
  runnable?: boolean;
}) {
  const { t } = useI18n();
  const observed = row.runtime?.observed_state ?? "stopped";
  const running = observed === "running";
  const starting = observed === "starting";
  const stopping = observed === "stopping";
  const transitional = starting || stopping;
  const canStop = running || starting;
  const id = row.profile.id;
  const iconClass = "size-(--component-icon-sm-size)";

  return (
    <div className="flex flex-wrap items-center gap-xs">
      {running ? (
        <Button
          size="sm"
          variant="primary"
          disabled={!runnable}
          title={!runnable ? t("desktopPlatformNotRunnableReason") : undefined}
          data-testid={`env-action-open-${id}`}
          onClick={() => onAction("open", row)}
        >
          <ExternalLink aria-hidden="true" className={iconClass} />
          {t("envOpen")}
        </Button>
      ) : (
        <Button
          size="sm"
          variant="secondary"
          disabled={transitional || !runnable}
          title={!runnable ? t("desktopPlatformNotRunnableReason") : undefined}
          data-testid={`env-action-start-${id}`}
          onClick={() => onAction("start", row)}
        >
          <Play aria-hidden="true" className={iconClass} />
          {t("envStart")}
        </Button>
      )}

      {running && row.profile.capture_preview === true && (
        <IconButton
          label={t("envCapturePreview")}
          title={t("envCapturePreview")}
          data-testid={`env-action-preview-${id}`}
          onClick={() => onAction("capture_preview", row)}
        >
          <Camera aria-hidden="true" className={iconClass} />
        </IconButton>
      )}
      <IconButton
        label={t("envDetails")}
        title={t("envDetails")}
        data-testid={`env-action-details-${id}`}
        onClick={() => onAction("details", row)}
      >
        <SlidersHorizontal aria-hidden="true" className={iconClass} />
      </IconButton>
      <IconButton
        label={t("envEdit")}
        title={t("envEdit")}
        data-testid={`env-action-edit-${id}`}
        onClick={() => onAction("edit", row)}
      >
        <Pencil aria-hidden="true" className={iconClass} />
      </IconButton>
      <IconButton
        label={t("envDuplicate")}
        title={t("envDuplicate")}
        data-testid={`env-action-copy-${id}`}
        onClick={() => onAction("duplicate", row)}
      >
        <Copy aria-hidden="true" className={iconClass} />
      </IconButton>
      {/* t078 AC-001: stop and delete are independent entries; delete
       * is always present, fixed last (rightmost), and danger-styled.
       * Deleting a running environment is a stop-then-delete on the
       * server, so the button stays enabled in every state and its
       * title says what will happen. */}
      {canStop && (
        <IconButton
          variant="warning"
          label={t("envStop")}
          title={stopping ? t("envStopHintStopping") : t("envStop")}
          disabled={stopping}
          data-testid={`env-action-stop-${id}`}
          onClick={() => onAction("stop", row)}
        >
          <Square aria-hidden="true" className={iconClass} />
        </IconButton>
      )}
      <IconButton
        variant="danger"
        label={t("envDelete")}
        title={canStop ? t("envDeleteHintRunning") : t("envDelete")}
        data-testid={`env-action-delete-${id}`}
        onClick={() => onAction("delete", row)}
      >
        <Trash2 aria-hidden="true" className={iconClass} />
      </IconButton>
    </div>
  );
}

export function DirectNetwork({ id }: { id: string }) {
  const { t } = useI18n();
  return (
    <span
      data-testid={`env-direct-${id}`}
      className="font-ui text-body-sm text-on-surface-muted"
    >
      {t("envDirect")}
    </span>
  );
}

export function ProxyNetwork({ proxy }: { proxy: { id: string; name: string } }) {
  return (
    <span className="font-ui text-body-sm text-on-surface">
      {proxy.name}
    </span>
  );
}

export function EnvironmentTable({
  rows,
  selected,
  onToggle,
  onToggleAll,
  onAction,
  onApplyConfig,
  applyPendingId,
  deletionStatusById,
  sort,
  onSortChange,
  runnablePlatforms,
}: {
  rows: EnvironmentRow[];
  selected: Set<string>;
  onToggle: (id: string, checked: boolean) => void;
  onToggleAll: (checked: boolean) => void;
  onAction: (action: EnvironmentAction, row: EnvironmentRow) => void;
  onApplyConfig: (id: string) => void;
  applyPendingId?: string | null;
  /** t0349 AC-0004: platforms the current runtime can actually launch. */
  runnablePlatforms?: readonly string[];
  deletionStatusById?: Map<string, DeletionRowStatus>;
  sort?: EnvironmentSort;
  onSortChange?: (next: EnvironmentSort) => void;
}) {
  const { t } = useI18n();
  const allSelected =
    rows.length > 0 && rows.every((row) => selected.has(row.profile.id));

  const nameSortState =
    sort === "name"
      ? "ascending"
      : sort === "name_desc"
        ? "descending"
        : "none";
  const statusSortState = sort === "status" ? "ascending" : "none";

  const cycleNameSort = () => {
    if (!onSortChange) return;
    if (sort === "name") onSortChange("name_desc");
    else if (sort === "name_desc") onSortChange("manual");
    else onSortChange("name");
  };

  const cycleStatusSort = () => {
    if (!onSortChange) return;
    onSortChange(sort === "status" ? "manual" : "status");
  };

  return (
    <div
      data-testid="env-table"
      className="overflow-x-auto rounded-lg border border-outline"
    >
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="w-table-select">
              <span data-testid="env-select-all">
                <Checkbox
                  checked={allSelected}
                  onCheckedChange={onToggleAll}
                  label={t("envSelectAll")}
                />
              </span>
            </TableHead>
            <TableHead aria-sort={nameSortState}>
              {onSortChange ? (
                <button
                  type="button"
                  data-testid="env-sort-col-name"
                  onClick={cycleNameSort}
                  className="inline-flex cursor-pointer items-center gap-xs font-mono text-mono-caps uppercase text-on-surface-muted transition-colors hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
                >
                  <span>{t("envColName")}</span>
                  {sort === "name" ? (
                    <ArrowUp
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) text-accent"
                    />
                  ) : sort === "name_desc" ? (
                    <ArrowDown
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) text-accent"
                    />
                  ) : (
                    <ArrowUpDown
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size)"
                    />
                  )}
                </button>
              ) : (
                t("envColName")
              )}
            </TableHead>
            <TableHead>{t("envColGroup")}</TableHead>
            <TableHead>{t("envColNetwork")}</TableHead>
            <TableHead>{t("envColFingerprint")}</TableHead>
            <TableHead aria-sort={statusSortState}>
              {onSortChange ? (
                <button
                  type="button"
                  data-testid="env-sort-col-status"
                  onClick={cycleStatusSort}
                  className="inline-flex cursor-pointer items-center gap-xs font-mono text-mono-caps uppercase text-on-surface-muted transition-colors hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
                >
                  <span>{t("envColStatus")}</span>
                  {sort === "status" ? (
                    <ArrowUp
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) text-accent"
                    />
                  ) : (
                    <ArrowUpDown
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size)"
                    />
                  )}
                </button>
              ) : (
                t("envColStatus")
              )}
            </TableHead>
            <TableHead>{t("envColActions")}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => {
            const id = row.profile.id;
            const observed = row.runtime?.observed_state ?? "stopped";
            const status = statusDescriptor(row.runtime?.observed_state);
            const errorReason =
              row.runtime?.last_coordinator_error ?? row.profile.name;
            const platformLabel = formatPlatformLabel(
              row.profile.fingerprint_platform,
              t,
            );
            const tzLabel = formatEffectiveTimezoneLabel(row.profile, t);
            const runnable =
              !row.profile.unrunnable_on_host &&
              (runnablePlatforms === undefined ||
                runnablePlatforms.includes(
                  row.profile.fingerprint_platform ?? "windows",
                ));
            return (
              <TableRow
                key={id}
                data-testid={`env-row-${id}`}
                selected={selected.has(id)}
              >
                <TableCell>
                  <span data-testid={`env-select-${id}`}>
                    <Checkbox
                      checked={selected.has(id)}
                      onCheckedChange={(checked) => onToggle(id, checked)}
                      label={row.profile.name}
                    />
                  </span>
                </TableCell>
                <TableCell>
                  <div className="flex items-center gap-xs">
                    <span className="font-ui text-body-md text-on-surface">
                      {row.profile.name}
                    </span>
                    {row.profile.notes && (
                      <Tooltip content={row.profile.notes}>
                        <span
                          data-testid={`env-note-trigger-${id}`}
                          aria-label={row.profile.notes}
                          className="inline-flex cursor-help items-center text-on-surface-muted hover:text-on-surface"
                        >
                          <AlertCircle
                            aria-hidden="true"
                            className="size-(--component-icon-sm-size)"
                          />
                        </span>
                      </Tooltip>
                    )}
                  </div>
                </TableCell>
                <TableCell>
                  {row.group ? (
                    <GroupChip label={row.group.name} hue={row.group.color} />
                  ) : (
                    <span className="font-ui text-body-sm text-on-surface-muted">
                      {t("envUngrouped")}
                    </span>
                  )}
                </TableCell>
                <TableCell>
                  {row.proxy ? (
                    <ProxyNetwork proxy={row.proxy} />
                  ) : (
                    <DirectNetwork id={id} />
                  )}
                </TableCell>
                <TableCell>
                  <div className="flex flex-wrap items-center gap-sm">
                    <PlatformIcon platform={row.profile.fingerprint_platform} />
                    <span className="font-ui text-body-sm text-on-surface">
                      {platformLabel}
                    </span>
                    {tzLabel && (
                      <span className="font-ui text-label-sm text-on-surface-muted">
                        · {tzLabel}
                      </span>
                    )}
                    {!runnable && (
                      <span
                        data-testid={`env-platform-unrunnable-${id}`}
                        title={t("desktopPlatformNotRunnableReason")}
                        className="rounded-sm bg-warning-soft px-xs py-2xs font-ui text-label-sm text-warning"
                      >
                        {t("desktopPlatformNotRunnable", { platform: platformLabel })}
                      </span>
                    )}
                  </div>
                </TableCell>
                <TableCell>
                  <div
                    data-testid={`env-status-${id}`}
                    className="flex flex-wrap items-center gap-sm"
                  >
                    {observed === "error" ? (
                      <Tooltip content={t("envErrorReason", { name: errorReason })}>
                        <span data-testid={`env-error-tooltip-${id}`}>
                          <StatusBadge
                            tone={status.tone}
                            label={t(status.label)}
                          />
                        </span>
                      </Tooltip>
                    ) : (
                      <StatusBadge tone={status.tone} label={t(status.label)} />
                    )}
                    {deletionStatusById?.get(id) && (
                      <span
                        data-testid={`env-delete-badge-${id}`}
                        className="font-ui text-label-sm text-warning"
                      >
                        {t("envDeleteInProgress")} ·{" "}
                        {t(
                          DELETION_STAGE_LABEL[
                            deletionStatusById.get(id)!.stage
                          ] ?? "envDeleteStageAccepted",
                        )}
                        {deletionStatusById.get(id)!.timedOut
                          ? ` · ${t("envDeleteTimeout")}`
                          : ""}
                        {deletionStatusById.get(id)!.error
                          ? ` · ${deletionStatusById.get(id)!.error}`
                          : ""}
                        {deletionStatusById.get(id)!.stage === "failed" &&
                          deletionStatusById.get(id)!.onRetry && (
                            <button
                              type="button"
                              data-testid={`env-delete-row-retry-${id}`}
                              onClick={deletionStatusById.get(id)!.onRetry}
                            >
                              {t("retryAction")}
                            </button>
                          )}
                      </span>
                    )}
                    <ConfigPendingNotice
                      pending={Boolean(row.runtime?.config_pending)}
                      isPending={applyPendingId === id}
                      variant="inline"
                      testId={`env-config-pending-${id}`}
                      applyTestId={`env-config-apply-${id}`}
                      onApply={() => onApplyConfig(id)}
                    />
                  </div>
                </TableCell>
                <TableCell>
                  <EnvironmentRowActions row={row} onAction={onAction} runnable={runnable} />
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}
