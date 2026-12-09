/**
 * Clean-slate 1-6 split-screen Workbench page with zero-remount fullscreen focus,
 * environment quick switcher, drag-and-drop pane swap, visible keyboard+mouse
 * split divider, 3-tier clipboard selector, and right 300px copy/details drawer.
 *
 * Uses strictly semantic design tokens (zero hex literals or default palette classes).
 */

import { useState, type DragEvent, type KeyboardEvent } from "react";
import { RollingNumber, cn } from "../shared/ui";
import { canWriteClipboard } from "../shared/clipboard";
import { NativeSurfaceCanvas, type ClipboardTier } from "./NativeSurfaceCanvas";

export interface WorkbenchEnvironmentItem {
  readonly profileId: string;
  readonly name: string;
  readonly observedState: "running" | "sleeping" | "stopped" | "starting" | "stopping" | "error";
  readonly remoteWidth: number;
  readonly remoteHeight: number;
  readonly proxyLabel: string;
  readonly platformLabel: string;
}

export interface WorkbenchSessionPageProps {
  readonly environments: readonly WorkbenchEnvironmentItem[];
  readonly initialOpenIds: readonly string[];
  readonly buildWsUrl?: (profileId: string) => string;
  readonly sendWireMessage?: (profileId: string, payload: Record<string, unknown>) => void;
}

