import { useEffect, useState } from "react";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import {
  Banner,
  Button,
  Checkbox,
  Dialog,
  Select,
  type SelectOption,
} from "../../shared/ui";
import type { ArtifactBatchItemResult } from "../../shared/api/types";
import type { ArtifactSelectionEntry } from "./artifact_batch_utils";
import type { ArtifactBatchFeedback } from "./useArtifactBatch";
import { useProfilesQuery } from "../profiles/useProfilesQuery";

export function ArtifactBatchBar({
  count,
  allSelected,
  showSelectAll,
  pending,
  onToggleAll,
  onDownload,
  onCopy,
  onMove,
  onDelete,
  onClear,
}: {
  count: number;
  allSelected: boolean;
  showSelectAll: boolean;
  pending: boolean;
  onToggleAll: (checked: boolean) => void;
  onDownload: () => void;
  onCopy: () => void;
  onMove: () => void;
  onDelete: () => void;
  onClear: () => void;
}) {
  const { t } = useI18n();
  const disabled = count === 0 || pending;
  return (
    <div
      data-testid="artifact-batch-bar"
      className="flex flex-wrap items-center gap-sm rounded-xl bg-surface-raised px-md py-sm shadow-card tabular-nums"
    >
      {showSelectAll ? (
        <Checkbox
          checked={allSelected}
          onCheckedChange={onToggleAll}
          label={t("selectAllFiles")}
          disabled={pending}
        />
      ) : null}
      <span
        data-testid="artifact-batch-count"
        className="font-ui text-label-md text-on-surface tabular-nums"
      >
        {t("artifactsSelected", { count })}
      </span>
      <div className="ml-auto flex flex-wrap items-center gap-xs">
        <Button
          data-testid="artifact-batch-download"
          size="sm"
          disabled={disabled}
          onClick={onDownload}
        >
          {t("artifactBatchDownload")}
        </Button>
        <Button
          data-testid="artifact-batch-copy"
          size="sm"
          disabled={disabled}
          onClick={onCopy}
        >
          {t("artifactBatchCopy")}
        </Button>
        <Button
          data-testid="artifact-batch-move"
          size="sm"
          disabled={disabled}
          onClick={onMove}
        >
          {t("artifactBatchMove")}
        </Button>
        <Button
          data-testid="artifact-batch-delete"
          size="sm"
          variant="danger"
          disabled={disabled}
          onClick={onDelete}
        >
          {t("artifactBatchDelete")}
        </Button>
        {count > 0 ? (
          <Button
            data-testid="artifact-batch-clear"
            size="sm"
            variant="ghost"
            disabled={pending}
            onClick={onClear}
          >
            {t("artifactBatchClear")}
          </Button>
        ) : null}
      </div>
    </div>
  );
}

function resultStatusLabel(
  item: ArtifactBatchItemResult,
  action: ArtifactBatchFeedback["action"],
  label: string,
  t: ReturnType<typeof useI18n>["t"],
): string {
  if (item.status === "failed") {
    return item.error?.message ?? item.error?.error ?? t("artifactBatchUnknownError");
  }
  if (item.status === "skipped") {
    return item.reason === "same_profile"
      ? t("artifactBatchSkippedSameProfile")
      : t("artifactBatchStatusSkipped");
  }
  if (
    (action === "copy" || action === "move") &&
    item.target_name &&
    label !== item.target_name &&
    !label.endsWith(`/${item.target_name}`)
  ) {
    return `${t("artifactBatchStatusSucceeded")} → ${item.target_name}`;
  }
  return t("artifactBatchStatusSucceeded");
}

