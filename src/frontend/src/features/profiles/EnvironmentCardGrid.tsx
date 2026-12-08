import { EnvironmentCard } from "./EnvironmentCard";
import type {
  DeletionRowStatus,
  EnvironmentAction,
  EnvironmentRow,
} from "./EnvironmentTable";

export function EnvironmentCardGrid({
  rows,
  selected,
  onToggle,
  onAction,
  previewCapturedAtById,
  onApplyConfig,
  applyPendingId,
  deletionStatusById,
  runnablePlatforms,
}: {
  rows: EnvironmentRow[];
  selected: Set<string>;
  onToggle: (id: string, checked: boolean) => void;
  onAction: (action: EnvironmentAction, row: EnvironmentRow) => void;
  previewCapturedAtById?: Map<string, string | null>;
  onApplyConfig: (id: string) => void;
  applyPendingId?: string | null;
  deletionStatusById?: Map<string, DeletionRowStatus>;
  runnablePlatforms?: readonly string[];
}) {
  return (
    <div
      data-testid="env-card-grid"
      className="grid grid-cols-1 gap-lg sm:grid-cols-2 lg:grid-cols-3"
    >
      {rows.map((row) => (
        <EnvironmentCard
          key={row.profile.id}
          row={row}
          selected={selected.has(row.profile.id)}
          onToggle={onToggle}
          onAction={onAction}
          previewCapturedAt={
            previewCapturedAtById?.get(row.profile.id) ?? null
          }
          onApplyConfig={onApplyConfig}
          applyPending={applyPendingId === row.profile.id}
          deletionStatus={deletionStatusById?.get(row.profile.id)}
          runnable={
            runnablePlatforms === undefined ||
            runnablePlatforms.includes(
              row.profile.fingerprint_platform ?? "windows",
            )
          }
        />
      ))}
    </div>
  );
}
