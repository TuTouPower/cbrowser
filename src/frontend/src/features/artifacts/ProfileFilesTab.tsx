import { useEffect, useMemo, useRef, useState } from "react";
import { motion } from "motion/react";
import { FolderArchive, LayoutGrid, List, Upload } from "lucide-react";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import {
  Banner,
  Button,
  EmptyState,
  Presence,
  SPRING_SNAPPY,
} from "../../shared/ui";
import type { ArtifactResponse } from "../../shared/api/types";
import {
  ArtifactBatchBar,
  ArtifactBatchResult,
  ArtifactDeleteDialog,
  ArtifactTransferDialog,
} from "./ArtifactBatchControls";
import type { ArtifactSelectionEntry } from "./artifact_batch_utils";
import { ProfileArtifactCard, ProfileArtifactRow } from "./ProfileArtifactItems";
import { useArtifactBatch, useArtifactSelection } from "./useArtifactBatch";
import {
  useArtifactsQuery,
  useDeleteArtifactMutation,
  useUploadArtifactMutation,
} from "./useArtifacts";

function selectionEntry(artifact: ArtifactResponse): ArtifactSelectionEntry {
  return {
    id: artifact.id,
    profile_id: artifact.profile_id,
    profile_name: "",
    name: artifact.name,
    kind: artifact.kind,
  };
}

