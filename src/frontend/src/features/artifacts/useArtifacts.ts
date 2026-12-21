import {
  keepPreviousData,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";
import {
  defaultApiClient,
  type ApiClient,
} from "../../shared/api/client";
import { useActionKeyMutation } from "../../shared/api/action_key_mutation";
import type {
  ArtifactBatchResponse,
  ArtifactCollectionPage,
  ArtifactResponse,
} from "../../shared/api/types";

export const artifactKeys = {
  all: ["artifacts"] as const,
  list: (profileId: string) => [...artifactKeys.all, "list", profileId] as const,
  collection: (params: object) =>
    [...artifactKeys.all, "collection", params] as const,
  collectionPrefix: () => [...artifactKeys.all, "collection"] as const,
};

export interface ArtifactsCollectionParams {
  profile_id?: string;
  kind?: "upload" | "download";
  search?: string;
  page?: number;
  page_size?: number;
}

export interface ArtifactBatchDownloadResult {
  blob: Blob;
  filename: string;
}

function invalidateAllArtifacts(queryClient: ReturnType<typeof useQueryClient>) {
  queryClient.invalidateQueries({ queryKey: artifactKeys.all });
}

export function useArtifactsQuery(
  profileId: string | undefined,
  client: ApiClient = defaultApiClient,
): UseQueryResult<ArtifactResponse[], Error> {
  return useQuery({
    queryKey: artifactKeys.list(profileId || ""),
    queryFn: () => client.artifacts.list(profileId!),
    enabled: Boolean(profileId),
  });
}

export function useArtifactsCollectionQuery(
  params: ArtifactsCollectionParams,
  client: ApiClient = defaultApiClient,
): UseQueryResult<ArtifactCollectionPage, Error> {
  return useQuery({
    queryKey: artifactKeys.collection(params),
    queryFn: () => client.artifacts.listCollection(params),
    placeholderData: keepPreviousData,
  });
}

export function useUploadArtifactMutation(
  profileId: string | undefined,
  client: ApiClient = defaultApiClient,
): UseMutationResult<ArtifactResponse, Error, File> {
  const queryClient = useQueryClient();
  return useActionKeyMutation({
    mutationFn: ({ input, actionKey }) =>
      client.artifacts.upload(profileId!, input, actionKey),
    onSuccess: () => {
      invalidateAllArtifacts(queryClient);
    },
  });
}

export function useDeleteArtifactMutation(
  profileId: string | undefined,
  client: ApiClient = defaultApiClient,
): UseMutationResult<void, Error, string> {
  const queryClient = useQueryClient();
  return useActionKeyMutation({
    mutationFn: ({ input, actionKey }) =>
      client.artifacts.delete(profileId!, input, actionKey),
    onSuccess: () => {
      invalidateAllArtifacts(queryClient);
    },
  });
}

export function useBatchDeleteArtifactsMutation(
  client: ApiClient = defaultApiClient,
): UseMutationResult<ArtifactBatchResponse, Error, string[]> {
  const queryClient = useQueryClient();
  return useActionKeyMutation({
    mutationFn: ({ input, actionKey }) =>
      client.artifacts.batchDelete(input, actionKey),
    onSuccess: () => {
      invalidateAllArtifacts(queryClient);
    },
  });
}

export function useBatchCopyArtifactsMutation(
  client: ApiClient = defaultApiClient,
): UseMutationResult<
  ArtifactBatchResponse,
  Error,
  { artifactIds: string[]; targetProfileId: string }
> {
  const queryClient = useQueryClient();
  return useActionKeyMutation({
    mutationFn: ({ input, actionKey }) =>
      client.artifacts.batchCopy(
        input.artifactIds,
        input.targetProfileId,
        actionKey,
      ),
    onSuccess: () => {
      invalidateAllArtifacts(queryClient);
    },
  });
}

export function useBatchMoveArtifactsMutation(
  client: ApiClient = defaultApiClient,
): UseMutationResult<
  ArtifactBatchResponse,
  Error,
  { artifactIds: string[]; targetProfileId: string }
> {
  const queryClient = useQueryClient();
  return useActionKeyMutation({
    mutationFn: ({ input, actionKey }) =>
      client.artifacts.batchMove(
        input.artifactIds,
        input.targetProfileId,
        actionKey,
      ),
    onSuccess: () => {
      invalidateAllArtifacts(queryClient);
    },
  });
}

export function useBatchDownloadArtifactsMutation(
  client: ApiClient = defaultApiClient,
): UseMutationResult<ArtifactBatchDownloadResult, Error, string[]> {
  return useActionKeyMutation({
    mutationFn: ({ input, actionKey }) =>
      client.artifacts.batchDownload(input, actionKey),
  });
}