export function WorkbenchSessionPage({
  environments,
  initialOpenIds,
  buildWsUrl,
  sendWireMessage,
}: WorkbenchSessionPageProps) {
  const [openIds, setOpenIds] = useState<string[]>(() => initialOpenIds.slice(0, 6));
  const [focusedId, setFocusedId] = useState<string | null>(() => initialOpenIds[0] ?? null);
  const [primaryRatioPercent, setPrimaryRatioPercent] = useState<number>(50);
  const [focusFullscreen, setFocusFullscreen] = useState<boolean>(false);
  const [detailsOpen, setDetailsOpen] = useState<boolean>(false);
  const [clipboardMode, setClipboardMode] = useState<ClipboardTier>("paste_only");
  const [mutedByProfile, setMutedByProfile] = useState<Record<string, boolean>>({});
  const [copiedField, setCopiedField] = useState<string | null>(null);
  const [draggingId, setDraggingId] = useState<string | null>(null);

  const activeEnv = environments.find((e) => e.profileId === focusedId) ?? null;

  const handleDividerKeyDown = (ev: KeyboardEvent<HTMLButtonElement>): void => {
    if (ev.key === "ArrowLeft") {
      ev.preventDefault();
      setPrimaryRatioPercent((prev) => Math.max(20, prev - 5));
    } else if (ev.key === "ArrowRight") {
      ev.preventDefault();
      setPrimaryRatioPercent((prev) => Math.min(80, prev + 5));
    }
  };

  const toggleMute = (profileId: string): void => {
    setMutedByProfile((prev) => ({ ...prev, [profileId]: !prev[profileId] }));
  };

  const swapPaneIds = (idA: string, idB: string): void => {
    if (idA === idB) {
      return;
    }
    setOpenIds((prev) => {
      const idxA = prev.indexOf(idA);
      const idxB = prev.indexOf(idB);
      if (idxA === -1 || idxB === -1) {
        return prev;
      }
      const next = [...prev];
      const itemA = next[idxA];
      const itemB = next[idxB];
      if (!itemA || !itemB) {
        return prev;
      }
      next[idxA] = itemB;
      next[idxB] = itemA;
      return next;
    });
  };

  const swapFirstTwo = (): void => {
    const first = openIds[0];
    const second = openIds[1];
    if (first && second) {
      swapPaneIds(first, second);
    }
  };

  const openOrFocusEnv = (profileId: string): void => {
    if (!profileId) {
      return;
    }
    setOpenIds((prev) => {
      if (prev.includes(profileId)) {
        return prev;
      }
      if (prev.length >= 6) {
        return [...prev.slice(0, 5), profileId];
      }
      return [...prev, profileId];
    });
    setFocusedId(profileId);
  };

  const closePane = (profileId: string): void => {
    setOpenIds((prev) => {
      const next = prev.filter((id) => id !== profileId);
      if (focusedId === profileId) {
        setFocusedId(next[0] ?? null);
      }
      return next;
    });
  };

  const copySupported = canWriteClipboard();

  const copyValue = (key: string, text: string): void => {
    if (!canWriteClipboard()) return;
    void navigator.clipboard.writeText(text);
    setCopiedField(key);
  };

  const handlePaneDrop = (targetId: string, ev: DragEvent<HTMLDivElement>): void => {
    ev.preventDefault();
    const srcId = draggingId || ev.dataTransfer.getData("text/plain");
    if (srcId) {
      swapPaneIds(srcId, targetId);
    }
    setDraggingId(null);
  };

  return (
    <div className="flex h-full w-full flex-col bg-surface text-on-surface" data-testid="sess-workbench-root">
      {!focusFullscreen && (
        <header className="flex items-center justify-between border-b border-outline bg-surface-raised px-md py-sm">
          <div className="flex items-center gap-sm">
            <select
              aria-label="环境快速切换器"
              data-testid="sess-env-switcher"
              value={focusedId ?? ""}
              onChange={(e) => openOrFocusEnv(e.target.value)}
              className="rounded-md bg-surface px-sm py-xs text-on-surface shadow-card transition-colors hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-focus"
            >
              <option value="" disabled>
                选择或新增分屏环境…
              </option>
              {environments.map((env) => (
                <option key={env.profileId} value={env.profileId}>
                  {env.name} ({env.observedState})
                </option>
              ))}
            </select>
            <span className="font-medium" data-testid="sess-header-active-name">
              {activeEnv ? activeEnv.name : "未选择环境"}
            </span>
            {activeEnv && (
              <span
                className="rounded-full bg-success-subtle px-sm py-2xs text-label-sm text-success shadow-pill"
                data-testid="sess-header-status"
              >
                {activeEnv.observedState === "running" ? "环境运行中" : activeEnv.observedState}
              </span>
            )}
          </div>

          <div className="flex items-center gap-sm">
            <label className="flex items-center gap-xs text-on-surface-muted">
              <span>剪贴板</span>
              <select
                aria-label="剪贴板隔离等级"
                data-testid="sess-clipboard-tier"
                value={clipboardMode}
                onChange={(e) => setClipboardMode(e.target.value as ClipboardTier)}
                className="rounded-md bg-surface px-sm py-xs text-on-surface shadow-card transition-colors hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-focus"
              >
                <option value="isolated">完全隔离</option>
                <option value="paste_only">仅粘贴单次注入</option>
                <option value="seamless">双向自动同步</option>
              </select>
            </label>

            {openIds.length >= 2 && (
              <button
                type="button"
                data-testid="sess-swap-panes"
                onClick={swapFirstTwo}
                className="tactile-press cursor-pointer rounded-md bg-surface px-sm py-xs text-on-surface shadow-card transition-colors hover:bg-surface-hover"
              >
                交换窗格
              </button>
            )}

            {focusedId && (
              <button
                type="button"
                data-testid="sess-mute-toggle"
                onClick={() => toggleMute(focusedId)}
                className={cn(
                  "tactile-press cursor-pointer rounded-md px-sm py-xs shadow-card transition-colors",
                  mutedByProfile[focusedId]
                    ? "bg-warning-subtle text-warning"
                    : "bg-surface text-on-surface hover:bg-surface-hover",
                )}
              >
                {mutedByProfile[focusedId] ? "取消静音" : "本页静音"}
              </button>
            )}

            <button
              type="button"
              data-testid="sess-details-toggle"
              onClick={() => setDetailsOpen((prev) => !prev)}
              className={cn(
                "tactile-press cursor-pointer rounded-md px-sm py-xs shadow-card transition-colors",
                detailsOpen
                  ? "bg-accent-subtle text-accent"
                  : "bg-surface text-on-surface hover:bg-surface-hover",
              )}
            >
              详情
            </button>

            <button
              type="button"
              data-testid="sess-focus-enter"
              onClick={() => setFocusFullscreen(true)}
              className="tactile-press cursor-pointer rounded-md bg-accent px-sm py-xs font-medium text-on-accent shadow-pill transition-colors hover:bg-accent-hover"
            >
              全屏专注
            </button>
          </div>
        </header>
      )}

      {focusFullscreen && (
        <div className="flex items-center justify-end border-b border-outline bg-surface-raised px-md py-xs">
          <button
            type="button"
            data-testid="sess-focus-exit"
            onClick={() => setFocusFullscreen(false)}
            className="tactile-press cursor-pointer rounded-md bg-surface px-sm py-xs text-on-surface shadow-card transition-colors hover:bg-surface-hover"
          >
            退出专注模式
          </button>
        </div>
      )}

      <div className="flex flex-1 overflow-hidden">
        <div className="flex flex-1 items-stretch overflow-hidden gap-xs p-xs" data-testid="sess-split-stage">
          {openIds.map((pid, index) => {
            const env = environments.find((e) => e.profileId === pid);
            if (!env) {
              return null;
            }
            const widthStyle =
              openIds.length === 2
                ? { width: index === 0 ? `${primaryRatioPercent}%` : `${100 - primaryRatioPercent}%` }
                : { flex: "1 1 0%" };
            const isFocused = focusedId === pid;

            return (
              <div key={pid} className="flex h-full items-stretch" style={widthStyle}>
                <div
                  draggable
                  onDragStart={(ev) => {
                    setDraggingId(pid);
                    ev.dataTransfer.setData("text/plain", pid);
                  }}
                  onDragOver={(ev) => ev.preventDefault()}
                  onDrop={(ev) => handlePaneDrop(pid, ev)}
                  data-testid={`sess-pane-${pid}`}
                  className={cn(
                    "flex h-full flex-1 flex-col overflow-hidden rounded-md border transition-colors",
                    isFocused ? "border-accent" : "border-outline",
                  )}
                >
                  {!focusFullscreen && openIds.length > 1 && (
                    <div
                      className={cn(
                        "flex items-center justify-between border-b border-outline px-sm py-2xs text-label-sm transition-colors",
                        isFocused ? "bg-surface-raised" : "bg-surface-subtle",
                      )}
                    >
                      <span className="truncate font-medium text-on-surface">{env.name}</span>
                      <button
                        type="button"
                        aria-label={`关闭窗格 ${env.name}`}
                        data-testid={`sess-close-pane-${pid}`}
                        onClick={() => closePane(pid)}
                        className="tactile-press cursor-pointer rounded-sm px-xs text-on-surface-muted transition-colors hover:bg-surface-hover"
                      >
                        ×
                      </button>
                    </div>
                  )}
                  <NativeSurfaceCanvas
                    profileId={pid}
                    remoteWidth={env.remoteWidth}
                    remoteHeight={env.remoteHeight}
                    focused={isFocused}
                    clipboardMode={clipboardMode}
                    audioMuted={Boolean(mutedByProfile[pid])}
                    wsUrl={buildWsUrl?.(pid)}
                    onFocusRequest={setFocusedId}
                    sendWireMessage={sendWireMessage}
                  />
                </div>
                {openIds.length === 2 && index === 0 && (
                  <button
                    type="button"
                    aria-label="调整分屏比例"
                    data-testid="sess-split-divider"
                    onKeyDown={handleDividerKeyDown}
                    className="tactile-press mx-2xs flex cursor-col-resize items-center justify-center rounded-sm bg-surface-subtle px-2xs text-label-sm text-on-surface-muted tabular-nums transition-colors hover:bg-surface-hover"
                  >
                    <RollingNumber value={primaryRatioPercent} />%
                  </button>
                )}
              </div>
            );
          })}
        </div>

        {detailsOpen && !focusFullscreen && activeEnv && (
          <aside
            data-testid="sess-details-drawer"
            className="scroll-fade-y flex w-details flex-col gap-sm overflow-y-auto border-l border-outline bg-surface p-md"
          >
            <div className="flex items-center justify-between gap-xs rounded-lg bg-surface-raised p-sm shadow-card">
              <div className="flex flex-col gap-2xs">
                <span className="text-label-sm text-on-surface-muted">系统平台</span>
                <span className="font-mono text-on-surface">{activeEnv.platformLabel}</span>
              </div>
              {copySupported ? (
                <button
                  type="button"
                  data-testid="sess-copy-platform"
                  onClick={() => copyValue("platform", activeEnv.platformLabel)}
                  className={cn(
                    "tactile-press copy-sweep cursor-pointer rounded-sm bg-surface px-xs py-2xs text-label-sm shadow-card transition-colors hover:bg-surface-hover",
                    copiedField === "platform"
                      ? "copy-sweep-active text-accent"
                      : "text-on-surface",
                  )}
                >
                  {copiedField === "platform" ? "已复制" : "复制"}
                </button>
              ) : null}
            </div>
            <div className="flex items-center justify-between gap-xs rounded-lg bg-surface-raised p-sm shadow-card">
              <div className="flex flex-col gap-2xs">
                <span className="text-label-sm text-on-surface-muted">代理出口</span>
                <span className="font-mono text-on-surface">{activeEnv.proxyLabel}</span>
              </div>
              {copySupported ? (
                <button
                  type="button"
                  data-testid="sess-copy-proxy"
                  onClick={() => copyValue("proxy", activeEnv.proxyLabel)}
                  className={cn(
                    "tactile-press copy-sweep cursor-pointer rounded-sm bg-surface px-xs py-2xs text-label-sm shadow-card transition-colors hover:bg-surface-hover",
                    copiedField === "proxy"
                      ? "copy-sweep-active text-accent"
                      : "text-on-surface",
                  )}
                >
                  {copiedField === "proxy" ? "已复制" : "复制"}
                </button>
              ) : null}
            </div>
            <div className="flex items-center justify-between gap-xs rounded-lg bg-surface-raised p-sm shadow-card">
              <div className="flex flex-col gap-2xs">
                <span className="text-label-sm text-on-surface-muted">锁定物理分辨率</span>
                <span className="font-mono text-on-surface tabular-nums">
                  {activeEnv.remoteWidth}×{activeEnv.remoteHeight}
                </span>
              </div>
              {copySupported ? (
                <button
                  type="button"
                  data-testid="sess-copy-resolution"
                  onClick={() => copyValue("resolution", `${activeEnv.remoteWidth}x${activeEnv.remoteHeight}`)}
                  className={cn(
                    "tactile-press copy-sweep cursor-pointer rounded-sm bg-surface px-xs py-2xs text-label-sm shadow-card transition-colors hover:bg-surface-hover",
                    copiedField === "resolution"
                      ? "copy-sweep-active text-accent"
                      : "text-on-surface",
                  )}
                >
                  {copiedField === "resolution" ? "已复制" : "复制"}
                </button>
              ) : null}
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
