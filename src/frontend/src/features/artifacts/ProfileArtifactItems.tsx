import { motion } from "motion/react";
import { Download, Trash2 } from "lucide-react";
import { useI18n } from "../../i18n";
import type { ApiClient } from "../../shared/api/client";
import {
  Checkbox,
  EASE_OUT_QUINT,
  IconButton,
  SPRING_SNAPPY,
} from "../../shared/ui";
import type { ArtifactResponse } from "../../shared/api/types";
import { formatArtifactSize } from "./artifact_batch_utils";

interface ProfileArtifactItemProps {
  artifact: ArtifactResponse;
  profileId: string;
  client: ApiClient;
  selected: boolean;
  batchPending: boolean;
  deletePending: boolean;
  onToggle: (artifact: ArtifactResponse, checked: boolean) => void;
  onRemove: (artifactId: string) => void;
}

function ItemCheckbox({
  artifact,
  selected,
  batchPending,
  onToggle,
}: Pick<
  ProfileArtifactItemProps,
  "artifact" | "selected" | "batchPending" | "onToggle"
>) {
  const { t } = useI18n();
  return (
    <Checkbox
      checked={selected}
      onCheckedChange={(checked) => onToggle(artifact, checked)}
      label={t("selectFile", { name: artifact.name })}
      disabled={batchPending}
    />
  );
}

function ItemActions({
  artifact,
  profileId,
  client,
  deletePending,
  onRemove,
}: Pick<
  ProfileArtifactItemProps,
  "artifact" | "profileId" | "client" | "deletePending" | "onRemove"
>) {
  const { t } = useI18n();
  return (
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
        onClick={() => onRemove(artifact.id)}
        disabled={deletePending}
      >
        <Trash2
          aria-hidden="true"
          className="size-(--component-icon-md-size) shrink-0"
        />
      </IconButton>
    </div>
  );
}

export function ProfileArtifactCard(props: ProfileArtifactItemProps) {
  const { t } = useI18n();
  const { artifact } = props;
  return (
    <motion.div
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
      <div className="flex items-start gap-sm">
        <ItemCheckbox {...props} />
        <div className="min-w-none flex-1">
          <div className="truncate font-ui text-body-md text-on-surface">
            {artifact.name}
          </div>
          <div className="mt-xs truncate font-mono text-mono-md text-on-surface-muted tabular-nums">
            {artifact.kind === "download"
              ? t("downloadedByBrowser")
              : t("uploaded")}
            {" · "}
            {formatArtifactSize(artifact.size)}
          </div>
        </div>
      </div>
      <ItemActions {...props} />
    </motion.div>
  );
}

export function ProfileArtifactRow(props: ProfileArtifactItemProps) {
  const { t } = useI18n();
  const { artifact } = props;
  return (
    <motion.li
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
      <ItemCheckbox {...props} />
      <div className="min-w-none flex-1">
        <div className="truncate font-ui text-body-md text-on-surface">
          {artifact.name}
        </div>
        <div className="truncate font-mono text-mono-md text-on-surface-muted tabular-nums">
          {artifact.kind === "download"
            ? t("downloadedByBrowser")
            : t("uploaded")}
          {" · "}
          {formatArtifactSize(artifact.size)}
          {" · "}
          {new Date(artifact.created_at).toLocaleString()}
          {" · "}
          {artifact.container_path ?? ""}
        </div>
      </div>
      <ItemActions {...props} />
    </motion.li>
  );
}
