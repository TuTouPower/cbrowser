import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type DragEvent,
  type JSX,
} from "react";
import { useNavigate } from "react-router";
import { motion } from "motion/react";
import {
  Ellipsis,
  GripVertical,
  Maximize2,
  Minimize2,
  VolumeX,
  X,
} from "lucide-react";
import { useI18n } from "../../i18n";
import { ApiError } from "../../shared/api/client";
import { useApiClient } from "../../shared/api/client_context";
import { environmentStatusDescriptor } from "../../shared/presentation";
import type {
  ProfileCollectionItem,
  ProfileResponse,
  ProfileRuntimeResponse,
} from "../../shared/api/types";
import {
  Banner,
  Button,
  DropdownMenu,
  IconButton,
  Presence,
  SPRING_CRISP,
  SPRING_SNAPPY,
  cn,
  useToast,
} from "../../shared/ui";
import {
  useApplyConfigRestart,
  useProfileQuery,
  useProfileRuntimeQuery,
  useSetDesiredStateMutation,
  useStopProfileMutation,
} from "../profiles/useProfilesQuery";
import { statusDotClass } from "./EnvironmentSwitcher";
import { DiagnosticsOverlay } from "./diagnostics_overlay";
import { SESS_IFRAME, SESS_PAGE, SESS_STAGE, sessId } from "./session_keys";
import { deriveSessionStage } from "./session_stage";
import { SessionStagePanelConnected } from "./session_stage_panel_connected";
import type { SessionDiagnosticsData, SessionStage } from "./types";
import { useBrowserSession } from "./useBrowserSession";
import {
  NativeSurfaceCanvas,
  type SurfaceConnectionStatus,
} from "../../next_workbench/NativeSurfaceCanvas";

