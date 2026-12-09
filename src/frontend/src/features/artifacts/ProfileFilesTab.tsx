import { useRef, useState } from "react";
import { motion } from "motion/react";
import {
  Download,
  FolderArchive,
  LayoutGrid,
  List,
  Trash2,
  Upload,
} from "lucide-react";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import {
  Banner,
  Button,
  EASE_OUT_QUINT,
  EmptyState,
  IconButton,
  Presence,
  SPRING_SNAPPY,
} from "../../shared/ui";
import {
  useArtifactsQuery,
  useDeleteArtifactMutation,
  useUploadArtifactMutation,
} from "./useArtifacts";

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[unit]}`;
}

export function ProfileFilesTab({ profileId }: { profileId: string }) {
  const { t } = useI18n();
  const client = useApiClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [layout, setLayout] = useState<"list" | "card">("list");

  const artifacts = useArtifactsQuery(profileId, client);
  const uploadMutation = useUploadArtifactMutation(profileId, client);
  const deleteMutation = useDeleteArtifactMutation(profileId, client);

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

      {artifacts.isLoading ? (
        <div className="rounded-lg bg-surface px-md py-2xl text-center font-ui text-body-sm text-on-surface-muted shadow-card">
          {t("loading")}
        </div>
      ) : artifacts.error ? (
        <Banner tone="danger" testId="artifact-list-error">
          {artifacts.error.message || t("failedToListFiles")}
        </Banner>
      ) : (artifacts.data ?? []).length === 0 ? (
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
            {(artifacts.data ?? []).map((artifact) => (
              <motion.div
                key={artifact.id}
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
                data-testid="artifact-item"
                className="flex flex-col justify-between gap-sm rounded-lg bg-surface p-md shadow-card transition-shadow duration-150 ease-out-quint hover:shadow-lg"
              >
                <div className="min-w-none">
                  <div className="truncate font-ui text-body-md text-on-surface">
                    {artifact.name}
                  </div>
                  <div className="mt-xs truncate font-mono text-mono-md text-on-surface-muted tabular-nums">
                    {artifact.kind === "download"
                      ? t("downloadedByBrowser")
                      : t("uploaded")}
                    {" · "}
                    {formatSize(artifact.size)}
                  </div>
                </div>
                <div className="flex items-center justify-end gap-xs">
                  <a
                    data-testid="artifact-download"
                    href={client.artifacts.downloadUrl(profileId, artifact.id)}
                    download={artifact.name}
                    aria-label={t("downloadToComputer")}
                    className="tactile-press inline-flex h-(--component-icon-button-height) w-(--component-icon-button-width) shrink-0 items-center justify-center rounded-md bg-surface text-on-surface hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                  >
                    <Download
                      aria-hidden="true"
                      className="size-(--component-icon-md-size) shrink-0"
                    />
                  </a>
                  <IconButton
                    data-testid="artifact-delete"
                    label={t("removeFromProfile")}
                    onClick={() => void remove(artifact.id)}
                    disabled={deleteMutation.isPending}
                  >
                    <Trash2
                      aria-hidden="true"
                      className="size-(--component-icon-md-size) shrink-0"
                    />
                  </IconButton>
                </div>
              </motion.div>
            ))}
          </Presence>
        </div>
      ) : (
        <ul className="overflow-hidden rounded-lg bg-surface shadow-card">
          <Presence mode="popLayout" initial={false}>
            {(artifacts.data ?? []).map((artifact) => (
              <motion.li
                key={artifact.id}
                layout="position"
                initial={{ opacity: 0, y: -4, filter: "blur(3px)" }}
                animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                exit={{
                  opacity: 0,
                  scale: 0.98,
                  filter: "blur(2px)",
                  transition: { duration: 0.13, ease: EASE_OUT_QUINT },
                }}
                transition={SPRING_SNAPPY}
                data-testid="artifact-item"
                className="flex items-center gap-md border-b border-outline bg-surface px-md py-sm transition-colors duration-150 ease-out-quint last:border-b-0 hover:bg-surface-hover"
              >
                <div className="min-w-none flex-1">
                  <div className="truncate font-ui text-body-md text-on-surface">
                    {artifact.name}
                  </div>
                  <div className="truncate font-mono text-mono-md text-on-surface-muted tabular-nums">
                    {artifact.kind === "download"
                      ? t("downloadedByBrowser")
                      : t("uploaded")}
                    {" · "}
                    {formatSize(artifact.size)}
                    {" · "}
                    {new Date(artifact.created_at).toLocaleString()}
                    {" · "}
                    {artifact.container_path ?? ""}
                  </div>
                </div>
                <a
                  data-testid="artifact-download"
                  href={client.artifacts.downloadUrl(profileId, artifact.id)}
                  download={artifact.name}
                  aria-label={t("downloadToComputer")}
                  className="tactile-press inline-flex h-(--component-icon-button-height) w-(--component-icon-button-width) shrink-0 items-center justify-center rounded-md bg-surface text-on-surface hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                >
                  <Download
                    aria-hidden="true"
                    className="size-(--component-icon-md-size) shrink-0"
                  />
                </a>
                <IconButton
                  data-testid="artifact-delete"
                  label={t("removeFromProfile")}
                  onClick={() => void remove(artifact.id)}
                  disabled={deleteMutation.isPending}
                >
                  <Trash2
                    aria-hidden="true"
                    className="size-(--component-icon-md-size) shrink-0"
                  />
                </IconButton>
              </motion.li>
            ))}
          </Presence>
        </ul>
      )}
    </div>
  );
}
