import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { motion } from "motion/react";
import { AlertCircle, Pencil, Trash2, Zap } from "lucide-react";
import { useI18n } from "../../i18n";
import { ApiError } from "../../shared/api/client";
import { useApiClient } from "../../shared/api/client_context";
import type {
  ProxyProbeJob,
  ProxyProbeJobAccepted,
  ProxyProbeJobRequest,
  ProxyResponse,
  ProxyUsedByEntry,
} from "../../shared/api/types";
import {
  Banner,
  Button,
  CollectionPagination,
  EASE_OUT_QUINT,
  EmptyState,
  IconButton,
  MonoValue,
  Presence,
  ProtocolChip,
  RegionBadge,
  RollingNumber,
  SPRING_SNAPPY,
  Tooltip,
  useClampedCollectionPage,
  usePersistentPageSize,
  useToast,
} from "../../shared/ui";
import {
  proxyProbeErrorLabelKey,
  regionFlagEmoji,
  sortCityCandidates,
  sortCountryCandidates,
} from "../../shared/presentation";
import {
  useDeleteProxyMutation,
  useProbeJobQuery,
  useProxiesCollectionQuery,
  useProxyCountriesQuery,
  useSubmitProbeJobMutation,
} from "../profiles/useProfilesQuery";
import { ProxyFormDialog } from "./ProxyFormDialog";
import { ProxyListToolbar } from "./ProxyListToolbar";
import { ProxyTable } from "./ProxyTable";
import { ProxyUsedByPopover } from "./ProxyUsedByPopover";
import { useProxyFilters, type ProxyFilters } from "./useProxyFilters";
import { useProxyLayout } from "./useProxyLayout";

export function filterProxies(
  proxies: ProxyResponse[],
  filters: Pick<ProxyFilters, "q" | "scheme" | "country" | "city"> &
    Partial<Pick<ProxyFilters, "status">>,
): ProxyResponse[] {
  const q = filters.q.trim().toLowerCase();
  return proxies.filter((proxy) => {
    if (filters.scheme !== "all" && proxy.scheme !== filters.scheme) {
      return false;
    }
    if (
      filters.status &&
      filters.status !== "all" &&
      proxy.observation_status !== filters.status
    ) {
      return false;
    }
    if (filters.country !== "all") {
      const country = (proxy.country_name || proxy.country_code || "").trim();
      if (country !== filters.country) return false;
    }
    if (filters.city !== "all") {
      const city = (proxy.city || "").trim();
      if (city !== filters.city) return false;
    }
    if (!q) return true;
    return [
      proxy.name,
      proxy.host,
      proxy.country_name ?? "",
      proxy.city ?? "",
      proxy.region_label ?? "",
    ].some((value) => value.toLowerCase().includes(q));
  });
}

function proxyInUseCount(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  if (error.errorCode !== "proxy_in_use") return null;
  const data = error.data as { details?: unknown } | null | undefined;
  for (const candidate of [error.details, data?.details]) {
    if (
      candidate &&
      typeof candidate === "object" &&
      !Array.isArray(candidate)
    ) {
      const usedByCount = (candidate as { used_by_count?: unknown })
        .used_by_count;
      if (typeof usedByCount === "number") return usedByCount;
    }
  }
  return null;
}

function ProxyStatusText({ proxy }: { proxy: ProxyResponse }) {
  const { t } = useI18n();
  if (proxy.observation_status === "pending") {
    return (
      <span className="font-ui text-body-sm text-on-surface-muted">
        {t("proxyStatusPending")}
      </span>
    );
  }
  if (proxy.observation_status === "ok") {
    return (
      <span className="font-ui text-body-sm text-success tabular-nums">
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
    );
  }
  if (proxy.observation_status === "failed") {
    return (
      <span
        className="font-ui text-body-sm text-danger"
        title={proxy.observation_error_code ?? undefined}
      >
        {t(proxyProbeErrorLabelKey(proxy.observation_error_code))}
      </span>
    );
  }
  return (
    <span className="font-ui text-body-sm text-on-surface-muted">
      {t("proxyStatusUnknown")}
    </span>
  );
}

function usedByLabel(
  count: number,
  t: ReturnType<typeof useI18n>["t"],
): string {
  return count === 1
    ? t("proxyUsedByCountOne")
    : t("proxyUsedByCount", { count });
}

