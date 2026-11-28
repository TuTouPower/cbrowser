import { useState, useEffect, useCallback, useRef } from "react";
import { sendAudioPipelineControl } from "./audio_control";
import {
  SessionDiagnosticsData,
  SessionStage,
  type SelkiesIframeWindow,
  type SelkiesStats,
} from "./types";
import {
  deriveSessionStage,
  isRecoverableTerminalStage,
  isTerminalStage,
  type RuntimeObservedState,
} from "./session_stage";
import {
  SessionDiagnosticsSource,
  type ConnectionSnapshot,
} from "./diagnostics_source";
import { useI18n } from "../../i18n";
import { ApiClient, defaultApiClient } from "../../shared/api/client";

interface UseBrowserSessionOptions {
  initialStage?: SessionStage;
  errorMessage?: string;
  diagnostics?: Partial<SessionDiagnosticsData>;
  apiClient?: ApiClient;
  mediaTimeoutMs?: number;
  iceDisconnectGraceMs?: number;
  transportRecoveryWindowMs?: number;
  runtimeState?: RuntimeObservedState | null;
}

// WebRTC "disconnected" often self-heals; only a persistent one is a failure.
const DEFAULT_ICE_DISCONNECT_GRACE_MS = 5000;
// t026 AC-011: a first-connection signaling drop while the transport
// layer reports "recovering" is presented as recovery, and only an
// explicit transport failure or an exhausted window is a failure.
const DEFAULT_TRANSPORT_RECOVERY_WINDOW_MS = 30000;
const TRANSPORT_RECOVERY_POLL_MS = 2000;

