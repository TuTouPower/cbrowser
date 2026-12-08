import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import type {
  ProfileCollectionItem,
  ProfileRuntimeResponse,
} from "../../shared/api/types";
import {
  Banner,
  Button,
  CollectionPagination,
  usePersistentPageSize,
  useToast,
} from "../../shared/ui";
import { BatchActionBar } from "./BatchActionBar";
import {
  DeleteEnvironmentsDialog,
  deleteTargetsFromRows,
  type DeleteDialogTarget,
} from "./DeleteEnvironmentsDialog";
import { EnvironmentCardGrid } from "./EnvironmentCardGrid";
import { EnvironmentEmptyState } from "./EnvironmentEmptyState";
import { EnvironmentListToolbar } from "./EnvironmentListToolbar";
import {
  EnvironmentTable,
  type DeletionRowStatus,
  type EnvironmentAction,
  type EnvironmentRow,
} from "./EnvironmentTable";
import { useDeletionSessions } from "./useDeletionSessions";
import { GroupManagerDialog } from "./GroupManagerDialog";
import { MoveGroupMenu } from "./MoveGroupMenu";
import { ProfileCreateDialog } from "./ProfileCreateDialog";
import { ProfileEditDialog } from "./ProfileEditDialog";
import { ChromeImportDialog } from "./ChromeImportDialog";
import { useBatchActions } from "./useBatchActions";
import {
  isFiltered,
  useEnvironmentFilters,
} from "./useEnvironmentFilters";
import { useEnvironmentLayout } from "./useEnvironmentLayout";
import {
  useApplyConfigRestart,
  useDuplicateProfileMutation,
  useGroupCandidatesQuery,
  useGroupQuery,
  useProfilesCollectionQuery,
  useProfileBatchJobQuery,
  useProxyCandidatesQuery,
  useProxyQuery,
  useSetDesiredStateMutation,
  useStopProfileMutation,
  useActivateProfileMutation,
  useCapturePreviewMutation,
} from "./useProfilesQuery";
import { useDesktopCapabilities } from "../desktop/useDesktopCapabilities";

/** t098: build the row runtime view from the collection row's own
 * runtime projection — the list never issues a per-profile runtime
 * request, and a row without a projection stays runtime-less (the
 * explicit unknown), never a synthesized state. */
function projectionToRuntime(
  item: ProfileCollectionItem,
): ProfileRuntimeResponse | undefined {
  const projection = item.runtime;
  if (!projection) return undefined;
  return {
    profile_id: item.id,
    display_number: item.display_number,
    desired_state: projection.desired_state,
    observed_state: projection.observed_state,
    runtime_instance_id: projection.runtime_instance_id ?? null,
    config_version: projection.config_version,
    config_pending: projection.config_pending,
    state_revision: projection.state_revision,
    failure_count: projection.failure_count,
    restart_blocked: projection.restart_blocked,
    last_exit_event_id: null,
    last_started_at: projection.last_started_at,
    last_stopped_at: projection.last_stopped_at,
    preview_captured_at: projection.preview_captured_at ?? null,
    last_coordinator_error: projection.last_coordinator_error,
    updated_at: projection.updated_at,
  };
}

