import { useCallback, useState } from "react";
import type { ApiClient } from "../../shared/api/client";
import { defaultApiClient } from "../../shared/api/client";
import type { ArtifactBatchResponse } from "../../shared/api/types";
import {
  saveArtifactArchive,
  type ArtifactSelectionEntry,
} from "./artifact_batch_utils";
import {
  useBatchCopyArtifactsMutation,
  useBatchDeleteArtifactsMutation,
  useBatchDownloadArtifactsMutation,
  useBatchMoveArtifactsMutation,
} from "./useArtifacts";

export type ArtifactBatchAction = "delete" | "download" | "copy" | "move";

export interface ArtifactBatchFeedback {
  action: ArtifactBatchAction;
  response?: ArtifactBatchResponse;
  error?: string;
  labels: Record<string, string>;
  archiveFilename?: string;
}

export function useArtifactSelection() {
  const [selected, setSelected] = useState<Map<string, ArtifactSelectionEntry>>(
    () => new Map(),
  );

  const toggle = useCallback(
    (entry: ArtifactSelectionEntry, checked: boolean) => {
      setSelected((prev) => {
        const next = new Map(prev);
        if (checked) next.set(entry.id, entry);
        else next.delete(entry.id);
        return next;
      });
    },
    [],
  );

  const toggleMany = useCallback(
    (entries: ArtifactSelectionEntry[], checked: boolean) => {
      setSelected((prev) => {
        const next = new Map(prev);
        for (const entry of entries) {
          if (checked) next.set(entry.id, entry);
          else next.delete(entry.id);
        }
        return next;
      });
    },
    [],
  );

  const removeIds = useCallback((ids: string[]) => {
    if (ids.length === 0) return;
    setSelected((prev) => {
      let changed = false;
      const next = new Map(prev);
      for (const id of ids) {
        if (next.delete(id)) changed = true;
      }
      return changed ? next : prev;
    });
  }, []);

  const retainIds = useCallback((ids: Set<string>) => {
    setSelected((prev) => {
      let changed = false;
      const next = new Map<string, ArtifactSelectionEntry>();
      for (const [id, entry] of prev) {
        if (ids.has(id)) next.set(id, entry);
        else changed = true;
      }
      return changed ? next : prev;
    });
  }, []);

  const clear = useCallback(() => {
    setSelected((prev) => (prev.size === 0 ? prev : new Map()));
  }, []);

  return { selected, toggle, toggleMany, removeIds, retainIds, clear };
}

function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === "string" && error) return error;
  return "Request failed";
}

export function useArtifactBatch({
  selected,
  onSucceeded,
  client = defaultApiClient,
}: {
  selected: Map<string, ArtifactSelectionEntry>;
  onSucceeded: (ids: string[]) => void;
  client?: ApiClient;
}) {
  const deleteMutation = useBatchDeleteArtifactsMutation(client);
  const copyMutation = useBatchCopyArtifactsMutation(client);
  const moveMutation = useBatchMoveArtifactsMutation(client);
  const downloadMutation = useBatchDownloadArtifactsMutation(client);
  const [feedback, setFeedback] = useState<ArtifactBatchFeedback | null>(null);

  const snapshotLabels = useCallback(
    (): Record<string, string> =>
      Object.fromEntries(
        [...selected.entries()].map(([id, entry]) => [
          id,
          entry.profile_name ? `${entry.profile_name}/${entry.name}` : entry.name,
        ]),
      ),
    [selected],
  );

  const applyResult = useCallback(
    (action: ArtifactBatchAction, response: ArtifactBatchResponse) => {
      setFeedback({ action, response, labels: snapshotLabels() });
      const succeededIds = response.items
        .filter((item) => item.status === "succeeded")
        .map((item) => item.artifact_id);
      if (succeededIds.length > 0) onSucceeded(succeededIds);
      return response;
    },
    [onSucceeded, snapshotLabels],
  );

  const fail = useCallback(
    (action: ArtifactBatchAction, error: unknown) => {
      setFeedback({ action, error: errorMessage(error), labels: snapshotLabels() });
      return null;
    },
    [snapshotLabels],
  );

  const runDelete = useCallback(
    async (artifactIds: string[]) => {
      try {
        const response = await deleteMutation.mutateAsync(artifactIds);
        return applyResult("delete", response);
      } catch (error) {
        return fail("delete", error);
      }
    },
    [applyResult, deleteMutation, fail],
  );

  const runCopy = useCallback(
    async (artifactIds: string[], targetProfileId: string) => {
      try {
        const response = await copyMutation.mutateAsync({
          artifactIds,
          targetProfileId,
        });
        return applyResult("copy", response);
      } catch (error) {
        return fail("copy", error);
      }
    },
    [applyResult, copyMutation, fail],
  );

  const runMove = useCallback(
    async (artifactIds: string[], targetProfileId: string) => {
      try {
        const response = await moveMutation.mutateAsync({
          artifactIds,
          targetProfileId,
        });
        return applyResult("move", response);
      } catch (error) {
        return fail("move", error);
      }
    },
    [applyResult, fail, moveMutation],
  );

  const runDownload = useCallback(
    async (artifactIds: string[]) => {
      try {
        const archive = await downloadMutation.mutateAsync(artifactIds);
        saveArtifactArchive(archive.blob, archive.filename);
        setFeedback({
          action: "download",
          archiveFilename: archive.filename,
          labels: snapshotLabels(),
        });
        return true;
      } catch (error) {
        fail("download", error);
        return false;
      }
    },
    [downloadMutation, fail, snapshotLabels],
  );

  const dismissFeedback = useCallback(() => setFeedback(null), []);
  const pending =
    deleteMutation.isPending ||
    copyMutation.isPending ||
    moveMutation.isPending ||
    downloadMutation.isPending;

  return {
    pending,
    feedback,
    dismissFeedback,
    runDelete,
    runCopy,
    runMove,
    runDownload,
  };
}