export function useBrowserSession(
  profileId: string,
  iframeRef: React.RefObject<HTMLIFrameElement | null>,
  options: UseBrowserSessionOptions = {}
) {
  const { t } = useI18n();
  // Effects always read the latest translator through this ref. Depending
  // on the t function identity instead would re-run the runtime check (and
  // reset an already connected session) whenever the language changes (A17).
  const tRef = useRef(t);
  tRef.current = t;
  const [stage, setStage] = useState<SessionStage>(
    options.initialStage || "checking_runtime"
  );
  const [errorMessage, setErrorMessage] = useState<string | null>(
    options.errorMessage || null
  );
  const [reloadKey, setReloadKey] = useState<number>(0);
  // Per-tab isolated mute preference (t074 AC-002): sessionStorage is
  // already private to this browser tab, so two tabs on the same Profile
  // never share the value; refreshing this tab keeps it.
  const audioMutedKey = `cbrowser.session.audio_muted.${profileId}`;
  const [audioMuted, setAudioMuted] = useState<boolean>(() => {
    try {
      return sessionStorage.getItem(audioMutedKey) === "true";
    } catch {
      return false;
    }
  });
  const [diagData, setDiagData] = useState<SessionDiagnosticsData>({
    stage: options.initialStage || "checking_runtime",
    profileId,
    ...options.diagnostics,
  });

  const mediaTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const wsCloseTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const iceDisconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const transportRecoveryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(
    null
  );
  const apiClientRef = useRef<ApiClient>(options.apiClient || defaultApiClient);
  apiClientRef.current = options.apiClient || defaultApiClient;
  const mountedRef = useRef<boolean>(true);
  const audioMutedRef = useRef<boolean>(audioMuted);
  const stageRef = useRef<SessionStage>(
    options.initialStage || "checking_runtime"
  );
  const wasConnectedRef = useRef<boolean>(
    (options.initialStage || "checking_runtime") === "connected"
  );
  const prevRuntimeRef = useRef<RuntimeObservedState | null | undefined>(
    options.runtimeState
  );
  const runtimeStateRef = useRef<RuntimeObservedState | null | undefined>(
    options.runtimeState
  );
  runtimeStateRef.current = options.runtimeState;
  // t058 A39: whether the runtime first check has settled for the current
  // profile, and which generation's transport recovery poll a non-running
  // verdict cancelled.
  const runtimeCheckDoneRef = useRef<boolean>(false);
  const runtimeCheckDoneProfileRef = useRef<string | null>(null);
  const recoveryCancelledGenRef = useRef<number | null>(null);
  const prevProfileIdRef = useRef<string>(profileId);
  const webLocksUnavailableRef = useRef<boolean>(false);
  const generationRef = useRef<number>(0);
  const lastGenerationKeyRef = useRef<string>("");

  const generationKey = `${profileId}:${reloadKey}`;
  if (lastGenerationKeyRef.current !== generationKey) {
    lastGenerationKeyRef.current = generationKey;
    generationRef.current += 1;
  }
  const generation = generationRef.current;

  const effectiveStage = deriveSessionStage(stage, options.runtimeState);
  const effectiveStageRef = useRef<SessionStage>(effectiveStage);
  effectiveStageRef.current = effectiveStage;

  const isCurrent = useCallback(
    (gen: number): boolean =>
      mountedRef.current && gen === generationRef.current,
    []
  );

  const clearTimer = useCallback(
    (ref: React.MutableRefObject<ReturnType<typeof setTimeout> | null>) => {
      if (ref.current !== null) {
        clearTimeout(ref.current);
        ref.current = null;
      }
    },
    []
  );

  const clearAllTimers = useCallback(() => {
    clearTimer(mediaTimerRef);
    clearTimer(wsCloseTimerRef);
    clearTimer(iceDisconnectTimerRef);
    clearTimer(transportRecoveryTimerRef);
  }, [clearTimer]);

  // t058 A39: cancel the transport recovery poll of one generation. The
  // poll loop re-checks the flag after every await, so an in-flight poll
  // stops at its next step instead of reconnecting a stopped profile.
  const cancelRecoveryPoll = useCallback(
    (gen: number) => {
      recoveryCancelledGenRef.current = gen;
      clearTimer(transportRecoveryTimerRef);
    },
    [clearTimer]
  );

  const readStats = useCallback(async (): Promise<SelkiesStats | null> => {
    const win = iframeRef.current?.contentWindow as
      | SelkiesIframeWindow
      | null
      | undefined;
    if (!win || typeof win.__getWebRTCStats !== "function") return null;
    try {
      return await win.__getWebRTCStats();
    } catch {
      return null;
    }
  }, [iframeRef]);

  const handleConnectionSignal = useCallback(
    (connection: ConnectionSnapshot) => {
      const gen = generationRef.current;
      if (!isCurrent(gen)) return;
      setDiagData((prev) => {
        const connectionState = connection.connectionState ?? prev.connectionState;
        const iceConnectionState =
          connection.iceConnectionState ?? prev.iceConnectionState;
        const signalingState =
          connection.signalingState ?? prev.signalingState;
        if (
          prev.connectionState === connectionState &&
          prev.iceConnectionState === iceConnectionState &&
          prev.signalingState === signalingState
        ) {
          return prev;
        }
        return { ...prev, connectionState, iceConnectionState, signalingState };
      });
      if (
        effectiveStageRef.current === "connected" &&
        connection.connectionState === "closed"
      ) {
        // A closed peer can stop emitting events. Keep sampling in case the
        // official client creates a replacement on its own.
        setStage("media_no_frames");
        setErrorMessage(tRef.current("iceConnectivityLost"));
        return;
      }
      if (
        connection.hasFrames &&
        stageRef.current !== "connected" &&
        effectiveStageRef.current !== "stopping" &&
        effectiveStageRef.current !== "error" &&
        // t058 A25: frames only advance the session while the backend is
        // not stopped/error. A late frame signal for a stopped backend
        // must not connect the session or start the audio pipeline.
        runtimeStateRef.current !== "stopped" &&
        runtimeStateRef.current !== "error"
      ) {
        // P1-E: media_no_frames 等可恢复态有帧即回 connected，无需手动
        // Reconnect；同时清除超时错误文案。
        setStage("connected");
        setErrorMessage(null);
        clearTimer(mediaTimerRef);
      }
    },
    [isCurrent, clearTimer]
  );

  const sourceRef = useRef<SessionDiagnosticsSource | null>(null);
  if (sourceRef.current === null) {
    sourceRef.current = new SessionDiagnosticsSource({
      readStats,
      onConnectionSignal: handleConnectionSignal,
    });
  }
  const diagnosticsSource = sourceRef.current;

  useEffect(() => {
    diagnosticsSource.setGeneration(generation);
  }, [diagnosticsSource, generation]);

  useEffect(() => {
    // P1-E: 可恢复 terminal 态（media_no_frames）保持采样以便有帧自愈；
    // 最终态才停采。
    diagnosticsSource.setActive(
      !isTerminalStage(effectiveStage) ||
        isRecoverableTerminalStage(effectiveStage)
    );
  }, [diagnosticsSource, effectiveStage, generation]);

  useEffect(() => {
    diagnosticsSource.setMuted(audioMuted);
  }, [diagnosticsSource, audioMuted]);

  useEffect(() => {
    if (options.initialStage) {
      setStage(options.initialStage);
    }
  }, [options.initialStage]);

  useEffect(() => {
    if (options.errorMessage !== undefined) {
      setErrorMessage(options.errorMessage);
    }
  }, [options.errorMessage]);

  useEffect(() => {
    if (options.diagnostics) {
      setDiagData((prev) => ({
        ...prev,
        ...options.diagnostics,
      }));
    }
  }, [options.diagnostics]);

  useEffect(() => {
    audioMutedRef.current = audioMuted;
  }, [audioMuted]);

  useEffect(() => {
    stageRef.current = stage;
    if (stage === "connected") {
      wasConnectedRef.current = true;
    }
  }, [stage]);

  useEffect(() => {
    if (isTerminalStage(effectiveStage)) {
      clearTimer(mediaTimerRef);
      clearTimer(wsCloseTimerRef);
      clearTimer(iceDisconnectTimerRef);
      clearTimer(transportRecoveryTimerRef);
    }
  }, [effectiveStage, generation, clearTimer]);

  const applyAudioState = useCallback(
    (enabled: boolean) => {
      const win = iframeRef.current?.contentWindow;
      if (!win) return;
      sendAudioPipelineControl(win, window.location.origin, enabled);
    },
    [iframeRef]
  );

  const toggleAudio = useCallback(() => {
    const nextMuted = !audioMutedRef.current;
    audioMutedRef.current = nextMuted;
    setAudioMuted(nextMuted);
    try {
      sessionStorage.setItem(audioMutedKey, nextMuted ? "true" : "false");
    } catch {
      // Storage unavailable: keep the in-memory state for this session.
    }
    applyAudioState(!nextMuted);
  }, [applyAudioState, audioMutedKey]);

  const reconnect = useCallback(() => {
    clearAllTimers();
    setErrorMessage(null);
    webLocksUnavailableRef.current = false;
    setStage("reconnecting");
    setReloadKey((k) => k + 1);
  }, [clearAllTimers]);

  // P1-11: runtime 从非 running 进入 running/starting 时推进阶段或触发
  // reloadKey，stopped/starting 后 Launch 不再卡 runtime_not_ready。
  // 初挂载 prev 为 null/undefined 时不触发，避免首屏双重加载。
  // P1-E: 跨 Profile 切换重置 prevRuntimeRef，避免旧 Profile 的 stopped
  // 叠加新 Profile 的 running 误触发 reload。
  useEffect(() => {
    if (prevProfileIdRef.current !== profileId) {
      prevProfileIdRef.current = profileId;
      prevRuntimeRef.current = options.runtimeState;
      return;
    }
    const prev = prevRuntimeRef.current;
    const next = options.runtimeState;
    if (prev === next) return;
    prevRuntimeRef.current = next;
    const prevExplicitNonRunning =
      prev === "stopped" ||
      prev === "starting" ||
      prev === "stopping" ||
      prev === "error";
    if (!prevExplicitNonRunning) return;
    if (next === "running") {
      if (stageRef.current !== "reconnecting") {
        reconnect();
      }
    } else if (next === "starting") {
      if (
        stageRef.current === "runtime_not_ready" ||
        stageRef.current === "checking_runtime"
      ) {
        setStage("connecting_signaling");
      }
    }
  }, [profileId, options.runtimeState, reconnect]);

  // t058 A39: the runtime first check settles the first time runtimeState
  // becomes non-null for the current profile. A non-running verdict — or a
  // later move to stopped/error — cancels the same generation's transport
  // recovery poll, so a stale poll can never overwrite the diagnosed
  // state. A running verdict re-arms recovery for the generation.
  useEffect(() => {
    if (runtimeCheckDoneProfileRef.current !== profileId) {
      runtimeCheckDoneProfileRef.current = profileId;
      runtimeCheckDoneRef.current = false;
      recoveryCancelledGenRef.current = null;
    }
    const observed = options.runtimeState;
    if (observed == null) return;
    if (observed === "running") {
      runtimeCheckDoneRef.current = true;
      recoveryCancelledGenRef.current = null;
      return;
    }
    if (!runtimeCheckDoneRef.current) {
      runtimeCheckDoneRef.current = true;
      cancelRecoveryPoll(generationRef.current);
      return;
    }
    if (observed === "stopped" || observed === "error") {
      cancelRecoveryPoll(generationRef.current);
    }
  }, [profileId, options.runtimeState, cancelRecoveryPoll]);

  const failSignaling = useCallback((code: number) => {
    setStage("signaling_failed");
    setErrorMessage(tRef.current("signalingDisconnected", { code }));
  }, []);

  // First-connection signaling drop (t026 AC-011): while the transport
  // layer is recovering, present recovery and poll within a bounded
  // window; only an explicit transport failure or the window expiring
  // turns this into signaling_failed.
  const handleInitialSignalingClose = useCallback(
    (code: number) => {
      const gen = generationRef.current;
      const windowMs =
        options.transportRecoveryWindowMs ??
        DEFAULT_TRANSPORT_RECOVERY_WINDOW_MS;
      const deadline = Date.now() + windowMs;
      setStage("reconnecting");
      const poll = async (): Promise<void> => {
        if (!isCurrent(gen)) return;
        if (recoveryCancelledGenRef.current === gen) return;
        let transportState: string | undefined;
        try {
          const data = await apiClientRef.current.profiles.getRuntime(profileId);
          transportState = data.transport?.transport_state ?? undefined;
        } catch {
          transportState = undefined;
        }
        if (!isCurrent(gen)) return;
        if (recoveryCancelledGenRef.current === gen) return;
        if (transportState === "ready") {
          reconnect();
          return;
        }
        if (transportState === "failed" || Date.now() >= deadline) {
          failSignaling(code);
          return;
        }
        transportRecoveryTimerRef.current = setTimeout(() => {
          transportRecoveryTimerRef.current = null;
          void poll();
        }, TRANSPORT_RECOVERY_POLL_MS);
      };
      void poll();
    },
    [
      profileId,
      reconnect,
      failSignaling,
      options.transportRecoveryWindowMs,
      isCurrent,
    ]
  );

  // t058 A25: stage and error message are derived from the runtimeQuery
  // input (options.runtimeState), never from a hook-side runtime read.
  // Only a stage still waiting on the runtime verdict moves; a live or
  // diagnostic stage is left alone. No runtime data yet means no verdict
  // and no error message: a single failed read must never surface as an
  // error while the stage is healthy (AC-004).
  useEffect(() => {
    if (options.initialStage) return;
    const observed = options.runtimeState;
    if (observed == null) return;
    const waiting =
      stageRef.current === "checking_runtime" ||
      stageRef.current === "runtime_not_ready" ||
      stageRef.current === "reconnecting";
    if (!waiting) return;
    if (observed === "stopping") {
      setStage("stopping");
      setErrorMessage(null);
    } else if (observed === "error") {
      setStage("error");
      setErrorMessage(
        tRef.current("runtimeReportedError", {
          state: observed,
        })
      );
    } else if (observed === "running" || observed === "starting") {
      setStage("connecting_signaling");
      setErrorMessage(null);
    } else {
      setStage("runtime_not_ready");
      setErrorMessage(
        tRef.current("runtimeNotRunning", {
          state: observed || tRef.current("runtimeStateUnknown"),
        })
      );
    }
  }, [profileId, options.runtimeState, options.initialStage, reloadKey]);

  // Handle postMessage events from iframe adapter
  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      const iframeWindow = iframeRef.current?.contentWindow;
      if (!iframeWindow) return;
      if (event.source !== iframeWindow) return;
      if (event.origin !== window.location.origin) return;
      if (!event.data || typeof event.data !== "object") return;
      const { type, connectionState, iceConnectionState, signalingState, code } =
        event.data;
      const gen = generationRef.current;

      // CBROWSER_WS_CLOSE / CBROWSER_PC_STATE are expected transport fallout
      // on a diagnostic stage. CBROWSER_LIFECYCLE_STALE is an explicit
      // rebuild request after a broken PeerConnection and must reconnect
      // even while the recovery UI is shown.
      if (
        isTerminalStage(effectiveStageRef.current) &&
        (type === "CBROWSER_WS_CLOSE" || type === "CBROWSER_PC_STATE")
      ) {
        return;
      }

      if (type === "CBROWSER_PC_STATE") {
        setDiagData((prev) => ({
          ...prev,
          connectionState,
          iceConnectionState,
          signalingState,
        }));

        const disconnected =
          iceConnectionState === "disconnected" ||
          connectionState === "disconnected";
        if (!disconnected && iceDisconnectTimerRef.current) {
          clearTimeout(iceDisconnectTimerRef.current);
          iceDisconnectTimerRef.current = null;
        }

        if (
          iceConnectionState === "failed" ||
          connectionState === "failed"
        ) {
          if (iceDisconnectTimerRef.current) {
            clearTimeout(iceDisconnectTimerRef.current);
            iceDisconnectTimerRef.current = null;
          }
          setStage("ice_failed");
          setErrorMessage(tRef.current("iceConnectivityCheckFailed"));
        } else if (disconnected) {
          if (!iceDisconnectTimerRef.current) {
            iceDisconnectTimerRef.current = setTimeout(() => {
              iceDisconnectTimerRef.current = null;
              if (!isCurrent(gen)) return;
              setStage("ice_failed");
              setErrorMessage(tRef.current("iceConnectivityLost"));
            }, options.iceDisconnectGraceMs ?? DEFAULT_ICE_DISCONNECT_GRACE_MS);
          }
        } else if (
          connectionState === "connected" ||
          iceConnectionState === "connected"
        ) {
          setStage((prev) => (prev !== "connected" ? "media_waiting" : prev));
        }
      } else if (type === "CBROWSER_WEB_LOCKS_UNAVAILABLE") {
        webLocksUnavailableRef.current = true;
        setStage("web_locks_unavailable");
        setErrorMessage(tRef.current("webLocksUnavailable"));
      } else if (type === "CBROWSER_WS_CLOSE") {
        if (webLocksUnavailableRef.current) {
          return;
        }
        if (code && code !== 1000) {
          if (wasConnectedRef.current) {
            // Give the official client a chance to resume the session with its
            // existing resume_key; rebuild the iframe only if it stays broken.
            setStage("reconnecting");
            if (wsCloseTimerRef.current) clearTimeout(wsCloseTimerRef.current);
            wsCloseTimerRef.current = setTimeout(async () => {
              wsCloseTimerRef.current = null;
              if (!isCurrent(gen)) return;
              const win = iframeRef.current?.contentWindow as
                | SelkiesIframeWindow
                | null
                | undefined;
              let healthy = false;
              if (win && typeof win.__getWebRTCStats === "function") {
                const stats = await readStats();
                if (!isCurrent(gen)) return;
                healthy = Boolean(stats && stats.connected);
              }
              if (!healthy) {
                reconnect();
              } else if (effectiveStageRef.current === "reconnecting") {
                // t061 AC-006: the media never broke — only the signaling
                // socket did. The diagnostics source stays silent because
                // the ConnectionSnapshot is unchanged, so this check is
                // the only exit from the recovery presentation: converge
                // back to connected without rebuilding the iframe.
                setStage("connected");
                setErrorMessage(null);
              }
            }, 5000);
          } else if (!runtimeCheckDoneRef.current) {
            // t058 A39: the runtime first check has not settled yet — record
            // the close and start no recovery; the settled check decides.
            setDiagData((prev) => ({ ...prev, signalingCloseCode: code }));
          } else {
            handleInitialSignalingClose(code);
          }
        }
      } else if (type === "CBROWSER_LIFECYCLE_STALE") {
        const current = stageRef.current;
        if (current !== "reconnecting" && current !== "connecting_signaling") {
          reconnect();
        }
      }
    };

    window.addEventListener("message", handleMessage);
    return () => {
      window.removeEventListener("message", handleMessage);
    };
  }, [
    reconnect,
    iframeRef,
    options.iceDisconnectGraceMs,
    handleInitialSignalingClose,
    readStats,
    isCurrent,
  ]);

  // Once the session is live, align the official audio pipeline with this page's
  // own mute state (START_AUDIO/STOP_AUDIO), never with another page.
  useEffect(() => {
    if (stage === "connected") {
      applyAudioState(!audioMutedRef.current);
    }
  }, [stage, applyAudioState]);

  // Media frames timeout check (AC-007)
  useEffect(() => {
    if (stage === "media_waiting") {
      const gen = generationRef.current;
      const timeoutMs = options.mediaTimeoutMs || 10000;
      mediaTimerRef.current = setTimeout(() => {
        mediaTimerRef.current = null;
        if (!isCurrent(gen)) return;
        setStage((curr) =>
          curr === "media_waiting" ? "media_no_frames" : curr
        );
        setErrorMessage(tRef.current("mediaFramesTimeout"));
      }, timeoutMs);

      return () => {
        clearTimer(mediaTimerRef);
      };
    }
  }, [stage, options.mediaTimeoutMs, isCurrent, clearTimer]);

  // Page Lifecycle & bfcache reactivation (AC-007)
  useEffect(() => {
    const handleHostReactivate = () => {
      const win = iframeRef.current?.contentWindow as
        | SelkiesIframeWindow
        | null
        | undefined;
      if (win && typeof win.__getWebRTCStats === "function") {
        const gen = generationRef.current;
        readStats()
          .then((stats) => {
            if (!isCurrent(gen)) return;
            if (!stats || !stats.connected) {
              reconnect();
            }
          })
          .catch(() => {
            if (isCurrent(gen)) reconnect();
          });
      }
    };

    document.addEventListener("resume", handleHostReactivate);
    const handlePageShow = (event: PageTransitionEvent) => {
      if (event.persisted) handleHostReactivate();
    };
    window.addEventListener("pageshow", handlePageShow);

    return () => {
      document.removeEventListener("resume", handleHostReactivate);
      window.removeEventListener("pageshow", handlePageShow);
    };
  }, [reconnect, iframeRef, readStats, isCurrent]);

  // AC-003: On unmount, only clean up timers and release iframe reference.
  // NEVER call profile stop API or desired-state PATCH.
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearAllTimers();
      diagnosticsSource.dispose();
      if (iframeRef.current) {
        iframeRef.current.src = "about:blank";
      }
    };
  }, [iframeRef, clearAllTimers, diagnosticsSource]);

  return {
    stage,
    diagnostics: diagData,
    errorMessage,
    reloadKey,
    reconnect,
    audioMuted,
    toggleAudio,
    generation,
    diagnosticsSource,
  };
}