function probeJobStatusText(
  job: ProxyProbeJob,
  t: ReturnType<typeof useI18n>["t"],
): string {
  if (job.state === "running") {
    return t("proxyProbeJobProgress", {
      processed: job.processed,
      total: job.total,
    });
  }
  const ok = job.total - job.failed;
  if (job.failed === 0) {
    return t("proxyProbeJobDone", { ok, total: job.total });
  }
  if (job.failed >= job.total) {
    return t("proxyProbeJobAllFailed", { count: job.failed });
  }
  return t("proxyProbeJobPartial", { ok, failed: job.failed });
}

export function ProxyListPage() {
  const { t } = useI18n();
  const client = useApiClient();
  const navigate = useNavigate();
  const toast = useToast();
  const { filters, setFilter, setFilters } = useProxyFilters();
  const [layout, setLayout] = useProxyLayout();
  const [pageSize, setPageSize] = usePersistentPageSize(
    "cbrowser.proxies.page_size",
    50,
  );
  const [page, setPage] = useState(1);
  useEffect(() => {
    setPage(1);
  }, [
    filters.q,
    filters.scheme,
    filters.country,
    filters.city,
    filters.status,
    filters.sort,
    pageSize,
  ]);
  const proxiesQuery = useProxiesCollectionQuery(
    {
      search: filters.q || undefined,
      scheme: filters.scheme === "all" ? undefined : filters.scheme,
      country_code: filters.country === "all" ? undefined : filters.country,
      city: filters.city === "all" ? undefined : filters.city,
      status: filters.status === "all" ? undefined : filters.status,
      sort: filters.sort,
      page,
      page_size: pageSize,
    },
    client,
  );
  const countriesQuery = useProxyCountriesQuery(client);
  const proxies = proxiesQuery.data?.items ?? [];
  const total = proxiesQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = useClampedCollectionPage(page, totalPages, setPage);
  const clampingPage = safePage !== page;
  const showPageLoading =
    proxiesQuery.isPending ||
    (clampingPage && proxies.length === 0) ||
    (proxiesQuery.isFetching && proxies.length === 0 && !proxiesQuery.error);
  const ranges = countriesQuery.data ?? [];
  const deleteMutation = useDeleteProxyMutation(client);
  const submitProbeJob = useSubmitProbeJobMutation(client);

  const [activeJobId, setActiveJobId] = useState<string | null>(() => {
    try {
      return sessionStorage.getItem("proxyProbeActiveJobId") ?? null;
    } catch {
      return null;
    }
  });
  const setProbeJobId = useCallback((id: string | null) => {
    setActiveJobId(id);
    try {
      if (id) sessionStorage.setItem("proxyProbeActiveJobId", id);
      else sessionStorage.removeItem("proxyProbeActiveJobId");
    } catch {
      /* storage unavailable: in-memory state still works */
    }
  }, []);
  const activeJob = useProbeJobQuery(activeJobId, true, client).data;
  useEffect(() => {
    if (activeJob?.state === "done") {
      setProbeJobId(null);
    }
  }, [activeJob?.state, setProbeJobId]);
  const probeJobRunning = activeJob?.state === "running";
  const pendingProbeIds = useMemo(
    () =>
      new Set(
        activeJob?.members
          .filter((member) => member.state === "pending")
          .map((member) => member.proxy_id) ?? [],
      ),
    [activeJob],
  );
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<ProxyResponse | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ProxyResponse | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [usedByTarget, setUsedByTarget] = useState<{
    proxy: ProxyResponse;
    entries: ProxyUsedByEntry[];
  } | null>(null);

  const countryOptions = useMemo(
    () =>
      sortCountryCandidates(ranges).map((range) => {
        const flag = regionFlagEmoji(range.country_code);
        const name = range.country_name || range.country_code;
        return {
          value: range.country_code,
          label: flag ? `${flag} ${name}` : name,
        };
      }),
    [ranges],
  );

  const cityOptions = useMemo(() => {
    const cities = new Set<string>();
    for (const range of ranges) {
      if (filters.country !== "all" && range.country_code !== filters.country) {
        continue;
      }
      for (const city of range.cities) cities.add(city);
    }
    return sortCityCandidates(cities).map((value) => ({ value, label: value }));
  }, [ranges, filters.country]);

  const visible = proxies;
  const loadError = proxiesQuery.isError
    ? (proxiesQuery.error?.message ?? t("runtimeStateUnknown"))
    : null;

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };

  const openEdit = (proxy: ProxyResponse) => {
    setEditing(proxy);
    setFormOpen(true);
  };

  const requestDelete = (proxy: ProxyResponse) => {
    setDeleteError(null);
    setDeleteTarget(proxy);
  };

  const cancelDelete = () => {
    setDeleteTarget(null);
    setDeleteError(null);
  };

  const confirmDelete = () => {
    if (!deleteTarget) return;
    deleteMutation.mutate(deleteTarget.id, {
      onSuccess: () => {
        toast.show(t("proxyDeleteSuccess"));
        setDeleteTarget(null);
        setDeleteError(null);
      },
      onError: (error: Error) => {
        const count = proxyInUseCount(error);
        setDeleteError(
          count === null ? error.message : t("proxyInUse", { count }),
        );
        setDeleteTarget(null);
      },
    });
  };

  const onProbeSubmitted = (accepted: ProxyProbeJobAccepted) => {
    setProbeJobId(accepted.job_id);
    toast.show(t("proxyProbeSubmitted", { count: accepted.total }));
  };

  const handleProbe = (proxy: ProxyResponse) => {
    if (probeJobRunning) return;
    submitProbeJob.mutate(
      { proxy_ids: [proxy.id] },
      {
        onSuccess: onProbeSubmitted,
        onError: (error: Error) => {
          toast.show(`${t("proxyProbeFailed")}: ${error.message}`);
        },
      },
    );
  };

  const handleProbeAll = () => {
    if (visible.length === 0 || probeJobRunning) return;
    const input: ProxyProbeJobRequest = {
      filters: {
        search: filters.q || undefined,
        country_code: filters.country === "all" ? undefined : filters.country,
        city: filters.city === "all" ? undefined : filters.city,
        scheme: filters.scheme === "all" ? undefined : filters.scheme,
        status: filters.status === "all" ? undefined : filters.status,
      },
    };
    submitProbeJob.mutate(input, {
      onSuccess: onProbeSubmitted,
      onError: (error: Error) => {
        toast.show(`${t("proxyProbeFailed")}: ${error.message}`);
      },
    });
  };

  const handleUsedByClick = async (proxy: ProxyResponse) => {
    if (proxy.used_by_count === 0) return;
    try {
      const detail = await client.proxies.getUsedBy(proxy.id);
      if (detail.entries.length === 1) {
        navigate(
          `/profiles/${encodeURIComponent(detail.entries[0]!.profile_id)}/config`,
        );
      } else if (detail.entries.length > 1) {
        setUsedByTarget({ proxy, entries: detail.entries });
      }
    } catch {
      toast.show(t("proxyUsedByLoadFailed"));
    }
  };

  const onUsedBySingle = (profile: { id: string }) => {
    navigate(`/profiles/${encodeURIComponent(profile.id)}/config`);
  };

  const onCountryChange = (value: string) => {
    setFilters({ country: value, city: "all" });
  };

  return (
    <div
      data-testid="proxy-list-page"
      className="flex flex-1 flex-col gap-lg p-lg"
    >
      <ProxyListToolbar
        query={filters.q}
        onQueryChange={(value) => setFilter("q", value)}
        scheme={filters.scheme}
        onSchemeChange={(value) => setFilter("scheme", value)}
        country={filters.country}
        onCountryChange={onCountryChange}
        countries={countryOptions}
        city={filters.city}
        onCityChange={(value) => setFilter("city", value)}
        cities={cityOptions}
        status={filters.status}
        onStatusChange={(value) => setFilter("status", value)}
        sort={filters.sort}
        onSortChange={(value) => setFilter("sort", value)}
        layout={layout}
        onLayoutChange={setLayout}
        onProbeAll={() => handleProbeAll()}
        probingAll={probeJobRunning}
        onAdd={openCreate}
      />

      <Presence initial={false}>
        {activeJob ? (
          <motion.div
            key="proxy-probe-status"
            initial={{ opacity: 0, y: -6, filter: "blur(3px)" }}
            animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
            exit={{
              opacity: 0,
              y: -4,
              filter: "blur(2px)",
              transition: { duration: 0.13, ease: EASE_OUT_QUINT },
            }}
            transition={SPRING_SNAPPY}
            data-testid="proxy-probe-status"
            className="rounded-lg bg-surface px-md py-sm font-ui text-body-sm text-on-surface shadow-card tabular-nums"
          >
            {probeJobStatusText(activeJob, t)}
          </motion.div>
        ) : null}
      </Presence>

      <Presence initial={false}>
        {loadError ? (
          <motion.div
            key="proxy-list-load-error"
            initial={{ opacity: 0, y: -6, filter: "blur(3px)" }}
            animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
            exit={{
              opacity: 0,
              y: -4,
              filter: "blur(2px)",
              transition: { duration: 0.13, ease: EASE_OUT_QUINT },
            }}
            transition={SPRING_SNAPPY}
          >
            <Banner tone="danger" testId="proxy-list-load-error">
              <span>{loadError}</span>
              <Button
                size="sm"
                data-testid="proxy-list-retry"
                onClick={() => void proxiesQuery.refetch()}
              >
                {t("retryAction")}
              </Button>
            </Banner>
          </motion.div>
        ) : null}
      </Presence>

      <Presence initial={false}>
        {deleteError ? (
          <motion.div
            key="proxy-list-error"
            initial={{ opacity: 0, y: -6, filter: "blur(3px)" }}
            animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
            exit={{
              opacity: 0,
              y: -4,
              filter: "blur(2px)",
              transition: { duration: 0.13, ease: EASE_OUT_QUINT },
            }}
            transition={SPRING_SNAPPY}
          >
            <Banner
              tone="danger"
              testId="proxy-list-error"
              onDismiss={() => setDeleteError(null)}
            >
              {deleteError}
            </Banner>
          </motion.div>
        ) : null}
      </Presence>

      <Presence initial={false}>
        {deleteTarget ? (
          <motion.div
            key="proxy-delete-banner"
            initial={{ opacity: 0, y: -6, scale: 0.98, filter: "blur(3px)" }}
            animate={{ opacity: 1, y: 0, scale: 1, filter: "blur(0px)" }}
            exit={{
              opacity: 0,
              y: -4,
              scale: 0.98,
              filter: "blur(2px)",
              transition: { duration: 0.13, ease: EASE_OUT_QUINT },
            }}
            transition={SPRING_SNAPPY}
            data-testid="proxy-delete-banner"
            className="flex flex-col gap-sm"
          >
            <Banner tone="danger">
              {`${t("proxyConfirmDelete")} · ${deleteTarget.name}`}
            </Banner>
            <div className="flex flex-wrap items-center gap-sm">
              <Button
                data-testid="proxy-delete-confirm"
                size="sm"
                variant="danger"
                onClick={confirmDelete}
              >
                {t("proxyConfirmDelete")}
              </Button>
              <Button
                data-testid="proxy-delete-cancel"
                size="sm"
                onClick={cancelDelete}
              >
                {t("proxyCancel")}
              </Button>
            </div>
          </motion.div>
        ) : null}
      </Presence>

      {showPageLoading ? (
        <p className="font-ui text-body-md text-on-surface-muted">
          {t("loading")}
        </p>
      ) : loadError && visible.length === 0 ? (
        <p
          data-testid="proxy-list-empty-error"
          className="font-ui text-body-sm text-danger"
        >
          {loadError}
        </p>
      ) : visible.length === 0 ? (
        <EmptyState title={t("proxyEmpty")} />
      ) : layout === "card" ? (
        <div
          data-testid="proxy-card-grid"
          className="grid grid-cols-1 gap-md md:grid-cols-2 lg:grid-cols-3"
        >
          <Presence mode="popLayout" initial={false}>
            {visible.map((proxy) => {
              const id = proxy.id;
              const blocked = proxy.used_by_count > 0;
              const isTesting =
                probeJobRunning ||
                proxy.observation_status === "pending" ||
                pendingProbeIds.has(id);
              const count = proxy.used_by_count;
              return (
                <motion.div
                  key={id}
                  layout="position"
                  initial={{ opacity: 0, scale: 0.97, filter: "blur(3px)" }}
                  animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
                  exit={{
                    opacity: 0,
                    scale: 0.96,
                    filter: "blur(3px)",
                    transition: { duration: 0.14, ease: EASE_OUT_QUINT },
                  }}
                  transition={SPRING_SNAPPY}
                  data-testid={`proxy-card-${id}`}
                  className="flex flex-col justify-between gap-sm rounded-lg bg-surface p-md shadow-card transition-[box-shadow,background-color] duration-150 ease-out-quint hover:shadow-lg"
                >
                  <div className="flex items-start justify-between gap-sm">
                    <div className="flex min-w-none items-center gap-xs">
                      <span className="truncate font-ui text-body-md text-on-surface">
                        {proxy.name}
                      </span>
                      {proxy.notes && (
                        <Tooltip content={proxy.notes}>
                          <span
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
                    <ProtocolChip protocol={proxy.scheme} />
                  </div>
                  <MonoValue className="truncate">{`${proxy.host}:${proxy.port}`}</MonoValue>
                  <div className="flex flex-wrap items-center gap-sm">
                    {proxy.country_code ? (
                      <RegionBadge
                        code={proxy.country_code}
                        name={proxy.country_name}
                        unknownLabel={t("regionUnknown")}
                      />
                    ) : null}
                    <span className="font-ui text-body-sm text-on-surface-muted">
                      {proxy.city ?? "—"}
                    </span>
                    <ProxyStatusText proxy={proxy} />
                  </div>
                  <div className="flex items-center justify-between gap-sm border-t border-outline pt-sm">
                    {count === 0 ? (
                      <span
                        data-testid={`proxy-used-by-${id}`}
                        className="font-ui text-body-sm text-on-surface-muted tabular-nums"
                      >
                        {usedByLabel(count, t)}
                      </span>
                    ) : (
                      <button
                        type="button"
                        data-testid={`proxy-used-by-${id}`}
                        onClick={() => void handleUsedByClick(proxy)}
                        className="tactile-press rounded-sm font-ui text-body-sm text-accent tabular-nums hover:underline focus-visible:outline-2 focus-visible:outline-focus"
                      >
                        {usedByLabel(count, t)}
                      </button>
                    )}
                    <div className="flex items-center gap-xs">
                      <IconButton
                        data-testid={`proxy-probe-${id}`}
                        label={t("proxyProbe")}
                        disabled={isTesting}
                        onClick={() => handleProbe(proxy)}
                      >
                        <Zap
                          aria-hidden="true"
                          className="size-(--component-icon-sm-size) shrink-0"
                        />
                      </IconButton>
                      <IconButton
                        data-testid={`proxy-edit-${id}`}
                        label={t("proxyEdit")}
                        onClick={() => openEdit(proxy)}
                      >
                        <Pencil
                          aria-hidden="true"
                          className="size-(--component-icon-sm-size) shrink-0"
                        />
                      </IconButton>
                      <IconButton
                        variant="danger"
                        data-testid={`proxy-delete-${id}`}
                        label={t("proxyDelete")}
                        disabled={blocked}
                        onClick={() => requestDelete(proxy)}
                      >
                        <Trash2
                          aria-hidden="true"
                          className="size-(--component-icon-sm-size) shrink-0"
                        />
                      </IconButton>
                    </div>
                  </div>
                </motion.div>
              );
            })}
          </Presence>
        </div>
      ) : (
        <ProxyTable
          proxies={visible}
          onEdit={openEdit}
          onDelete={requestDelete}
          onProbe={handleProbe}
          pendingProbeIds={pendingProbeIds}
          probeJobRunning={probeJobRunning}
          onUsedByClick={(proxy) => void handleUsedByClick(proxy)}
          sort={filters.sort}
          onSortChange={(next) => setFilter("sort", next)}
        />
      )}

      {total > 0 && (
        <div
          data-testid="proxy-bottom-dock"
          className="sticky bottom-none z-20 bg-background pt-xs"
        >
          <CollectionPagination
            testIdPrefix="proxy-list"
            page={safePage}
            totalPages={totalPages}
            total={total}
            pageSize={pageSize}
            onPageChange={setPage}
            onPageSizeChange={(next) => {
              setPageSize(next);
              setPage(1);
            }}
          />
        </div>
      )}

      <ProxyFormDialog
        open={formOpen}
        onOpenChange={setFormOpen}
        proxy={editing}
      />

      {usedByTarget && (
        <ProxyUsedByPopover
          entries={usedByTarget.entries}
          open={usedByTarget.entries.length > 0}
          onOpenChange={(open) => {
            if (!open) setUsedByTarget(null);
          }}
          onOpenProfile={onUsedBySingle}
        />
      )}
    </div>
  );
}
