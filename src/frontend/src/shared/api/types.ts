import type { components, paths } from "./generated/cbrowser_v1";

export type Schemas = components["schemas"];

export type ArtifactResponse = Schemas["ArtifactResponse"];
export type GlobalArtifactResponse = Schemas["GlobalArtifactResponse"];
export type ArtifactCollectionPage = Schemas["ArtifactCollectionPage"];
export type ArtifactBatchResponse = Schemas["ArtifactBatchResponse"];
export type ArtifactBatchItemResult = Schemas["ArtifactBatchItemResult"];
export type AutomationEndpointResponse = Schemas["AutomationEndpointResponse"];
export type ProfileResponse = Schemas["ProfileResponse"];
export type ProfileDeletionOperation = Schemas["ProfileDeletionOperation"];
export type ProfileDeletionBatchResponse =
  Schemas["ProfileDeletionBatchResponse"];
export type ProfileDeletionRequest = Schemas["ProfileDeletionRequest"];
export type ProfileCreateRequest = Schemas["ProfileCreateRequest"];
export type ProfileUpdateRequest = Schemas["ProfileUpdateRequest"];
export type ProfileRuntimeResponse = Schemas["ProfileRuntimeResponse"];
export type ProfileRuntimeStatusEvent = Schemas["ProfileRuntimeStatusEvent"];
export type ProfileControlStateData = Schemas["ProfileControlStateData"];
export type SearchDefaultsStatusData = Schemas["SearchDefaultsStatusData"];
export type LoginRequest = Schemas["LoginRequest"];
export type LoginResponse = Schemas["LoginResponse"];
export type SessionResponse = Schemas["SessionResponse"];
export type GroupResponse = Schemas["GroupResponse"];
export type GroupCreateRequest = Schemas["GroupCreateRequest"];
export type GroupUpdateRequest = Schemas["GroupUpdateRequest"];
export type GroupReorderRequest = Schemas["GroupReorderRequest"];
export type ProxyResponse = Schemas["ProxyResponse"];
export type ProxyCreateRequest = Schemas["ProxyCreateRequest"];
export type ProxyUpdateRequest = Schemas["ProxyUpdateRequest"];
export type ProxyCandidateEntry = Schemas["ProxyCandidateEntry"];
export type ProxyCountryRange = Schemas["ProxyCountryRange"];
export type ProxyUsedByEntry = Schemas["ProxyUsedByEntry"];
export type ProxyUsedByResponse = Schemas["ProxyUsedByResponse"];
export type ProxyProbeJob = Schemas["ProxyProbeJob"];
export type ProxyProbeJobAccepted = Schemas["ProxyProbeJobAccepted"];
export type ProxyProbeJobFilters = Schemas["ProxyProbeJobFilters"];
export type ProxyProbeJobMember = Schemas["ProxyProbeJobMember"];
export type ProxyProbeJobRequest = Schemas["ProxyProbeJobRequest"];
export type ProfileBatchJobRequest = Schemas["ProfileBatchJobRequest"];
export type CandidateEntry = Schemas["CandidateEntry"];
export type ProfileCollectionItem = Schemas["ProfileCollectionItem"];
export type ProfileRuntimeProjection = Schemas["ProfileRuntimeProjection"];
export type ProfileCollectionPage =
  Schemas["CollectionPage_ProfileCollectionItem_"];
export type ProxyCollectionPage = Schemas["CollectionPage_ProxyResponse_"];
export type GroupCollectionPage = Schemas["CollectionPage_GroupResponse_"];
export type CoordinatorErrorEntry = Schemas["CoordinatorErrorEntry"];
export type RuntimeAlertsResponse = Schemas["RuntimeAlertsResponse"];
export type FontSetInfo = Schemas["FontSetInfo"];
export type FontSetIntegrity = Schemas["FontSetIntegrity"];
export type FontSetListResponse = Schemas["FontSetListResponse"];
export type ExtensionIntegrity = Schemas["ExtensionIntegrity"];
export type ExtensionAssetResponse = Schemas["ExtensionAssetResponse"];
export type ExtensionAssetListResponse = Schemas["ExtensionAssetListResponse"];
export type ExtensionUsedByEntry = Schemas["ExtensionUsedByEntry"];
export type ExtensionUsedByResponse = Schemas["ExtensionUsedByResponse"];
export type UserSettingsResponse = Schemas["UserSettingsResponse"];
export type UserSettingsUpdateRequest = Schemas["UserSettingsUpdateRequest"];
export type ImportTokenCreateRequest = Schemas["ImportTokenCreateRequest"];
export type ImportTokenResponse = Schemas["ImportTokenResponse"];
export type ImportBindingResponse = Schemas["ImportBindingResponse"];
export type ImportBindingDeleteResponse = Schemas["ImportBindingDeleteResponse"];

export type PendingDownloadResponse = Schemas["PendingDownloadResponse"];
export type PendingDownloadClaimResponse = Schemas["PendingDownloadClaimResponse"];
export type PendingDownloadAckResponse = Schemas["PendingDownloadAckResponse"];
export type PendingDownloadRenewResponse = Schemas["PendingDownloadRenewResponse"];

export type ApiPaths = paths;

export const DEFAULT_PROFILE_CREATE_VALUES: Omit<ProfileCreateRequest, "name"> = {
  screen_width: 1920,
  screen_height: 1080,
  clipboard_sync: true,
  set_google_default: true,
  disable_idle_sleep: false,
  restore_session: true,
  mute_audio: false,
  sort_order: 0,
  fingerprint_platform: "windows",
  group_id: null,
  proxy_id: null,
  notes: null,
  timezone: null,
  locale: "en-US",
  color_scheme: "light",
  allow_extensions: false,
  extension_ids: [],
};
