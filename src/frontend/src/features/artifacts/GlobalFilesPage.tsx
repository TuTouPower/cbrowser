import { useEffect, useMemo, useState } from "react";
import { FolderArchive } from "lucide-react";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import {
  Banner,
  Button,
  Checkbox,
  CollectionPagination,
  EmptyState,
  SearchField,
  Select,
  useClampedCollectionPage,
  usePersistentPageSize,
  type SelectOption,
} from "../../shared/ui";
import type { GlobalArtifactResponse } from "../../shared/api/types";
import { useProfilesQuery } from "../profiles/useProfilesQuery";
import {
  ArtifactBatchBar,
  ArtifactBatchResult,
  ArtifactDeleteDialog,
  ArtifactTransferDialog,
} from "./ArtifactBatchControls";
import {
  formatArtifactSize,
  type ArtifactSelectionEntry,
} from "./artifact_batch_utils";
import { useArtifactBatch, useArtifactSelection } from "./useArtifactBatch";
import { useArtifactsCollectionQuery } from "./useArtifacts";

function selectionEntry(item: GlobalArtifactResponse): ArtifactSelectionEntry {
  return {
    id: item.id,
    profile_id: item.profile_id,
    profile_name: item.profile_name,
    name: item.name,
    kind: item.kind,
  };
}

