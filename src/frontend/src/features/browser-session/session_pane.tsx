import { useCallback, useEffect, useRef, useState } from "react";
import type { JSX, ReactNode } from "react";
import { useNavigate } from "react-router";
import { useI18n } from "../../i18n";
import { ApiError } from "../../shared/api/client";
import { useApiClient } from "../../shared/api/client_context";
import { Check, Ellipsis } from "lucide-react";
import type { ProfileCollectionItem } from "../../shared/api/types";
import { Banner, Button, DropdownMenu, IconButton } from "../../shared/ui";
import {
  useProfileQuery,
  useProfileRuntimeQuery,
  useGroupsQuery,
  useProxiesQuery,
  useFontSetsQuery,
  useSetDesiredStateMutation,
  useStopProfileMutation,
  useApplyConfigRestart,
} from "../profiles/useProfilesQuery";
import { useBrowserSession } from "./useBrowserSession";
import { deriveSessionStage } from "./session_stage";
import type { SessionDiagnosticsData, SessionStage } from "./types";
import { SESS_PAGE, SESS_STAGE, SESS_IFRAME, sessId } from "./session_keys";
import { useSessionFocus } from "./session_focus";
import { SessionHeader } from "./SessionHeader";
import { SessionStagePanelConnected } from "./session_stage_panel_connected";
import { SessionDetailsPanel } from "./SessionDetailsPanel";
import { FocusModeToolbar } from "./FocusModeToolbar";
import { ClipboardPermissionHint } from "./ClipboardPermissionHint";
import { DiagnosticsOverlay } from "./diagnostics_overlay";
import {
  NativeSurfaceCanvas,
  type SurfaceConnectionStatus,
} from "../../next_workbench/NativeSurfaceCanvas";

const DETAILS_OPEN_KEY = "cbrowser.session.details_open";

function readDetailsOpen(): boolean {
  try {
    return localStorage.getItem(DETAILS_OPEN_KEY) === "1";
  } catch {
    return false;
  }
}

function CenteredMessage({
  testId,
  text,
}: {
  testId: string;
  text: string;
}): JSX.Element {
  return (
    <div
      data-testid={testId}
      className="flex flex-1 items-center justify-center p-lg"
    >
      <span className="font-ui text-body-md text-on-surface-muted">{text}</span>
    </div>
  );
}

function LoadErrorView({
  testId,
  message,
  onRetry,
}: {
  testId: string;
  message: string;
  onRetry: () => void;
}): JSX.Element {
  const { t } = useI18n();
  return (
    <div
      data-testid={testId}
      className="flex flex-1 flex-col items-center justify-center gap-md p-lg"
    >
      <span className="font-ui text-body-md text-danger">
        {t("sessionLoadFailed", { error: message })}
      </span>
      <Button
        variant="primary"
        data-testid={sessId("load-retry", "profile")}
        onClick={onRetry}
      >
        {t("retryAction")}
      </Button>
    </div>
  );
}

interface PaneProps {
  id: string;
  profiles: ProfileCollectionItem[];
  picker: ReactNode;
  split: boolean;
  active: boolean;
  enlarged: boolean;
  onActivate: () => void;
  onEnlarge: () => void;
  onRemove: () => void;
}

