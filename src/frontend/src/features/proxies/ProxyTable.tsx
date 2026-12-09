import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Pencil,
  Trash2,
  Zap,
} from "lucide-react";
import { useI18n } from "../../i18n";
import type { ProxyResponse } from "../../shared/api/types";
import {
  IconButton,
  MonoValue,
  ProtocolChip,
  RegionBadge,
  RollingNumber,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tooltip,
} from "../../shared/ui";
import { proxyProbeErrorLabelKey } from "../../shared/presentation";
import type { ProxySort } from "./useProxyFilters";

export interface ProxyTableProps {
  proxies: ProxyResponse[];
  onEdit: (proxy: ProxyResponse) => void;
  onDelete: (proxy: ProxyResponse) => void;
  onProbe: (proxy: ProxyResponse) => void;
  pendingProbeIds?: ReadonlySet<string>;
  probeJobRunning?: boolean;
  onUsedByClick: (proxy: ProxyResponse) => void;
  sort?: ProxySort;
  onSortChange?: (next: ProxySort) => void;
}

function usedByLabel(
  count: number,
  t: ReturnType<typeof useI18n>["t"],
): string {
  return count === 1
    ? t("proxyUsedByCountOne")
    : t("proxyUsedByCount", { count });
}

export function ProxyTable({
  proxies,
  onEdit,
  onDelete,
  onProbe,
  pendingProbeIds,
  probeJobRunning,
  onUsedByClick,
  sort,
  onSortChange,
}: ProxyTableProps) {
  const { t } = useI18n();

  const nameSortState =
    sort === "name"
      ? "ascending"
      : sort === "name_desc"
        ? "descending"
        : "none";
  const statusSortState =
    sort === "latency" || sort === "status" ? "ascending" : "none";
  const usedBySortState = sort === "used_by" ? "descending" : "none";

  const cycleNameSort = () => {
    if (!onSortChange) return;
    if (sort === "name") onSortChange("name_desc");
    else if (sort === "name_desc") onSortChange("default");
    else onSortChange("name");
  };

  const cycleStatusSort = () => {
    if (!onSortChange) return;
    if (sort === "latency") onSortChange("status");
    else if (sort === "status") onSortChange("default");
    else onSortChange("latency");
  };

  const cycleUsedBySort = () => {
    if (!onSortChange) return;
    onSortChange(sort === "used_by" ? "default" : "used_by");
  };

  return (
    <div
      data-testid="proxy-table"
      className="overflow-x-auto rounded-lg bg-surface shadow-card"
    >
      <Table className="shadow-none">
        <TableHeader>
          <TableRow>
            <TableHead aria-sort={nameSortState}>
              {onSortChange ? (
                <button
                  type="button"
                  data-testid="proxy-sort-col-name"
                  onClick={cycleNameSort}
                  className="tactile-press inline-flex cursor-pointer items-center gap-xs rounded-sm font-mono text-mono-caps uppercase text-on-surface-muted hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
                >
                  <span>{t("proxyColName")}</span>
                  {sort === "name" ? (
                    <ArrowUp
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) shrink-0 text-accent"
                    />
                  ) : sort === "name_desc" ? (
                    <ArrowDown
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) shrink-0 text-accent"
                    />
                  ) : (
                    <ArrowUpDown
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) shrink-0"
                    />
                  )}
                </button>
              ) : (
                t("proxyColName")
              )}
            </TableHead>
            <TableHead>{t("proxyColScheme")}</TableHead>
            <TableHead>{t("proxyColAddress")}</TableHead>
            <TableHead>{t("proxyColCountry")}</TableHead>
            <TableHead>{t("proxyColCity")}</TableHead>
            <TableHead aria-sort={statusSortState}>
              {onSortChange ? (
                <button
                  type="button"
                  data-testid="proxy-sort-col-status"
                  onClick={cycleStatusSort}
                  className="tactile-press inline-flex cursor-pointer items-center gap-xs rounded-sm font-mono text-mono-caps uppercase text-on-surface-muted hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
                >
                  <span>{t("proxyColStatus")}</span>
                  {sort === "latency" || sort === "status" ? (
                    <ArrowUp
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) shrink-0 text-accent"
                    />
                  ) : (
                    <ArrowUpDown
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) shrink-0"
                    />
                  )}
                </button>
              ) : (
                t("proxyColStatus")
              )}
            </TableHead>
            <TableHead aria-sort={usedBySortState}>
              {onSortChange ? (
                <button
                  type="button"
                  data-testid="proxy-sort-col-used-by"
                  onClick={cycleUsedBySort}
                  className="tactile-press inline-flex cursor-pointer items-center gap-xs rounded-sm font-mono text-mono-caps uppercase text-on-surface-muted hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
                >
                  <span>{t("proxyColUsedBy")}</span>
                  {sort === "used_by" ? (
                    <ArrowDown
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) shrink-0 text-accent"
                    />
                  ) : (
                    <ArrowUpDown
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) shrink-0"
                    />
                  )}
                </button>
              ) : (
                t("proxyColUsedBy")
              )}
            </TableHead>
            <TableHead>{t("proxyColActions")}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {proxies.map((proxy) => {
            const id = proxy.id;
            const blocked = proxy.used_by_count > 0;
            const isTesting =
              probeJobRunning === true ||
              proxy.observation_status === "pending" ||
              pendingProbeIds?.has(proxy.id) === true;
            const count = proxy.used_by_count;
            const label = usedByLabel(count, t);

            return (
              <TableRow key={id} data-testid={`proxy-row-${id}`}>
                <TableCell>
                  <div className="flex items-center gap-xs">
                    <span className="truncate font-ui text-body-md text-on-surface">
                      {proxy.name}
                    </span>
                    {proxy.notes && (
                      <Tooltip content={proxy.notes}>
                        <span
                          data-testid={`proxy-note-trigger-${id}`}
                          aria-label={proxy.notes}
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
                </TableCell>
                <TableCell>
                  <ProtocolChip protocol={proxy.scheme} />
                </TableCell>
                <TableCell>
                  <MonoValue>{`${proxy.host}:${proxy.port}`}</MonoValue>
                </TableCell>
                <TableCell>
                  {proxy.country_code ? (
                    <RegionBadge
                      code={proxy.country_code}
                      name={proxy.country_name}
                      unknownLabel={t("regionUnknown")}
                    />
                  ) : (
                    <span className="font-ui text-body-sm text-on-surface">
                      {"—"}
                    </span>
                  )}
                </TableCell>
                <TableCell>
                  <span className="font-ui text-body-sm text-on-surface">
                    {proxy.city ?? "—"}
                  </span>
                </TableCell>
                <TableCell>
                  {proxy.observation_status === "pending" ? (
                    <span className="font-ui text-body-sm text-on-surface-muted">
                      {t("proxyStatusPending")}
                    </span>
                  ) : proxy.observation_status === "ok" ? (
                    <span
                      data-testid={`proxy-status-${id}`}
                      className="font-ui text-body-sm text-success tabular-nums"
                    >
                      {proxy.latency_ms != null ? (
                        <RollingNumber
                          value={proxy.latency_ms}
                          format={{ useGrouping: false }}
                          suffix="ms"
                        />
                      ) : (
                        t("proxyAvailable")
                      )}
                    </span>
                  ) : proxy.observation_status === "failed" ? (
                    <span
                      data-testid={`proxy-status-${id}`}
                      className="font-ui text-body-sm text-danger"
                      title={proxy.observation_error_code ?? undefined}
                    >
                      {t(proxyProbeErrorLabelKey(proxy.observation_error_code))}
                    </span>
                  ) : (
                    <span className="font-ui text-body-sm text-on-surface-muted">
                      {t("proxyStatusUnknown")}
                    </span>
                  )}
                </TableCell>
                <TableCell>
                  {count === 0 ? (
                    <span
                      data-testid={`proxy-used-by-${id}`}
                      className="font-ui text-body-sm text-on-surface-muted tabular-nums"
                    >
                      {label}
                    </span>
                  ) : (
                    <button
                      type="button"
                      data-testid={`proxy-used-by-${id}`}
                      onClick={() => onUsedByClick(proxy)}
                      className="tactile-press rounded-sm font-ui text-body-sm text-accent tabular-nums hover:underline focus-visible:outline-2 focus-visible:outline-focus"
                    >
                      {label}
                    </button>
                  )}
                </TableCell>
                <TableCell>
                  <div className="flex flex-wrap items-center gap-xs">
                    <IconButton
                      data-testid={`proxy-probe-${id}`}
                      label={t("proxyProbe")}
                      disabled={isTesting}
                      onClick={() => onProbe(proxy)}
                    >
                      <Zap
                        aria-hidden="true"
                        className="size-(--component-icon-md-size) shrink-0"
                      />
                    </IconButton>
                    <IconButton
                      data-testid={`proxy-edit-${id}`}
                      label={t("proxyEdit")}
                      onClick={() => onEdit(proxy)}
                    >
                      <Pencil
                        aria-hidden="true"
                        className="size-(--component-icon-md-size) shrink-0"
                      />
                    </IconButton>
                    {blocked ? (
                      <Tooltip content={t("proxyDeleteBlocked")}>
                        <span className="relative inline-flex items-center gap-xs">
                          <IconButton
                            variant="danger"
                            data-testid={`proxy-delete-${id}`}
                            label={t("proxyDelete")}
                            disabled
                          >
                            <Trash2
                              aria-hidden="true"
                              className="size-(--component-icon-md-size) shrink-0"
                            />
                          </IconButton>
                          <span
                            data-testid={`proxy-delete-blocked-${id}`}
                            className="sr-only"
                          >
                            {t("proxyDeleteBlocked")}
                          </span>
                        </span>
                      </Tooltip>
                    ) : (
                      <IconButton
                        variant="danger"
                        data-testid={`proxy-delete-${id}`}
                        label={t("proxyDelete")}
                        onClick={() => onDelete(proxy)}
                      >
                        <Trash2
                          aria-hidden="true"
                          className="size-(--component-icon-md-size) shrink-0"
                        />
                      </IconButton>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}