export function GlobalFilesPage() {
  const { t } = useI18n();
  const client = useApiClient();
  const [search, setSearch] = useState("");
  const [profileFilter, setProfileFilter] = useState("all");
  const [kindFilter, setKindFilter] = useState<"all" | "upload" | "download">(
    "all",
  );
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = usePersistentPageSize(
    "cbrowser.files.page_size",
    50,
  );
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [transferMode, setTransferMode] = useState<"copy" | "move" | null>(
    null,
  );

  useEffect(() => {
    setPage(1);
  }, [search, profileFilter, kindFilter, pageSize]);

  const profilesQuery = useProfilesQuery(client);
  const profiles = profilesQuery.data ?? [];
  const profileOptions: SelectOption[] = [
    { value: "all", label: t("artifactFilterAllEnvironments") },
    ...[...profiles]
      .sort((a, b) => a.display_number - b.display_number)
      .map((profile) => ({
        value: profile.id,
        label: `${profile.display_number} · ${profile.name}`,
      })),
  ];
  const kindOptions: SelectOption[] = [
    { value: "all", label: t("artifactFilterAllKinds") },
    { value: "upload", label: t("uploaded") },
    { value: "download", label: t("downloadedByBrowser") },
  ];

  const artifactsQuery = useArtifactsCollectionQuery(
    {
      search: search.trim() || undefined,
      profile_id: profileFilter === "all" ? undefined : profileFilter,
      kind: kindFilter === "all" ? undefined : kindFilter,
      page,
      page_size: pageSize,
    },
    client,
  );
  const items = artifactsQuery.data?.items ?? [];
  const total = artifactsQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = useClampedCollectionPage(page, totalPages, setPage);
  const clampingPage = safePage !== page;
  const showLoading =
    artifactsQuery.isLoading ||
    (clampingPage && items.length === 0) ||
    (artifactsQuery.isFetching && items.length === 0 && !artifactsQuery.error);

  const { selected, toggle, toggleMany, removeIds, clear } =
    useArtifactSelection();
  const {
    pending: batchPending,
    feedback,
    dismissFeedback,
    runDelete,
    runCopy,
    runMove,
    runDownload,
  } = useArtifactBatch({
    selected,
    onSucceeded: removeIds,
    client,
  });
  const entries = useMemo(() => items.map(selectionEntry), [items]);
  const allSelected =
    entries.length > 0 && entries.every((entry) => selected.has(entry.id));

  const handleBatchDelete = async () => {
    await runDelete([...selected.keys()]);
    setDeleteOpen(false);
  };

  const handleBatchTransfer = async (targetProfileId: string) => {
    const mode = transferMode;
    if (!mode) return;
    const ids = [...selected.keys()];
    if (mode === "copy") await runCopy(ids, targetProfileId);
    else await runMove(ids, targetProfileId);
    setTransferMode(null);
  };

  return (
    <div
      data-testid="global-files-page"
      className="flex flex-1 flex-col gap-lg p-lg"
    >
      <header className="flex flex-wrap items-center justify-between gap-md">
        <div className="flex flex-col gap-xs">
          <h1 className="flex items-center gap-sm font-ui text-headline-lg text-balance text-on-surface">
            <FolderArchive
              aria-hidden="true"
              className="size-(--component-icon-lg-size) shrink-0 text-accent"
            />
            {t("globalFilesTitle")}
          </h1>
          <p className="font-ui text-body-sm text-on-surface-muted">
            {t("globalFilesHint")}
          </p>
        </div>
      </header>

      <div className="flex flex-wrap items-center gap-sm">
        <SearchField
          data-testid="global-files-search"
          label={t("artifactSearchLabel")}
          placeholder={t("artifactSearchPlaceholder")}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          containerClassName="w-(--component-search-field-width)"
        />
        <div data-testid="global-files-profile-filter">
          <Select
            ariaLabel={t("artifactFilterEnvironment")}
            value={profileFilter}
            onValueChange={setProfileFilter}
            options={profileOptions}
          />
        </div>
        <div data-testid="global-files-kind-filter">
          <Select
            ariaLabel={t("artifactFilterKind")}
            value={kindFilter}
            onValueChange={(value) =>
              setKindFilter(value as "all" | "upload" | "download")
            }
            options={kindOptions}
          />
        </div>
      </div>

      {(entries.length > 0 || selected.size > 0) && (
        <ArtifactBatchBar
          count={selected.size}
          allSelected={allSelected}
          showSelectAll={entries.length > 0}
          pending={batchPending}
          onToggleAll={(checked) => toggleMany(entries, checked)}
          onDownload={() => void runDownload([...selected.keys()])}
          onCopy={() => setTransferMode("copy")}
          onMove={() => setTransferMode("move")}
          onDelete={() => setDeleteOpen(true)}
          onClear={clear}
        />
      )}
      <ArtifactBatchResult feedback={feedback} onDismiss={dismissFeedback} />

      {showLoading ? (
        <div
          data-testid="global-files-loading"
          className="rounded-lg bg-surface px-md py-2xl text-center font-ui text-body-sm text-on-surface-muted shadow-card"
        >
          {t("loading")}
        </div>
      ) : artifactsQuery.error ? (
        <Banner tone="danger" testId="global-files-error">
          <span>
            {artifactsQuery.error.message || t("failedToListFiles")}
          </span>
          <Button
            size="sm"
            data-testid="global-files-retry"
            onClick={() => void artifactsQuery.refetch()}
          >
            {t("retryAction")}
          </Button>
        </Banner>
      ) : items.length === 0 ? (
        <EmptyState
          title={t("globalFilesTitle")}
          description={t("globalFilesEmpty")}
          icon={
            <FolderArchive
              aria-hidden="true"
              className="size-(--component-icon-2xl-size) shrink-0"
            />
          }
        />
      ) : (
        <ul
          data-testid="global-files-list"
          className="overflow-hidden rounded-lg bg-surface shadow-card"
        >
          {items.map((item) => (
            <li
              key={item.id}
              data-testid="global-artifact-item"
              data-artifact-id={item.id}
              className="flex items-center gap-md border-b border-outline bg-surface px-md py-sm transition-colors duration-150 ease-out-quint last:border-b-0 hover:bg-surface-hover"
            >
              <Checkbox
                checked={selected.has(item.id)}
                onCheckedChange={(checked) =>
                  toggle(selectionEntry(item), checked)
                }
                label={t("selectFileInEnvironment", {
                  name: item.name,
                  number: item.profile_display_number,
                  environment: item.profile_name,
                })}
                disabled={batchPending}
              />
              <div className="min-w-none flex-1">
                <div className="flex flex-wrap items-center gap-sm">
                  <span
                    data-testid="global-artifact-environment"
                    className="rounded-sm bg-accent-soft px-2xs py-2xs font-mono text-mono-md text-on-surface"
                  >
                    #{item.profile_display_number} {item.profile_name}
                  </span>
                  <span className="min-w-none truncate font-ui text-body-md text-on-surface">
                    {item.name}
                  </span>
                </div>
                <div className="mt-xs truncate font-mono text-mono-md text-on-surface-muted tabular-nums">
                  {item.kind === "download"
                    ? t("downloadedByBrowser")
                    : t("uploaded")}
                  {" · "}
                  {formatArtifactSize(item.size)}
                  {" · "}
                  {new Date(item.created_at).toLocaleString()}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}

      <CollectionPagination
        testIdPrefix="global-files"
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

      <ArtifactDeleteDialog
        open={deleteOpen}
        entries={[...selected.values()]}
        pending={batchPending}
        onConfirm={() => void handleBatchDelete()}
        onOpenChange={setDeleteOpen}
      />
      {transferMode ? (
        <ArtifactTransferDialog
          mode={transferMode}
          entries={[...selected.values()]}
          pending={batchPending}
          onConfirm={(targetProfileId) => void handleBatchTransfer(targetProfileId)}
          onClose={() => setTransferMode(null)}
        />
      ) : null}
    </div>
  );
}