export function SessionPane({
  id,
  profiles,
  picker,
  split,
  active,
  enlarged,
  onActivate,
  onEnlarge,
  onRemove,
}: PaneProps): JSX.Element {
  const { t } = useI18n();
  const client = useApiClient();
  const navigate = useNavigate();
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const [surfaceStatus, setSurfaceStatus] = useState<SurfaceConnectionStatus>({
    connected: false,
    hasFrames: false,
    framesDecoded: 0,
    errorMessage: null,
  });

  const activateRef = useRef(onActivate);
  activateRef.current = onActivate;
  const runtimeQuery = useProfileRuntimeQuery(id, client);
  const profileQuery = useProfileQuery(
    id,
    client,
    split && runtimeQuery.data?.observed_state === "stopped",
  );
  const groupsQuery = useGroupsQuery(client);
  const proxiesQuery = useProxiesQuery(client);
  const fontSetsQuery = useFontSetsQuery(client);

  const session = useBrowserSession(id, iframeRef, {
    apiClient: client,
    runtimeState: runtimeQuery.data?.observed_state ?? null,
  });

  const [detailsOpen, setDetailsOpen] = useState(readDetailsOpen);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const { focusMode, setFocusMode } = useSessionFocus();

  useEffect(() => {
    return () => setFocusMode(false);
  }, [setFocusMode]);

  const setDesiredStateMutation = useSetDesiredStateMutation(client);
  const stopMutation = useStopProfileMutation(client);
  const apply = useApplyConfigRestart(client);
  const applyScope = apply.scope(id);
  const headerPending = stopMutation.isPending || applyScope.isPending;
  const reloadKeyRef = useRef(session.reloadKey);
  reloadKeyRef.current = session.reloadKey;
  const handleApplyRestart = useCallback(() => {
    const before = reloadKeyRef.current;
    apply.apply(id, {
      onSuccess: () => {
        if (reloadKeyRef.current === before) session.reconnect();
      },
    });
  }, [apply, id, session]);
  const applyErrorMessage =
    applyScope.error?.message ??
    (applyScope.isError ? t("runtimeStateUnknown") : null);

  const handleDetailsOpenChange = useCallback((open: boolean) => {
    setDetailsOpen(open);
    try {
      localStorage.setItem(DETAILS_OPEN_KEY, open ? "1" : "0");
    } catch {
      return;
    }
  }, []);

  const profile = profileQuery.data ?? null;
  const runtime = runtimeQuery.data ?? null;
  const baseStage: SessionStage = deriveSessionStage(
    session.stage,
    runtime?.observed_state,
  );
  const stage: SessionStage =
    runtime?.observed_state === "running" && surfaceStatus.connected
      ? surfaceStatus.hasFrames
        ? "connected"
        : "media_waiting"
      : baseStage;
  const surfaceWsUrl =
    runtime?.observed_state === "running" && typeof window !== "undefined"
      ? `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}/stream/${encodeURIComponent(id)}/surface?_k=${session.reloadKey}`
      : undefined;
  const diagnosticsEnabled = diagnosticsOpen || stage !== "connected";
  useEffect(() => {
    session.diagnosticsSource?.setDiagnosticsEnabled(diagnosticsEnabled);
  }, [diagnosticsEnabled, session.diagnosticsSource]);
  useEffect(() => {
    if (!surfaceStatus.connected) {
      return;
    }
    session.diagnosticsSource?.ingestSurfaceTelemetry?.({
      connected: true,
      connectionState: "connected",
      iceConnectionState: "connected",
      signalingState: "stable",
      pair: null,
      tab_id: id,
      video: {
        framesDecoded: surfaceStatus.framesDecoded,
        keyFramesDecoded: surfaceStatus.framesDecoded > 0 ? 1 : 0,
        bytesReceived: 0,
        packetsLost: 0,
        packetsReceived: surfaceStatus.framesDecoded,
      },
      audio: {
        bytesReceived: surfaceStatus.audioBytesReceived ?? 0,
        packetsReceived: surfaceStatus.audioPacketsReceived ?? 0,
        packetsLost: 0,
        totalAudioEnergy: surfaceStatus.totalAudioEnergy ?? 0,
        trackIdentifier: "cbau-pcm0",
      },
    });
  }, [id, diagnosticsEnabled, surfaceStatus, session.diagnosticsSource]);
  const diagnosticsView: SessionDiagnosticsData = {
    ...session.diagnostics,
    stage,
    connectionState: surfaceStatus.connected ? "connected" : session.diagnostics.connectionState,
    framesDecoded: surfaceStatus.framesDecoded > 0 ? surfaceStatus.framesDecoded : session.diagnostics.framesDecoded,
    errorMessage: surfaceStatus.errorMessage ?? session.errorMessage ?? session.diagnostics.errorMessage,
  };
  const profileErrorStatus =
    profileQuery.error instanceof ApiError
      ? profileQuery.error.status
      : undefined;

  let pageBody: JSX.Element;
  if (profileQuery.isLoading || runtimeQuery.isLoading) {
    pageBody = (
      <CenteredMessage
        testId={sessId("loading", id)}
        text={t("sessionStageCheckingRuntime")}
      />
    );
  } else if (profileQuery.isError && profileErrorStatus !== 404) {
    pageBody = (
      <LoadErrorView
        testId={sessId("load-error", id)}
        message={profileQuery.error?.message ?? t("runtimeStateUnknown")}
        onRetry={() => profileQuery.refetch()}
      />
    );
  } else if (profileErrorStatus === 404 || !profile) {
    pageBody = (
      <CenteredMessage
        testId={sessId("not-found", id)}
        text={t("profileNotFound")}
      />
    );
  } else if (runtimeQuery.isError) {
    pageBody = (
      <LoadErrorView
        testId={sessId("load-error", id)}
        message={runtimeQuery.error?.message ?? t("runtimeStateUnknown")}
        onRetry={() => runtimeQuery.refetch()}
      />
    );
  } else {
    pageBody = (
      <div className="flex min-h-none flex-1 flex-col">
        <div className={focusMode || split ? "hidden" : "shrink-0"}>
          {!split && (
            <SessionHeader
              profile={profile}
              runtime={runtime}
              profiles={profiles}
              windowPicker={picker}
              groups={groupsQuery.data ?? []}
              audioMuted={session.audioMuted}
              diagnosticsOpen={diagnosticsOpen}
              detailsOpen={detailsOpen}
              focusMode={focusMode}
              isPending={headerPending}
              onAudioToggle={session.toggleAudio}
              onDiagnosticsToggle={() => setDiagnosticsOpen(!diagnosticsOpen)}
              onDetailsToggle={() => handleDetailsOpenChange(!detailsOpen)}
              onFocusToggle={() => setFocusMode(!focusMode)}
              onStop={() => stopMutation.mutate(id)}
              onApplyRestart={handleApplyRestart}
            />
          )}
        </div>
        <div
          className={`flex min-h-none flex-1 ${
            focusMode || split ? "p-none" : "gap-xs p-xs"
          }`}
        >
          <div
            data-testid={SESS_STAGE}
            style={split ? { containerType: "size" } : undefined}
            data-stage={stage}
            className={`relative min-w-none flex-1 overflow-hidden bg-stage ${
              focusMode || split ? "" : "rounded-md border border-outline"
            }`}
          >
            <NativeSurfaceCanvas
              profileId={id}
              remoteWidth={profile.screen_width || 1920}
              remoteHeight={profile.screen_height || 1080}
              focused={!split || active}
              clipboardMode={profile.clipboard_sync ? "paste_only" : "isolated"}
              audioMuted={session.audioMuted}
              wsUrl={surfaceWsUrl}
              testId={SESS_IFRAME}
              dataStage={stage}
              workbenchPane={split}
              onFocusRequest={() => activateRef.current()}
              onConnectionStateChange={setSurfaceStatus}
            />
            {stage === "connected" && (!split || active) ? (
              <ClipboardPermissionHint />
            ) : null}
            {setDesiredStateMutation.isError ? (
              <div className="pointer-events-none absolute inset-x-none top-none z-10 flex justify-center p-md">
                <div className="pointer-events-auto max-w-panel">
                  <Banner tone="danger" testId={sessId("launch", "error")}>
                    {t("sessionStartFailed", {
                      error:
                        setDesiredStateMutation.error instanceof Error
                          ? setDesiredStateMutation.error.message
                          : t("runtimeStateUnknown"),
                    })}
                  </Banner>
                </div>
              </div>
            ) : null}
            {applyErrorMessage ? (
              <div className="pointer-events-none absolute inset-x-none top-none z-10 flex justify-center p-md">
                <div className="pointer-events-auto max-w-panel">
                  <Banner tone="danger" testId={sessId("apply", "error")}>
                    {t("displayApplyFailed", { error: applyErrorMessage })}
                  </Banner>
                </div>
              </div>
            ) : null}
            {stage !== "connected" ? (
              <SessionStagePanelConnected
                compact={split && !enlarged}
                stage={stage}
                diagnostics={diagnosticsView}
                source={session.diagnosticsSource}
                onReconnect={session.reconnect}
                onViewStatus={() => navigate(`/profiles/${id}/config`)}
                onLaunch={() =>
                  setDesiredStateMutation.mutate({ id, state: "running" })
                }
              />
            ) : null}
            {diagnosticsOpen ? (
              <DiagnosticsOverlay
                diagnostics={diagnosticsView}
                source={session.diagnosticsSource}
                onClose={() => setDiagnosticsOpen(false)}
              />
            ) : null}
          </div>
          <div className={focusMode ? "hidden" : "flex"}>
            {!split && (
              <SessionDetailsPanel
                profile={profile}
                runtime={runtime}
                groups={groupsQuery.data ?? []}
                proxies={proxiesQuery.data ?? []}
                fontSets={fontSetsQuery.data?.items ?? []}
                open={detailsOpen}
                onApplyConfig={handleApplyRestart}
                applyPending={applyScope.isPending}
              />
            )}
          </div>
        </div>
        {focusMode ? (
          <FocusModeToolbar onExit={() => setFocusMode(false)} />
        ) : null}
      </div>
    );
  }

  const name =
    profile?.name ??
    profiles.find((p) => p.id === id)?.name ??
    t("profileNotFound");
  return (
    <div
      data-testid={SESS_PAGE}
      data-stage={stage}
      className="flex h-full min-h-none flex-col bg-background"
    >
      {split && (
        <header className="flex shrink-0 items-center overflow-hidden border-b border-outline bg-surface px-xs">
          <button
            type="button"
            data-testid="wb-activate"
            title={name}
            aria-pressed={active}
            aria-label={active ? name + " · " + t("wbActive") : name}
            onClick={onActivate}
            className="flex min-w-none flex-1 items-center gap-xs overflow-hidden text-left text-label-sm"
          >
            {active && (
              <Check
                aria-hidden="true"
                className="size-(--component-icon-xs-size) shrink-0 text-accent"
              />
            )}
            <span className="truncate">{name}</span>
          </button>
          <DropdownMenu
            ariaLabel={t("wbActions")}
            trigger={
              <IconButton
                data-testid="wb-actions"
                label={name + " · " + t("wbActions")}
              >
                <Ellipsis
                  aria-hidden="true"
                  className="size-(--component-icon-sm-size)"
                />
              </IconButton>
            }
            items={[
              {
                label: t(enlarged ? "wbRestore" : "wbEnlarge"),
                onSelect: onEnlarge,
              },
              {
                label: t(session.audioMuted ? "wbUnmute" : "wbMute"),
                onSelect: session.toggleAudio,
              },
              { label: t("sessionReconnect"), onSelect: session.reconnect },
              { label: t("wbRemove"), onSelect: onRemove },
            ]}
          />
        </header>
      )}
      {pageBody}
    </div>
  );
}