export interface PaneLiveSnapshot {
  id: string;
  ready: boolean;
  profile: ProfileResponse | null;
  runtime: ProfileRuntimeResponse | null;
  audioMuted: boolean;
  isPending: boolean;
  applyPending: boolean;
  toggleAudio: () => void;
  applyRestart: () => void;
  stop: () => void;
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

export interface SessionPaneProps {
  id: string;
  profiles: ProfileCollectionItem[];
  workbenchIds: string[];
  split: boolean;
  active: boolean;
  enlarged: boolean;
  focusMode: boolean;
  diagnosticsOpen: boolean;
  onCloseDiagnostics: () => void;
  onActivate: () => void;
  onEnlarge: () => void;
  onRemove: () => void;
  onKeepOnly: () => void;
  onReplaceWith: (nextId: string) => void;
  onDragHeaderStart?: (event: DragEvent<HTMLElement>) => void;
  onDragHeaderEnd?: () => void;
  onSnapshotChange: (snapshot: PaneLiveSnapshot) => void;
}

export function SessionPane({
  id,
  profiles,
  workbenchIds,
  split,
  active,
  enlarged,
  focusMode,
  diagnosticsOpen,
  onCloseDiagnostics,
  onActivate,
  onEnlarge,
  onRemove,
  onKeepOnly,
  onReplaceWith,
  onDragHeaderStart,
  onDragHeaderEnd,
  onSnapshotChange,
}: SessionPaneProps): JSX.Element {
  const { t } = useI18n();
  const { show: showToast } = useToast();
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

  const session = useBrowserSession(id, iframeRef, {
    apiClient: client,
    runtimeState: runtimeQuery.data?.observed_state ?? null,
  });

  const setDesiredStateMutation = useSetDesiredStateMutation(client);
  const stopMutation = useStopProfileMutation(client);
  const apply = useApplyConfigRestart(client);
  const applyScope = apply.scope(id);
  const headerPending = stopMutation.isPending || applyScope.isPending;
  const actionsRef = useRef({
    id,
    reloadKey: session.reloadKey,
    reconnect: session.reconnect,
    toggleAudio: session.toggleAudio,
    apply: apply.apply,
    stop: stopMutation.mutate,
  });
  actionsRef.current = {
    id,
    reloadKey: session.reloadKey,
    reconnect: session.reconnect,
    toggleAudio: session.toggleAudio,
    apply: apply.apply,
    stop: stopMutation.mutate,
  };

  const handleApplyRestart = useCallback(() => {
    const cur = actionsRef.current;
    const before = cur.reloadKey;
    cur.apply(cur.id, {
      onSuccess: () => {
        if (actionsRef.current.reloadKey === before) {
          actionsRef.current.reconnect();
        }
      },
    });
  }, []);

  const handleStop = useCallback(() => {
    actionsRef.current.stop(actionsRef.current.id);
  }, []);

  const handleToggleAudio = useCallback(() => {
    actionsRef.current.toggleAudio();
  }, []);

  const profile = profileQuery.data ?? null;
  const runtime = runtimeQuery.data ?? null;
  const ready =
    !profileQuery.isLoading &&
    !runtimeQuery.isLoading &&
    !profileQuery.isError &&
    !runtimeQuery.isError &&
    Boolean(profile);
  const snapshotCbRef = useRef(onSnapshotChange);
  snapshotCbRef.current = onSnapshotChange;

  // t134 (p207): commit-phase sync ensures parent SessionHeader reflects
  // audioMuted / pending state in the same frame before browser paint.
  useLayoutEffect(() => {
    snapshotCbRef.current({
      id,
      ready,
      profile,
      runtime,
      audioMuted: session.audioMuted,
      isPending: headerPending,
      applyPending: applyScope.isPending,
      toggleAudio: handleToggleAudio,
      applyRestart: handleApplyRestart,
      stop: handleStop,
    });
  }, [
    id,
    ready,
    profile,
    runtime,
    session.audioMuted,
    headerPending,
    applyScope.isPending,
    handleToggleAudio,
    handleApplyRestart,
    handleStop,
  ]);

  const applyErrorMessage =
    applyScope.error?.message ??
    (applyScope.isError ? t("runtimeStateUnknown") : null);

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
    if (!surfaceStatus.connected) return;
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
    connectionState: surfaceStatus.connected
      ? "connected"
      : session.diagnostics.connectionState,
    framesDecoded:
      surfaceStatus.framesDecoded > 0
        ? surfaceStatus.framesDecoded
        : session.diagnostics.framesDecoded,
    errorMessage:
      surfaceStatus.errorMessage ??
      session.errorMessage ??
      session.diagnostics.errorMessage,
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
    const canvasNode = (
      <NativeSurfaceCanvas
        profileId={id}
        remoteWidth={profile.screen_width || 1920}
        remoteHeight={profile.screen_height || 1080}
        focused={!split || active}
        clipboardMode={profile.clipboard_sync ? "seamless" : "isolated"}
        audioMuted={session.audioMuted}
        wsUrl={surfaceWsUrl}
        testId={SESS_IFRAME}
        dataStage={stage}
        workbenchPane={split}
        onFocusRequest={() => activateRef.current()}
        onConnectionStateChange={setSurfaceStatus}
        onHostClipboardWriteFailure={(reason) => {
          showToast(
            t(
              reason === "insecure_context"
                ? "sessionClipboardInsecureContext"
                : "sessionClipboardWriteFailed",
            ),
            3000,
          );
        }}
      />
    );
    pageBody = (
      <div className="flex min-h-none flex-1 flex-col">
        <div
          data-testid={SESS_STAGE}
          style={split ? { containerType: "size" } : undefined}
          data-stage={stage}
          className={`relative flex min-w-none flex-1 overflow-hidden bg-stage ${
            focusMode || split ? "p-2xs" : "rounded-md shadow-card"
          }`}
        >
          <div
            data-testid={split ? "wb-surface-frame" : undefined}
            className={
              split
                ? "flex h-full w-full overflow-hidden rounded-sm border border-outline"
                : "flex h-full w-full"
            }
          >
            {canvasNode}
          </div>
          <Presence initial={false}>
            {setDesiredStateMutation.isError ? (
              <motion.div
                key="launch-error"
                initial={{ opacity: 0, y: -8, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: -6, scale: 0.98 }}
                transition={SPRING_SNAPPY}
                className="pointer-events-none absolute inset-x-none top-none z-10 flex justify-center p-md"
              >
                <div className="pointer-events-auto max-w-panel rounded-md shadow-lg">
                  <Banner tone="danger" testId={sessId("launch", "error")}>
                    {t("sessionStartFailed", {
                      error:
                        setDesiredStateMutation.error instanceof Error
                          ? setDesiredStateMutation.error.message
                          : t("runtimeStateUnknown"),
                    })}
                  </Banner>
                </div>
              </motion.div>
            ) : null}
          </Presence>
          <Presence initial={false}>
            {applyErrorMessage ? (
              <motion.div
                key="apply-error"
                initial={{ opacity: 0, y: -8, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: -6, scale: 0.98 }}
                transition={SPRING_SNAPPY}
                className="pointer-events-none absolute inset-x-none top-none z-10 flex justify-center p-md"
              >
                <div className="pointer-events-auto max-w-panel rounded-md shadow-lg">
                  <Banner tone="danger" testId={sessId("apply", "error")}>
                    {t("displayApplyFailed", { error: applyErrorMessage })}
                  </Banner>
                </div>
              </motion.div>
            ) : null}
          </Presence>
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
              onClose={onCloseDiagnostics}
            />
          ) : null}
        </div>
      </div>
    );
  }

  const name =
    profile?.name ??
    profiles.find((p) => p.id === id)?.name ??
    t("profileNotFound");
  const statusTone = environmentStatusDescriptor(runtime?.observed_state).tone;
  const replacementCandidates = profiles
    .filter(
      (p) =>
        !workbenchIds.includes(p.id) && p.runtime?.observed_state === "running",
    )
    .slice(0, 5);

  return (
    <div
      data-testid={SESS_PAGE}
      data-stage={stage}
      className="flex h-full min-h-none flex-col bg-background"
    >
      {split && !focusMode ? (
        <header
          data-testid="wb-pane-header"
          draggable
          onDragStart={onDragHeaderStart}
          onDragEnd={onDragHeaderEnd}
          className={cn(
            "flex shrink-0 items-center gap-xs overflow-hidden border-b border-outline px-xs py-2xs transition-colors",
            active ? "bg-surface-raised" : "bg-surface",
          )}
        >
          <GripVertical
            data-testid="wb-pane-drag-handle"
            aria-hidden="true"
            className="size-(--component-icon-xs-size) shrink-0 cursor-grab text-on-surface-muted active:cursor-grabbing"
          />
          <button
            type="button"
            data-testid="wb-activate"
            title={name}
            aria-pressed={active}
            aria-label={active ? `${name} · ${t("wbActive")}` : name}
            onClick={onActivate}
            className={cn(
              "tactile-press flex min-w-none flex-1 cursor-pointer items-center gap-xs overflow-hidden rounded-sm px-2xs py-2xs text-left font-ui text-label-sm transition-colors hover:bg-surface-hover",
              active ? "text-on-surface" : "text-on-surface-muted",
            )}
          >
            <span
              aria-hidden="true"
              className={statusDotClass(statusTone)}
            />
            <span className="truncate">{name}</span>
            <Presence initial={false}>
              {session.audioMuted ? (
                <motion.span
                  key="muted"
                  initial={{ opacity: 0, scale: 0.7 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.7 }}
                  transition={SPRING_CRISP}
                  className="inline-flex shrink-0"
                >
                  <VolumeX
                    data-testid="wb-pane-muted-badge"
                    aria-hidden="true"
                    className="size-(--component-icon-xs-size) shrink-0 text-warning"
                  />
                </motion.span>
              ) : null}
            </Presence>
            <Presence initial={false}>
              {runtime?.config_pending ? (
                <motion.span
                  key="pending"
                  data-testid="wb-pane-pending-badge"
                  aria-hidden="true"
                  initial={{ opacity: 0, scale: 0.6 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0, scale: 0.6 }}
                  transition={SPRING_CRISP}
                  className="size-(--component-group-chip-size) shrink-0 rounded-full bg-warning"
                />
              ) : null}
            </Presence>
          </button>
          <IconButton
            data-testid="wb-pane-enlarge"
            label={t(enlarged ? "wbRestore" : "wbEnlarge")}
            title={t(enlarged ? "wbRestore" : "wbEnlarge")}
            onClick={onEnlarge}
            className={enlarged ? "bg-accent-subtle text-accent hover:bg-accent-subtle" : ""}
          >
            {enlarged ? (
              <Minimize2
                aria-hidden="true"
                className="size-(--component-icon-sm-size)"
              />
            ) : (
              <Maximize2
                aria-hidden="true"
                className="size-(--component-icon-sm-size)"
              />
            )}
          </IconButton>
          <IconButton
            data-testid="wb-pane-remove"
            label={t("wbRemove")}
            title={t("wbRemove")}
            onClick={onRemove}
          >
            <X
              aria-hidden="true"
              className="size-(--component-icon-sm-size)"
            />
          </IconButton>
          <DropdownMenu
            ariaLabel={t("wbActions")}
            trigger={
              <IconButton
                data-testid="wb-actions"
                label={`${name} · ${t("wbActions")}`}
              >
                <Ellipsis
                  aria-hidden="true"
                  className="size-(--component-icon-sm-size)"
                />
              </IconButton>
            }
            items={[
              {
                label: t("wbKeepOnly"),
                onSelect: onKeepOnly,
              },
              ...replacementCandidates.map((candidate) => ({
                label: `${t("wbReplaceEnv")}: ${candidate.name}`,
                onSelect: () => onReplaceWith(candidate.id),
              })),
              {
                label: t("sessionReconnect"),
                onSelect: session.reconnect,
              },
              {
                label: t(session.audioMuted ? "wbUnmute" : "wbMute"),
                onSelect: session.toggleAudio,
              },
              {
                label: t("wbOpenNewTab"),
                onSelect: () => {
                  window.open(
                    `/session/${encodeURIComponent(id)}`,
                    "_blank",
                    "noopener,noreferrer",
                  );
                },
              },
              {
                label: t("sessStop"),
                onSelect: handleStop,
              },
            ]}
          />
        </header>
      ) : null}
      {pageBody}
    </div>
  );
}
