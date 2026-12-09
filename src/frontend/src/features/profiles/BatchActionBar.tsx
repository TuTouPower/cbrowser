import type { ReactNode } from "react";
import { useI18n } from "../../i18n";
import { Button } from "../../shared/ui";

export function BatchActionBar({
  count,
  onStart,
  onStop,
  onMove,
  moveControl,
  onDelete,
  pending,
}: {
  count: number;
  onStart: () => void;
  onStop: () => void;
  /** Only used when no moveControl is provided. */
  onMove?: () => void;
  moveControl?: ReactNode;
  onDelete: () => void;
  pending: boolean;
}) {
  const { t } = useI18n();
  return (
    <div
      data-testid="env-batch-bar"
      className="flex flex-wrap items-center gap-sm rounded-xl bg-surface-raised px-md py-sm shadow-lg tabular-nums"
    >
      <span className="font-ui text-label-md text-on-surface tabular-nums">
        {t("envSelected", { count })}
      </span>
      <Button
        data-testid="env-batch-start"
        size="sm"
        disabled={pending}
        onClick={onStart}
      >
        {t("envBatchStart")}
      </Button>
      <Button
        data-testid="env-batch-stop"
        size="sm"
        disabled={pending}
        onClick={onStop}
      >
        {t("envBatchStop")}
      </Button>
      {moveControl ?? (
        <Button
          data-testid="env-batch-move"
          size="sm"
          disabled={pending}
          onClick={onMove}
        >
          {t("envBatchMove")}
        </Button>
      )}
      <Button
        data-testid="env-batch-delete"
        size="sm"
        variant="danger"
        disabled={pending}
        onClick={onDelete}
      >
        {t("envBatchDelete")}
      </Button>
    </div>
  );
}