export function ProfileFilesTab({ profileId }: { profileId: string }) {
  const { t } = useI18n();
  const client = useApiClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [layout, setLayout] = useState<"list" | "card">("list");
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [transferMode, setTransferMode] = useState<"copy" | "move" | null>(
    null,
  );

  const artifacts = useArtifactsQuery(profileId, client);
  const uploadMutation = useUploadArtifactMutation(profileId, client);
  const deleteMutation = useDeleteArtifactMutation(profileId, client);
  const { selected, toggle, toggleMany, removeIds, retainIds, clear } =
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

  const artifactItems = artifacts.data ?? [];
  const entries = useMemo(
    () => artifactItems.map(selectionEntry),
    [artifactItems],
  );
  const allSelected =
    entries.length > 0 && entries.every((entry) => selected.has(entry.id));

  useEffect(() => {
    clear();
  }, [profileId, clear]);

  useEffect(() => {
    if (!artifacts.data) return;
    retainIds(new Set(artifacts.data.map((artifact) => artifact.id)));
  }, [artifacts.data, retainIds]);

  const pickFiles = async (list: FileList | null) => {
    const files = list ? Array.from(list) : [];
    if (inputRef.current) inputRef.current.value = "";
    if (files.length === 0) return;
    setError(null);
    setNotice(null);
    for (const [index, file] of files.entries()) {
      try {
        await uploadMutation.mutateAsync(file);
      } catch (err) {
        setError(
          t("uploadPartialFailure", {
            succeeded: index,
            name: file.name,
            remaining: files.length - index - 1,
            error: err instanceof Error ? err.message : t("uploadFailed"),
          }),
        );
        return;
      }
    }
    setNotice(t("artifactsUploaded", { count: files.length }));
  };

  const remove = async (artifactId: string) => {
    if (!window.confirm(t("deleteArtifactConfirm"))) return;
    setError(null);
    setNotice(null);
    try {
      await deleteMutation.mutateAsync(artifactId);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("deleteFailed"));
    }
  };

  const handleBatchDelete = async () => {
    const ids = [...selected.keys()];
    await runDelete(ids);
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
    <div data-testid="profile-files-tab" className="flex flex-col gap-md">
      <div className="flex items-center justify-between gap-md">
        <h2 className="flex items-center gap-sm font-ui text-headline-md text-balance text-on-surface">
          <FolderArchive
            aria-hidden="true"
            className="size-(--component-icon-lg-size) shrink-0 text-accent"
          />
          {t("profileFiles")}
        </h2>
        <div className="flex items-center gap-sm">
          <div className="flex items-center gap-2xs rounded-md bg-surface-subtle p-2xs shadow-card">
            <button
              type="button"
              data-testid="files-layout-list"
              aria-label={t("envLayoutList")}
              title={t("envLayoutList")}
              onClick={() => setLayout("list")}
              className={`tactile-press relative inline-flex size-(--container-control-sm) items-center justify-center rounded-sm focus-visible:outline-2 focus-visible:outline-focus ${
                layout === "list"
                  ? "text-on-accent"
                  : "text-on-surface-muted hover:text-on-surface"
              }`}
            >
              {layout === "list" ? (
                <motion.span
                  layoutId="files-layout-toggle-pill"
                  transition={SPRING_SNAPPY}
                  className="absolute inset-none rounded-sm bg-accent shadow-pill"
                />
              ) : null}
              <List
                aria-hidden="true"
                className="relative z-10 size-(--component-icon-md-size) shrink-0"
              />
            </button>
            <button
              type="button"
              data-testid="files-layout-card"
              aria-label={t("envLayoutCard")}
              title={t("envLayoutCard")}
              onClick={() => setLayout("card")}
              className={`tactile-press relative inline-flex size-(--container-control-sm) items-center justify-center rounded-sm focus-visible:outline-2 focus-visible:outline-focus ${
                layout === "card"
                  ? "text-on-accent"
                  : "text-on-surface-muted hover:text-on-surface"
              }`}
            >
              {layout === "card" ? (
                <motion.span
                  layoutId="files-layout-toggle-pill"
                  transition={SPRING_SNAPPY}
                  className="absolute inset-none rounded-sm bg-accent shadow-pill"
                />
              ) : null}
              <LayoutGrid
                aria-hidden="true"
                className="relative z-10 size-(--component-icon-md-size) shrink-0"
              />
            </button>
          </div>
          <input
            ref={inputRef}
            type="file"
            multiple
            className="hidden"
            data-testid="artifact-upload-input"
            onChange={(event) => void pickFiles(event.target.files)}
          />
          <Button
            data-testid="artifact-upload"
            variant="primary"
            size="sm"
            onClick={() => inputRef.current?.click()}
            disabled={uploadMutation.isPending}
          >
            <Upload
              aria-hidden="true"
              className="size-(--component-icon-sm-size) shrink-0"
            />
            {uploadMutation.isPending ? t("uploading") : t("uploadAFile")}
          </Button>
        </div>
      </div>

      {error && (
        <Banner tone="danger" testId="artifact-error">
          {error}
        </Banner>
      )}
      {notice && (
        <div
          data-testid="artifact-success"
          role="status"
          className="rounded-md bg-surface-subtle px-md py-sm font-ui text-body-sm text-on-surface shadow-card tabular-nums"
        >
          {notice}
        </div>
      )}

      {(artifactItems.length > 0 || selected.size > 0) && (
        <ArtifactBatchBar
          count={selected.size}
          allSelected={allSelected}
          showSelectAll={artifactItems.length > 0}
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

      {artifacts.isLoading ? (
        <div className="rounded-lg bg-surface px-md py-2xl text-center font-ui text-body-sm text-on-surface-muted shadow-card">
          {t("loading")}
        </div>
      ) : artifacts.error ? (
        <Banner tone="danger" testId="artifact-list-error">
          {artifacts.error.message || t("failedToListFiles")}
        </Banner>
      ) : artifactItems.length === 0 ? (
        <EmptyState
          title={t("profileFiles")}
          description={t("noFilesYet")}
          icon={
            <FolderArchive
              aria-hidden="true"
              className="size-(--component-icon-2xl-size) shrink-0"
            />
          }
        />
      ) : layout === "card" ? (
        <div
          data-testid="artifact-card-grid"
          className="grid grid-cols-1 gap-md md:grid-cols-2 lg:grid-cols-3"
        >
          <Presence mode="popLayout" initial={false}>
            {artifactItems.map((artifact) => (
              <ProfileArtifactCard
                key={artifact.id}
                artifact={artifact}
                profileId={profileId}
                client={client}
                selected={selected.has(artifact.id)}
                batchPending={batchPending}
                deletePending={deleteMutation.isPending}
                onToggle={(item, checked) =>
                  toggle(selectionEntry(item), checked)
                }
                onRemove={(artifactId) => void remove(artifactId)}
              />
            ))}
          </Presence>
        </div>
      ) : (
        <ul className="overflow-hidden rounded-lg bg-surface shadow-card">
          <Presence mode="popLayout" initial={false}>
            {artifactItems.map((artifact) => (
              <ProfileArtifactRow
                key={artifact.id}
                artifact={artifact}
                profileId={profileId}
                client={client}
                selected={selected.has(artifact.id)}
                batchPending={batchPending}
                deletePending={deleteMutation.isPending}
                onToggle={(item, checked) =>
                  toggle(selectionEntry(item), checked)
                }
                onRemove={(artifactId) => void remove(artifactId)}
              />
            ))}
          </Presence>
        </ul>
      )}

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
          excludedProfileId={profileId}
          pending={batchPending}
          onConfirm={(targetProfileId) => void handleBatchTransfer(targetProfileId)}
          onClose={() => setTransferMode(null)}
        />
      ) : null}
    </div>
  );
}
