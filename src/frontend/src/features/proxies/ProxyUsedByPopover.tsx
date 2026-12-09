import type { ProxyUsedByEntry } from "../../shared/api/types";
import { Popover } from "../../shared/ui";
import { useI18n } from "../../i18n";

function kindLabel(
  kind: ProxyUsedByEntry["kind"],
  t: ReturnType<typeof useI18n>["t"],
): string {
  switch (kind) {
    case "current":
      return t("proxyUsedByKindCurrent");
    case "bound":
      return t("proxyUsedByKindBound");
    case "both":
      return t("proxyUsedByKindBoth");
  }
}

export function ProxyUsedByPopover({
  entries,
  open,
  onOpenChange,
  onOpenProfile,
}: {
  /** Union detail from GET /proxies/{id}/used-by — same口径 as the count. */
  entries: ProxyUsedByEntry[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onOpenProfile: (profile: { id: string }) => void;
}) {
  const { t } = useI18n();
  // t098: each entry's observed state travels with the used-by
  // reference data itself — no separate runtime read for the dots.
  const observedById = new Map(
    entries.map((entry) => [entry.profile_id, entry.observed_state]),
  );

  return (
    <Popover
      trigger={<span />}
      open={open}
      onOpenChange={onOpenChange}
      ariaLabel={t("proxyColUsedBy")}
      contentClassName="w-(--container-dropdown-list)"
    >
      <div
        data-testid="proxy-used-by-popover"
        className="flex flex-1 flex-col gap-xs overflow-hidden"
      >
        <p className="px-xs font-ui text-label-md text-on-surface-muted tabular-nums">
          {t("proxyUsedByCount", { count: entries.length })}
        </p>
        <ul className="scroll-fade-y flex flex-1 flex-col gap-2xs overflow-y-auto">
          {entries.map((entry) => {
            const running = observedById.get(entry.profile_id) === "running";
            return (
              <li key={entry.profile_id}>
                <button
                  type="button"
                  data-testid={`proxy-used-by-item-${entry.profile_id}`}
                  onClick={() => {
                    onOpenChange(false);
                    onOpenProfile({ id: entry.profile_id });
                  }}
                  className="tactile-press flex w-full cursor-pointer items-center gap-sm rounded-md px-sm py-xs font-ui text-body-md text-on-surface transition-colors hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                >
                  <span
                    aria-hidden="true"
                    className={`size-(--component-group-chip-size) shrink-0 rounded-full ${
                      running ? "bg-success" : "bg-on-surface-muted"
                    }`}
                  />
                  <span className="truncate">{entry.name}</span>
                  <span
                    data-testid={`proxy-used-by-kind-${entry.profile_id}`}
                    className="ml-auto shrink-0 rounded-full bg-surface-subtle px-xs py-2xs font-ui text-label-sm text-on-surface-muted"
                  >
                    {kindLabel(entry.kind, t)}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </Popover>
  );
}
