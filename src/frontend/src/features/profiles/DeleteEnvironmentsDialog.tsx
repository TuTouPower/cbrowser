import { useI18n } from "../../i18n";
import { Button, Dialog } from "../../shared/ui";
import type { EnvironmentRow } from "./EnvironmentTable";

/** t111: confirmation only. The dialog closes as soon as the user
 * confirms; progress lives in the page's durable, non-blocking deletion
 * status strip and in the affected list rows. Nothing is sent before the
 * explicit confirm. */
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
      <div
        data-testid="env-delete-dialog"
        className="flex flex-col gap-md"
      >
        <p className="font-ui text-body-md text-on-surface">
          {targets.length === 1
            ? t("envDeleteConfirm", { name: targets[0]!.name })
            : t("envBatchDeleteConfirm", { count: targets.length })}
        </p>
        {anyRunning && (
          <p
            data-testid="env-delete-running-note"
            className="font-ui text-body-sm text-on-surface-muted"
          >
            {t("envDeleteRunningNote")}
          </p>
        )}
        <ul className="flex flex-col gap-xs">
          {targets.map((target) => (
            <li
              key={target.id}
              data-testid={`env-delete-target-${target.id}`}
              className="font-ui text-body-sm text-on-surface"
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
