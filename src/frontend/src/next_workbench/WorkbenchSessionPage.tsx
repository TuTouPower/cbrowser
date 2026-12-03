/**
 * Clean-slate 1-6 split-screen Workbench page with zero-remount fullscreen focus,
 * keyboard-accessible split ratio bar, 3-tier clipboard selector, and right drawer.
 *
 * Uses strictly semantic design tokens (zero hex literals or default palette classes).
 */

import { useState, type KeyboardEvent } from "react";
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
  readonly sendWireMessage?: (profileId: string, payload: Record<string, unknown>) => void;
}

export function WorkbenchSessionPage({
  environments,
  initialOpenIds,
  sendWireMessage,
}: WorkbenchSessionPageProps) {
  const [openIds, setOpenIds] = useState<string[]>(() => initialOpenIds.slice(0, 6));
  const [focusedId, setFocusedId] = useState<string | null>(() => initialOpenIds[0] ?? null);
  const [primaryRatioPercent, setPrimaryRatioPercent] = useState<number>(50);
  const [focusFullscreen, setFocusFullscreen] = useState<boolean>(false);
  const [detailsOpen, setDetailsOpen] = useState<boolean>(false);
  const [clipboardMode, setClipboardMode] = useState<ClipboardTier>("paste_only");
  const [mutedByProfile, setMutedByProfile] = useState<Record<string, boolean>>({});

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

  const swapFirstTwo = (): void => {
    if (openIds.length < 2) {
      return;
    }
    setOpenIds((prev) => [prev[1]!, prev[0]!, ...prev.slice(2)]);
  };

  return (
    <div className="flex h-full w-full flex-col bg-surface text-on-surface" data-testid="sess-workbench-root">
      {!focusFullscreen && (
        <header className="flex items-center justify-between border-b border-outline bg-surface-container px-md py-sm">
          <div className="flex items-center gap-sm">
            <span className="font-medium" data-testid="sess-header-active-name">
              {activeEnv ? activeEnv.name : "未选择环境"}
            </span>
            {activeEnv && (
              <span className="rounded-sm border border-outline px-sm py-xs text-success" data-testid="sess-header-status">
                {activeEnv.observedState === "running" ? "环境运行中" : activeEnv.observedState}
              </span>
            )}
          </div>

          <div className="flex items-center gap-sm">
            <label className="flex items-center gap-xs text-on-surface-variant">
              <span>剪贴板</span>
              <select
                aria-label="剪贴板隔离等级"
                data-testid="sess-clipboard-tier"
                value={clipboardMode}
                onChange={(e) => setClipboardMode(e.target.value as ClipboardTier)}
                className="rounded-sm border border-outline bg-surface px-sm py-xs text-on-surface"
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
                className="rounded-sm border border-outline bg-surface px-sm py-xs text-on-surface"
              >
                交换窗格
              </button>
            )}

            {focusedId && (
              <button
                type="button"
                data-testid="sess-mute-toggle"
                onClick={() => toggleMute(focusedId)}
                className="rounded-sm border border-outline bg-surface px-sm py-xs text-on-surface"
              >
                {mutedByProfile[focusedId] ? "取消静音" : "本页静音"}
              </button>
            )}

            <button
              type="button"
              data-testid="sess-details-toggle"
              onClick={() => setDetailsOpen((prev) => !prev)}
              className="rounded-sm border border-outline bg-surface px-sm py-xs text-on-surface"
            >
              详情
            </button>

            <button
              type="button"
              data-testid="sess-focus-enter"
              onClick={() => setFocusFullscreen(true)}
              className="rounded-sm bg-primary px-sm py-xs text-on-primary"
            >
              全屏专注
            </button>
          </div>
        </header>
      )}

      {focusFullscreen && (
        <div className="flex items-center justify-end border-b border-outline bg-surface-container px-md py-xs">
          <button
            type="button"
            data-testid="sess-focus-exit"
            onClick={() => setFocusFullscreen(false)}
            className="rounded-sm border border-outline bg-surface px-sm py-xs text-on-surface"
          >
            退出专注模式
          </button>
        </div>
      )}

      <div className="flex flex-1 overflow-hidden">
        <div className="flex flex-1 items-stretch overflow-hidden p-xs gap-xs" data-testid="sess-split-stage">
          {openIds.map((pid, index) => {
            const env = environments.find((e) => e.profileId === pid);
            if (!env) {
              return null;
            }
            const widthStyle =
              openIds.length === 2
                ? { width: index === 0 ? `${primaryRatioPercent}%` : `${100 - primaryRatioPercent}%` }
                : { flex: "1 1 0%" };

            return (
              <div
                key={pid}
                style={widthStyle}
                data-testid={`sess-pane-${pid}`}
                className="flex h-full flex-col overflow-hidden rounded-sm border border-outline"
              >
                <NativeSurfaceCanvas
                  profileId={pid}
                  remoteWidth={env.remoteWidth}
                  remoteHeight={env.remoteHeight}
                  focused={focusedId === pid}
                  clipboardMode={clipboardMode}
                  onFocusRequest={setFocusedId}
                  sendWireMessage={sendWireMessage}
                />
                {openIds.length === 2 && index === 0 && (
                  <button
                    type="button"
                    aria-label="调整分屏比例"
                    data-testid="sess-split-divider"
                    onKeyDown={handleDividerKeyDown}
                    className="sr-only"
                  >
                    {primaryRatioPercent}%
                  </button>
                )}
              </div>
            );
          })}
        </div>

        {detailsOpen && !focusFullscreen && activeEnv && (
          <aside
            data-testid="sess-details-drawer"
            className="flex w-72 flex-col gap-sm overflow-y-auto border-l border-outline bg-surface-container p-md"
          >
            <div className="flex flex-col gap-xs">
              <span className="text-on-surface-variant">系统平台</span>
              <span className="font-mono text-on-surface">{activeEnv.platformLabel}</span>
            </div>
            <div className="flex flex-col gap-xs">
              <span className="text-on-surface-variant">代理出口</span>
              <span className="font-mono text-on-surface">{activeEnv.proxyLabel}</span>
            </div>
            <div className="flex flex-col gap-xs">
              <span className="text-on-surface-variant">锁定物理分辨率</span>
              <span className="font-mono text-on-surface">
                {activeEnv.remoteWidth}×{activeEnv.remoteHeight}
              </span>
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