export function EnvironmentListPage() {
  const { t } = useI18n();
  const client = useApiClient();
  const navigate = useNavigate();
  const toast = useToast();
  const { filters, setFilter, clearFilters } = useEnvironmentFilters();
  const [layout, setLayout] = useEnvironmentLayout();
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [pageSize, setPageSize] = usePersistentPageSize(
    "cbrowser.environments.page_size",
    50,
  );
  // Server-side paging; the page resets whenever any filter or pageSize
  // changes, so a filtered view never strands on an empty page. Header
  // select-all below is page-scoped by definition.
  const [page, setPage] = useState(1);
  useEffect(() => {
    setPage(1);
  }, [
    filters.q,
    filters.status,
    filters.group,
    filters.platform,
    filters.proxy,
    filters.sort,
    pageSize,
  ]);
  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [editingRow, setEditingRow] = useState<EnvironmentRow | null>(null);
  const [groupsOpen, setGroupsOpen] = useState(false);
  // t078: single/batch deletion share one centered modal; the target
  // set is frozen here when the dialog opens.
  const [deleteTargets, setDeleteTargets] =
    useState<DeleteDialogTarget[] | null>(null);

  const profilesQuery = useProfilesCollectionQuery(
    {
      search: filters.q || undefined,
      group_id: filters.group === "all" ? undefined : filters.group,
      proxy_id: filters.proxy === "all" ? undefined : filters.proxy,
      status: filters.status === "all" ? undefined : filters.status,
      platform: filters.platform === "all" ? undefined : filters.platform,
      sort: filters.sort === "manual" ? "default" : filters.sort,
      page,
      page_size: pageSize,
    },
    client,
  );
  // t076 review f006: filter options and the move menu read the
  // bounded candidate endpoints, never the whole group/proxy tables.
  // The selected filter value is fetched on its own when it falls
  // outside the first candidate page (e.g. a bookmarked filter URL),
  // so the select keeps showing it.
  const groupsQuery = useGroupCandidatesQuery("", 50, client);
  const proxiesQuery = useProxyCandidatesQuery("", 50, client);
  const selectedGroupId =
    filters.group !== "all" && filters.group !== "ungrouped"
      ? filters.group
      : null;
  const selectedProxyId =
    filters.proxy !== "all" && filters.proxy !== "direct"
      ? filters.proxy
      : null;
  const selectedGroupQuery = useGroupQuery(selectedGroupId, client);
  const selectedProxyQuery = useProxyQuery(selectedProxyId, client);
  const profiles = profilesQuery.data?.items ?? [];
  const total = profilesQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const groups = [
    ...(groupsQuery.data ?? []),
    ...(selectedGroupQuery.data &&
    !(groupsQuery.data ?? []).some(
      (item) => item.id === selectedGroupQuery.data!.id,
    )
      ? [selectedGroupQuery.data]
      : []),
  ];
  const proxies = [
    ...(proxiesQuery.data ?? []),
    ...(selectedProxyQuery.data &&
    !(proxiesQuery.data ?? []).some(
      (item) => item.id === selectedProxyQuery.data!.id,
    )
      ? [selectedProxyQuery.data]
      : []),
  ];
  const runtimeById = new Map<string, ProfileRuntimeResponse | undefined>();
  profiles.forEach((item) => {
    runtimeById.set(item.id, projectionToRuntime(item));
  });

  const previewCapturedAtById = new Map<string, string | null>();
  profiles.forEach((item) => {
    previewCapturedAtById.set(
      item.id,
      runtimeById.get(item.id)?.preview_captured_at ?? null,
    );
  });

  // t076 AC-001: search/filter/sort already ran server-side against the
  // full set; the rows below are exactly the current page.
  // t076 review f006: the row's group/proxy names travel with the
  // collection page — no whole-table lookup to name a row.
  const visibleRows: EnvironmentRow[] = profiles.map((item) => ({
    profile: item,
    runtime: runtimeById.get(item.id),
    group:
      item.group_id && item.group_name
        ? {
            id: item.group_id,
            name: item.group_name,
            color: item.group_color ?? "slate",
          }
        : undefined,
    proxy:
      item.proxy_id && item.proxy_name
        ? { id: item.proxy_id, name: item.proxy_name }
        : undefined,
  }));

  const toggle = useCallback((id: string, checked: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);

  const toggleAll = useCallback(
    (checked: boolean) => {
      setSelected((prev) => {
        const next = new Set(prev);
        for (const row of visibleRows) {
          if (checked) next.add(row.profile.id);
          else next.delete(row.profile.id);
        }
        return next;
      });
    },
    [visibleRows],
  );

  const clearSelection = useCallback((succeededIds: string[]) => {
    setSelected((prev) => {
      const next = new Set(prev);
      for (const id of succeededIds) next.delete(id);
      return next;
    });
  }, []);

  const { run, pending } = useBatchActions({
    selected,
    rows: visibleRows,
    clearSelection,
  });
  // t094 AC-007: track the submitted batch job and render progress/summary
  // with the same read model the proxy probe page uses.
  const [activeBatchJobId, setActiveBatchJobId] = useState<string | null>(null);
  const activeBatchJob = useProfileBatchJobQuery(activeBatchJobId, client).data;
  const runBatch = useCallback(
    (action: "start" | "stop" | "moveToGroup", options?: { groupId?: string | null }) => {
      void run(action, options).then((id) => {
        if (id) setActiveBatchJobId(id);
      });
    },
    [run],
  );

  const deletion = useDeletionSessions(
    client,
    useCallback(
      (name: string) => toast.show(t("envDeleteNotice", { name })),
      [toast, t],
    ),
  );
  const startMutation = useSetDesiredStateMutation(client);
  const stopMutation = useStopProfileMutation(client);
  const duplicateMutation = useDuplicateProfileMutation(client);
  const capabilities = useDesktopCapabilities();
  const activateMutation = useActivateProfileMutation(client);
  const capturePreviewMutation = useCapturePreviewMutation(client);
  const apply = useApplyConfigRestart(client);
  const applyPendingId =
    visibleRows.find((row) => apply.scope(row.profile.id).isPending)?.profile
      .id ?? null;

  const openDeleteDialog = useCallback((rows: EnvironmentRow[]) => {
    setDeleteTargets(deleteTargetsFromRows(rows));
  }, []);

  // t111: succeeded targets leave the selection; their progress remains
  // in the non-blocking status strip even when the row leaves the view.
  const doneKey = useMemo(
    () =>
      [...deletion.operationByProfile.entries()]
        .filter(([, entry]) => entry.operation.stage === "done")
        .map(([id]) => id)
        .join(","),
    [deletion.operationByProfile],
  );
  useEffect(() => {
    if (doneKey) clearSelection(doneKey.split(","));
  }, [doneKey, clearSelection]);

  const confirmDelete = useCallback(() => {
    if (!deleteTargets) return;
    const targets = deleteTargets;
    setDeleteTargets(null);
    deletion.submit(targets);
  }, [deleteTargets, deletion]);

  const deletionStatusById = useMemo(() => {
    const map = new Map<string, DeletionRowStatus>();
    for (const [id, entry] of deletion.operationByProfile) {
      map.set(id, {
        stage: entry.operation.stage,
        error: entry.operation.error ?? null,
        timedOut: deletion.views.some(
          (view) =>
            view.session.key === entry.session.key && view.timedOut,
        ),
        onRetry:
          entry.operation.stage === "failed"
            ? () => deletion.retry(entry.operation.id)
            : undefined,
      });
    }
    return map;
  }, [deletion]);

  const handleAction = useCallback(
    (action: EnvironmentAction, row: EnvironmentRow) => {
      const id = row.profile.id;
      const onError = (error: Error) => toast.show(error.message);
      switch (action) {
        case "open":
          if (
            !capabilities.remote_display_supported &&
            capabilities.window_activation_supported
          ) {
            activateMutation.mutate(id, {
              onSuccess: () => toast.show(t("desktopWindowActivated")),
              onError,
            });
            break;
          }
          navigate(`/session/${id}`);
          break;
        case "start":
          startMutation.mutate({ id, state: "running" }, { onError });
          break;
        case "stop":
          stopMutation.mutate(id, { onError });
          break;
        case "capture_preview":
          capturePreviewMutation.mutate(id, {
            onError,
            onSuccess: () => toast.show(t("envPreviewCaptured")),
          });
          break;
        case "details":
          navigate(`/profiles/${id}/config`);
          break;
        case "edit":
          setEditingRow(row);
          break;
        case "duplicate":
          duplicateMutation.mutate(
            { id, includeBrowserState: false },
            { onError },
          );
          break;
        case "delete":
          // t078: 单删打开居中模态，确认前不发删除请求。
          openDeleteDialog([row]);
          break;
      }
    },
    [
      navigate,
      toast,
      startMutation,
      stopMutation,
      duplicateMutation,
      capturePreviewMutation,
      openDeleteDialog,
      capabilities.remote_display_supported,
      capabilities.window_activation_supported,
      activateMutation,
      t,
    ],
  );

  const handleMove = (groupId: string | null) => {
    runBatch("moveToGroup", { groupId });
  };

  const profilesError = profilesQuery.isError
    ? (profilesQuery.error?.message ?? t("runtimeStateUnknown"))
    : null;
  // P2: groups/proxies 聚合进列表错误态，避免静默空列表。
  const groupsError = groupsQuery.isError
    ? (groupsQuery.error?.message ?? t("runtimeStateUnknown"))
    : null;
  const proxiesError = proxiesQuery.isError
    ? (proxiesQuery.error?.message ?? t("runtimeStateUnknown"))
    : null;
  const listError = profilesError ?? groupsError ?? proxiesError;
  const reloadList = () => {
    if (profilesQuery.isError) void profilesQuery.refetch();
    if (groupsQuery.isError) void groupsQuery.refetch();
    if (proxiesQuery.isError) void proxiesQuery.refetch();
  };

  return (
    <div
      data-testid="env-list-page"
      className="flex flex-col gap-lg p-lg"
    >
      <EnvironmentListToolbar
        filters={filters}
        setFilter={setFilter}
        layout={layout}
        setLayout={setLayout}
        onNew={() => setCreateOpen(true)}
        onImport={() => setImportOpen(true)}
        onManageGroups={() => setGroupsOpen(true)}
        groups={groups}
        proxies={proxies}
        onClearFilters={clearFilters}
      />
      {listError && (
        <Banner tone="danger" testId="env-list-error">
          <span>{listError}</span>
          <Button size="sm" data-testid="env-list-retry" onClick={reloadList}>
            {t("retryAction")}
          </Button>
        </Banner>
      )}
      {profilesQuery.isPending ? (
        <p className="font-ui text-body-md text-on-surface-muted">
          {t("loading")}
        </p>
      ) : visibleRows.length === 0 && !profilesError ? (
        <EnvironmentEmptyState
          filtered={isFiltered(filters)}
          onNew={() => setCreateOpen(true)}
          onClearFilters={clearFilters}
        />
      ) : layout === "list" ? (
        <EnvironmentTable
          rows={visibleRows}
          selected={selected}
          onToggle={toggle}
          onToggleAll={toggleAll}
          onAction={handleAction}
          onApplyConfig={(id) => apply.apply(id)}
          applyPendingId={applyPendingId}
          deletionStatusById={deletionStatusById}
          sort={filters.sort}
          onSortChange={(next) => setFilter("sort", next)}
          runnablePlatforms={capabilities.runnable_platforms}
        />
      ) : (
        <EnvironmentCardGrid
          rows={visibleRows}
          selected={selected}
          onToggle={toggle}
          onAction={handleAction}
          runnablePlatforms={capabilities.runnable_platforms}
          previewCapturedAtById={previewCapturedAtById}
          onApplyConfig={(id) => apply.apply(id)}
          applyPendingId={applyPendingId}
          deletionStatusById={deletionStatusById}
        />
      )}

      {deletion.sessions.length > 0 && (
        <div
          data-testid="env-delete-progress"
          className="batch-job-status"
          role="status"
        >
          {deletion.sessions.map((session, index) => {
            const view = deletion.views.find(
              (item) => item.session.key === session.key,
            );
            const operations = view?.operations ?? [];
            const failed = operations.filter(
              (op) => op.stage === "failed",
            );
            const terminal =
              operations.length > 0 &&
              operations.every(
                (op) => op.stage === "done" || op.stage === "failed",
              );
            const stateLabel =
              session.state === "submitting"
                ? t("envDeleteSubmitting")
                : session.state === "rejected"
                  ? t("envDeleteRejected")
                  : session.state === "unknown"
                    ? t("envDeleteUnknown")
                    : view?.queryError
                      ? t("envDeleteUnknown")
                      : operations.length === 0
                        ? t("envDeleteAcceptedState")
                      : terminal
                        ? t("envDeleteResultTitle")
                        : `${t("envDeleteInProgress")} · ${t(
                            operations[0]!.stage === "stopping"
                              ? "envDeleteStageStopping"
                              : operations[0]!.stage === "cleaning"
                                ? "envDeleteStageCleaning"
                                : "envDeleteStageAccepted",
                          )}`;
            return (
              <div
                key={session.key}
                data-testid={`env-delete-session-${index}`}
                className="flex flex-wrap items-center gap-sm"
              >
                <span>
                  {t("envDeleteBatchSummary", {
                    count: session.targets.length,
                  })}
                </span>
                <span data-testid={`env-delete-session-state-${index}`}>
                  {stateLabel}
                </span>
                <span data-testid={`env-delete-session-targets-${index}`}>
                  {session.targets.map((target) => target.name).join(", ")}
                </span>
                {session.error && (
                  <span
                    data-testid={`env-delete-session-error-${index}`}
                    className="text-danger"
                  >
                    {session.error}
                  </span>
                )}
                {view?.timedOut && (
                  <span data-testid={`env-delete-session-timeout-${index}`}>
                    {t("envDeleteTimeout")}
                  </span>
                )}
                {!terminal && (
                  <span className="text-on-surface-muted">
                    {t("envDeleteBackgroundNote")}
                  </span>
                )}
                <Button
                  size="sm"
                  data-testid={`env-delete-refresh-${index}`}
                  onClick={() => deletion.refresh(session.key)}
                >
                  {t("envDeleteRefreshStatus")}
                </Button>
                {failed.map((op) => (
                  <Button
                    key={op.id}
                    size="sm"
                    data-testid={`env-delete-session-retry-${op.profile_id}`}
                    onClick={() => deletion.retry(op.id)}
                  >
                    {t("retryAction")}
                  </Button>
                ))}
                {terminal && (
                  <Button
                    size="sm"
                    data-testid={`env-delete-dismiss-${index}`}
                    onClick={() => deletion.dismiss(session.key)}
                  >
                    {t("envDeleteDismiss")}
                  </Button>
                )}
              </div>
            );
          })}
        </div>
      )}

      {activeBatchJob && (
        <div data-testid="env-batch-job-status" className="batch-job-status" role="status">
          {activeBatchJob.state === "running"
            ? t("envBatchJobProgress", {
                processed: activeBatchJob.processed,
                total: activeBatchJob.total,
              })
            : activeBatchJob.failed === 0
              ? t("envBatchJobDone", {
                  ok: activeBatchJob.completed,
                  total: activeBatchJob.total,
                })
              : t("envBatchJobPartial", {
                  ok: activeBatchJob.completed,
                  failed: activeBatchJob.failed,
                })}
        </div>
      )}

      {(selected.size > 0 || total > 0) && (
        <div
          data-testid="env-bottom-dock"
          className="sticky bottom-none z-20 mt-auto flex flex-col gap-sm bg-background pt-xs"
        >
          {selected.size > 0 && (
            <BatchActionBar
              count={selected.size}
              onStart={() => runBatch("start")}
              onStop={() => runBatch("stop")}
              moveControl={
                <MoveGroupMenu
                  groups={groups}
                  pending={pending}
                  onMove={handleMove}
                />
              }
              onDelete={() =>
                openDeleteDialog(
                  visibleRows.filter((row) => selected.has(row.profile.id)),
                )
              }
              pending={pending}
            />
          )}
          {total > 0 && (
            <CollectionPagination
              testIdPrefix="env-list"
              page={page}
              totalPages={totalPages}
              total={total}
              pageSize={pageSize}
              onPageChange={setPage}
              onPageSizeChange={(next) => {
                setPageSize(next);
                setPage(1);
              }}
            />
          )}
        </div>
      )}

      <ProfileCreateDialog open={createOpen} onOpenChange={setCreateOpen} />
      <ChromeImportDialog
        open={importOpen}
        onOpenChange={setImportOpen}
        importPort={capabilities.import_port ?? null}
      />
      <ProfileEditDialog
        open={editingRow !== null}
        profile={editingRow?.profile ?? null}
        onOpenChange={(open) => {
          if (!open) setEditingRow(null);
        }}
      />
      <GroupManagerDialog open={groupsOpen} onOpenChange={setGroupsOpen} />
      <DeleteEnvironmentsDialog
        open={deleteTargets !== null}
        targets={deleteTargets ?? []}
        creating={false}
        createError={null}
        onConfirm={confirmDelete}
        onOpenChange={(open) => {
          if (!open) setDeleteTargets(null);
        }}
      />
    </div>
  );
}
