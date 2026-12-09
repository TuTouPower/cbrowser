import { useI18n } from "../../i18n";
import { Button, Dialog } from "../../shared/ui";
import type { EnvironmentRow } from "./EnvironmentTable";

export interface DeleteDialogTarget {
  id: string;
  name: string;
  running: boolean;
}

export function deleteTargetsFromRows(
  rows: EnvironmentRow[],
): DeleteDialogTarget[] {
  return rows.map((row) => {
    const observed = row.runtime?.observed_state ?? "stopped";
    return {
      id: row.profile.id,
      name: row.profile.name,
      running: observed === "running" || observed === "starting",
    };
  });
}

export function DeleteEnvironmentsDialog({
  open,
  targets,
  creating,
  createError,
  onConfirm,
  onOpenChange,
}: {
  open: boolean;
  targets: DeleteDialogTarget[];
  creating: boolean;
  createError: string | null;
  onConfirm: () => void;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useI18n();
  const anyRunning = targets.some((target) => target.running);

  return (
    <Dialog
      trigger={<span />}
      title={t("envDeleteConfirmTitle")}
      open={open}
      onOpenChange={onOpenChange}
    >
      <div data-testid="env-delete-dialog" className="flex flex-col gap-md">
        <p className="font-ui text-body-md text-pretty text-on-surface tabular-nums">
          {targets.length === 1
            ? t("envDeleteConfirm", { name: targets[0]!.name })
            : t("envBatchDeleteConfirm", { count: targets.length })}
        </p>
        {anyRunning && (
          <p
            data-testid="env-delete-running-note"
            className="font-ui text-body-sm text-pretty text-on-surface-muted"
          >
            {t("envDeleteRunningNote")}
          </p>
        )}
        <ul className="flex max-h-dropdown-list flex-col gap-xs overflow-y-auto rounded-lg bg-surface-subtle p-sm shadow-card">
          {targets.map((target) => (
            <li
              key={target.id}
              data-testid={`env-delete-target-${target.id}`}
              className="truncate rounded-md bg-surface px-sm py-2xs font-ui text-body-sm text-on-surface shadow-pill"
            >
              {target.name}
            </li>
          ))}
        </ul>
        {createError && (
          <p
            data-testid="env-delete-create-error"
            className="font-ui text-body-sm text-danger"
          >
            {createError}
          </p>
        )}
        <div className="flex justify-end gap-sm">
          <Button
            data-testid="env-delete-cancel"
            onClick={() => onOpenChange(false)}
          >
            {t("cancel")}
          </Button>
          <Button
            data-testid="env-delete-accept"
            variant="danger"
            disabled={creating}
            onClick={onConfirm}
          >
            {t("envDelete")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