export function ArtifactBatchResult({
  feedback,
  onDismiss,
}: {
  feedback: ArtifactBatchFeedback | null;
  onDismiss?: () => void;
}) {
  const { t } = useI18n();
  if (!feedback) return null;
  if (feedback.error) {
    return (
      <Banner tone="danger" testId="artifact-batch-error" onDismiss={onDismiss}>
        {feedback.error}
      </Banner>
    );
  }
  if (feedback.action === "download") {
    return (
      <div
        data-testid="artifact-batch-result"
        role="status"
        className="rounded-md bg-surface-subtle px-md py-sm font-ui text-body-sm text-on-surface shadow-card"
      >
        {t("artifactBatchDownloadStarted", {
          filename: feedback.archiveFilename ?? "",
        })}
      </div>
    );
  }
  const response = feedback.response;
  if (!response) return null;
  return (
    <div
      data-testid="artifact-batch-result"
      role="status"
      className="flex flex-col gap-sm rounded-lg bg-surface-subtle p-md shadow-card"
    >
      <div
        data-testid="artifact-batch-summary"
        className="font-ui text-label-md text-on-surface tabular-nums"
      >
        {t("artifactBatchSummary", {
          succeeded: response.succeeded,
          failed: response.failed,
          skipped: response.skipped,
        })}
      </div>
      <ul className="flex max-h-dropdown-list flex-col gap-xs overflow-y-auto">
        {response.items.map((item) => {
          const label = feedback.labels[item.artifact_id] ?? item.artifact_id;
          return (
            <li
              key={item.artifact_id}
              data-testid="artifact-batch-result-item"
              data-status={item.status}
              className="flex flex-wrap items-center justify-between gap-sm rounded-md bg-surface px-sm py-2xs font-ui text-body-sm text-on-surface shadow-pill"
            >
              <span className="min-w-none truncate">{label}</span>
              <span className="text-on-surface-muted">
                {resultStatusLabel(item, feedback.action, label, t)}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function ArtifactDeleteDialog({
  open,
  entries,
  pending,
  onConfirm,
  onOpenChange,
}: {
  open: boolean;
  entries: ArtifactSelectionEntry[];
  pending: boolean;
  onConfirm: () => void;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useI18n();
  return (
    <Dialog
      trigger={<span />}
      title={t("artifactBatchDeleteTitle")}
      open={open}
      onOpenChange={onOpenChange}
      closeLabel={t("wbClose")}
    >
      <div data-testid="artifact-delete-dialog" className="flex flex-col gap-md">
        <p className="font-ui text-body-md text-pretty text-on-surface tabular-nums">
          {t("artifactBatchDeleteConfirm", { count: entries.length })}
        </p>
        <ul className="flex max-h-dropdown-list flex-col gap-xs overflow-y-auto rounded-lg bg-surface-subtle p-sm shadow-card">
          {entries.map((entry) => (
            <li
              key={entry.id}
              data-testid="artifact-delete-target"
              className="truncate rounded-md bg-surface px-sm py-2xs font-ui text-body-sm text-on-surface shadow-pill"
            >
              {entry.profile_name ? `${entry.profile_name}/${entry.name}` : entry.name}
            </li>
          ))}
        </ul>
        <div className="flex justify-end gap-sm">
          <Button
            data-testid="artifact-delete-cancel"
            onClick={() => onOpenChange(false)}
          >
            {t("cancel")}
          </Button>
          <Button
            data-testid="artifact-delete-confirm"
            variant="danger"
            disabled={pending}
            onClick={onConfirm}
          >
            {t("artifactBatchDelete")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

export function ArtifactTransferDialog({
  mode,
  entries,
  excludedProfileId,
  pending,
  onConfirm,
  onClose,
}: {
  mode: "copy" | "move";
  entries: ArtifactSelectionEntry[];
  excludedProfileId?: string;
  pending: boolean;
  onConfirm: (targetProfileId: string) => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const client = useApiClient();
  const profilesQuery = useProfilesQuery(client);
  const profiles = profilesQuery.data ?? [];
  const options: SelectOption[] = profiles
    .filter((profile) => profile.id !== excludedProfileId)
    .sort((a, b) => a.display_number - b.display_number)
    .map((profile) => ({
      value: profile.id,
      label: `${profile.display_number} · ${profile.name}`,
    }));
  const [target, setTarget] = useState("");
  useEffect(() => {
    if (!target && options.length > 0) setTarget(options[0]!.value);
  }, [options, target]);

  const title =
    mode === "copy" ? t("artifactBatchCopyTitle") : t("artifactBatchMoveTitle");
  return (
    <Dialog
      trigger={<span />}
      title={title}
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      closeLabel={t("wbClose")}
    >
      <div data-testid="artifact-transfer-dialog" className="flex flex-col gap-md">
        <p className="font-ui text-body-md text-pretty text-on-surface tabular-nums">
          {mode === "copy"
            ? t("artifactBatchCopyConfirm", { count: entries.length })
            : t("artifactBatchMoveConfirm", { count: entries.length })}
        </p>
        <ul className="flex max-h-dropdown-list flex-col gap-xs overflow-y-auto rounded-lg bg-surface-subtle p-sm shadow-card">
          {entries.map((entry) => (
            <li
              key={entry.id}
              className="truncate rounded-md bg-surface px-sm py-2xs font-ui text-body-sm text-on-surface shadow-pill"
            >
              {entry.profile_name ? `${entry.profile_name}/${entry.name}` : entry.name}
            </li>
          ))}
        </ul>
        {profilesQuery.error ? (
          <Banner tone="danger" testId="artifact-transfer-error">
            <span>
              {profilesQuery.error.message || t("artifactTransferLoadFailed")}
            </span>
            <Button
              size="sm"
              data-testid="artifact-transfer-retry"
              onClick={() => void profilesQuery.refetch()}
            >
              {t("retryAction")}
            </Button>
          </Banner>
        ) : options.length > 0 ? (
          <div data-testid="artifact-transfer-target">
            <Select
              ariaLabel={t("artifactTransferTarget")}
              value={target}
              onValueChange={setTarget}
              options={options}
              placeholder={t("artifactTransferTargetPlaceholder")}
              disabled={pending}
            />
          </div>
        ) : (
          <p className="font-ui text-body-sm text-on-surface-muted">
            {profilesQuery.isLoading
              ? t("loading")
              : t("artifactTransferNoTargets")}
          </p>
        )}
        <div className="flex justify-end gap-sm">
          <Button data-testid="artifact-transfer-cancel" onClick={onClose}>
            {t("cancel")}
          </Button>
          <Button
            data-testid="artifact-transfer-confirm"
            variant="primary"
            disabled={pending || !target}
            onClick={() => onConfirm(target)}
          >
            {mode === "copy"
              ? t("artifactBatchCopy")
              : t("artifactBatchMove")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
