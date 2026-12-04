/**
 * Clean-slate unified single-core frontend application shell.
 *
 * Connects directly to `SingleCoreApiClient` + live `/api/v1/events` SSE stream
 * and renders Environments, Proxies, 1-6 Split Workbench, and Settings/Time-Machine
 * with strict DESIGN.md semantic tokens and zero third-party remote-desktop shims.
 */

import { useEffect, useMemo, useState, type FormEvent } from "react";
import {
  DualModeCloneDialog,
  IdentityGuardBanner,
  ProxyDiagnosticBadge,
  TimeMachineRestorePanel,
  UnifiedIntentProgressBar,
  type IdentityGuardIssueItem,
} from "./EnvironmentsAndProxiesView";
import { WorkbenchSessionPage, type WorkbenchEnvironmentItem } from "./WorkbenchSessionPage";
import { SingleCoreApiClient, type RestorePointSummary } from "./api_client";
import { StreamedViewStore } from "./streamed_workbench";
import type { UiLocale } from "./surface_canvas_decoder";

type NavSection = "environments" | "proxies" | "workbench";

export interface CleanSlateAppProps {
  readonly apiClient?: SingleCoreApiClient;
  readonly initialAuthenticated?: boolean;
}

export function CleanSlateApp({ apiClient, initialAuthenticated = false }: CleanSlateAppProps) {
  const client = useMemo(() => apiClient ?? new SingleCoreApiClient(), [apiClient]);
  const viewStore = useMemo(() => new StreamedViewStore(), []);

  const [authenticated, setAuthenticated] = useState<boolean>(initialAuthenticated);
  const [passwordInput, setPasswordInput] = useState<string>("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [nav, setNav] = useState<NavSection>("environments");
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(false);
  const [settingsOpen, setSettingsOpen] = useState<boolean>(false);
  const [locale, setLocale] = useState<UiLocale>("zh");
  const [theme, setTheme] = useState<"light" | "dark">("dark");
  const [idleSleepEnabled, setIdleSleepEnabled] = useState<boolean>(true);
  const [idleSleepMinutes, setIdleSleepMinutes] = useState<number>(15);

  const [profiles, setProfiles] = useState<Record<string, unknown>[]>([]);
  const [proxies, setProxies] = useState<Record<string, unknown>[]>([]);
  const [restorePoints, setRestorePoints] = useState<RestorePointSummary[]>([]);
  const [resources, setResources] = useState<Record<string, unknown> | null>(null);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [newProfileName, setNewProfileName] = useState<string>("");
  const [newProxyUrl, setNewProxyUrl] = useState<string>("");
  const [cloneTarget, setCloneTarget] = useState<{ id: string; name: string } | null>(null);
  const [guardIssues, setGuardIssues] = useState<{ profileId: string; issues: IdentityGuardIssueItem[] } | null>(null);
  const [openWorkbenchIds, setOpenWorkbenchIds] = useState<string[]>([]);
  const [statusNotice, setStatusNotice] = useState<string | null>(null);
  const [intentSummary, setIntentSummary] = useState<{ total: number; processed: number; failed: number }>({
    total: 0,
    processed: 0,
    failed: 0,
  });

  const refreshAll = async (): Promise<void> => {
    const [profRes, prxRes, setRes, rpRes, resSnap] = await Promise.all([
      client.listProfiles({ q: searchQuery || undefined }),
      client.listProxies(),
      client.getSettings(),
      client.listRestorePoints(),
      client.getSystemResources(),
    ]);
    setProfiles(profRes.items);
    setProxies(prxRes.items);
    setRestorePoints(rpRes.items);
    setResources(resSnap);
    if (setRes.locale === "en" || setRes.locale === "zh") {
      setLocale(setRes.locale);
    }
    if (setRes.theme === "light" || setRes.theme === "dark") {
      setTheme(setRes.theme);
    }
    if (typeof setRes.idle_sleep_enabled === "boolean") {
      setIdleSleepEnabled(setRes.idle_sleep_enabled);
    }
    if (typeof setRes.idle_sleep_minutes === "number") {
      setIdleSleepMinutes(setRes.idle_sleep_minutes);
    }
  };

  useEffect(() => {
    if (typeof document !== "undefined") {
      document.documentElement.classList.toggle("dark", theme === "dark");
    }
  }, [theme]);

  useEffect(() => {
    if (initialAuthenticated) {
      return;
    }
    void client
      .me()
      .then((res) => {
        if (res.authenticated) {
          setAuthenticated(true);
        }
      })
      .catch(() => {
        setAuthenticated(false);
      });
  }, [client, initialAuthenticated]);

  useEffect(() => {
    if (!authenticated) {
      return;
    }
    void refreshAll().catch(() => {});
    const ac = new AbortController();
    const unsub = viewStore.subscribe(() => {
      const jobs = viewStore.list("job");
      const latest = jobs[jobs.length - 1];
      if (latest && typeof latest.total === "number" && typeof latest.processed === "number") {
        setIntentSummary({
          total: latest.total,
          processed: latest.processed,
          failed: typeof latest.failed === "number" ? latest.failed : 0,
        });
      }
      void client
        .listProfiles({ q: searchQuery || undefined })
        .then((res) => setProfiles(res.items))
        .catch(() => {});
    });
    void client.consumeEventsStream(viewStore, ac.signal).catch(() => {});
    return () => {
      ac.abort();
      unsub();
    };
  }, [authenticated]);

  const handleLogin = async (ev: FormEvent): Promise<void> => {
    ev.preventDefault();
    setAuthError(null);
    try {
      await client.login(passwordInput);
      setPasswordInput("");
      setAuthenticated(true);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "登录失败");
    }
  };

  const handleCreateProfile = async (ev: FormEvent): Promise<void> => {
    ev.preventDefault();
    if (!newProfileName.trim()) {
      return;
    }
    const created = await client.createProfile({ name: newProfileName.trim() });
    setNewProfileName("");
    const guard = created.identity_guard as { consistent?: boolean; issues?: IdentityGuardIssueItem[] } | undefined;
    if (guard && guard.consistent === false && Array.isArray(guard.issues) && typeof created.profile_id === "string") {
      setGuardIssues({ profileId: created.profile_id, issues: guard.issues });
    }
    await refreshAll();
  };

  const handleCreateProxy = async (ev: FormEvent): Promise<void> => {
    ev.preventDefault();
    if (!newProxyUrl.trim()) {
      return;
    }
    await client.createProxy(newProxyUrl.trim());
    setNewProxyUrl("");
    await refreshAll();
  };

  const handleSaveSettings = async (): Promise<void> => {
    await client.updateSettings({
      locale,
      theme,
      idle_sleep_enabled: idleSleepEnabled,
      idle_sleep_minutes: idleSleepMinutes,
    });
    setStatusNotice(locale === "zh" ? "设置已即时生效" : "Settings saved");
  };

  const workbenchEnvs: WorkbenchEnvironmentItem[] = profiles.map((p) => {
    const pid = String(p.profile_id ?? "");
    const rawState = String(p.observed_state ?? "stopped");
    const observedState: WorkbenchEnvironmentItem["observedState"] =
      rawState === "running" ||
      rawState === "sleeping" ||
      rawState === "starting" ||
      rawState === "stopping" ||
      rawState === "error"
        ? rawState
        : "stopped";
    return {
      profileId: pid,
      name: String(p.name ?? pid),
      observedState,
      remoteWidth: Number(p.screen_width) > 0 ? Number(p.screen_width) : 1920,
      remoteHeight: Number(p.screen_height) > 0 ? Number(p.screen_height) : 1080,
      proxyLabel: String(p.proxy_name ?? (locale === "zh" ? "直连" : "Direct")),
      platformLabel: String(p.fingerprint_platform ?? "windows"),
    };
  });

  if (!authenticated) {
    return (
      <main
        data-testid="cs-login-screen"
        className="flex min-h-screen w-full items-center justify-center bg-background p-lg text-on-surface"
      >
        <form
          onSubmit={(ev) => void handleLogin(ev)}
          className="flex w-full max-w-dialog-sm flex-col gap-md rounded-xl border border-outline bg-surface p-xl shadow-lg"
        >
          <h1 className="text-headline-md font-semibold text-on-surface">cbrowser</h1>
          <input
            type="password"
            aria-label={locale === "zh" ? "管理员密码" : "Admin Password"}
            data-testid="cs-login-password"
            value={passwordInput}
            onChange={(e) => setPasswordInput(e.target.value)}
            placeholder={locale === "zh" ? "请输入管理员密码" : "Enter admin password"}
            className="rounded-md border border-outline bg-surface-subtle px-md py-sm text-on-surface"
          />
          {authError && (
            <p role="alert" className="text-body-sm text-danger">
              {authError}
            </p>
          )}
          <button
            type="submit"
            data-testid="cs-login-submit"
            className="rounded-md bg-primary px-md py-sm text-on-accent"
          >
            {locale === "zh" ? "登录控制中枢" : "Sign In"}
          </button>
        </form>
      </main>
    );
  }

  return (
    <div data-testid="cs-app-shell" className="flex h-screen w-full overflow-hidden bg-background text-on-surface">
      <aside
        data-testid="cs-sidebar"
        className="flex flex-col justify-between border-r border-outline bg-sidebar p-md"
      >
        <div className="flex flex-col gap-sm">
          <div className="flex items-center justify-between gap-sm">
            {!sidebarCollapsed && <span className="text-title-sm font-semibold">cbrowser</span>}
            <button
              type="button"
              data-testid="cs-sidebar-collapse"
              onClick={() => setSidebarCollapsed((c) => !c)}
              className="rounded-sm border border-outline bg-surface px-xs py-2xs text-label-sm text-on-surface-muted"
            >
              {sidebarCollapsed ? "»" : "«"}
            </button>
          </div>

          <nav className="flex flex-col gap-xs">
            {(
              [
                ["environments", locale === "zh" ? "环境管理" : "Environments"],
                ["proxies", locale === "zh" ? "代理库" : "Proxies"],
                ["workbench", locale === "zh" ? "多窗工作台" : "Workbench"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                data-testid={`cs-nav-${key}`}
                onClick={() => setNav(key)}
                className={`rounded-md px-md py-sm text-left text-label-md ${
                  nav === key ? "bg-accent-soft text-accent" : "text-on-surface hover:bg-surface-hover"
                }`}
              >
                {sidebarCollapsed ? label.slice(0, 1) : label}
              </button>
            ))}
          </nav>
        </div>

        <button
          type="button"
          data-testid="cs-open-settings"
          onClick={() => setSettingsOpen(true)}
          className="rounded-md border border-outline bg-surface px-md py-sm text-label-md text-on-surface hover:bg-surface-hover"
        >
          {sidebarCollapsed ? "⚙" : locale === "zh" ? "系统设置" : "Settings"}
        </button>
      </aside>

      <main className="flex flex-1 flex-col overflow-hidden bg-surface">
        {statusNotice && (
          <div className="border-b border-outline bg-accent-soft px-md py-xs text-body-sm text-accent">
            {statusNotice}
          </div>
        )}

        {nav === "environments" && (
          <section data-testid="cs-view-environments" className="flex flex-1 flex-col gap-md overflow-y-auto p-lg">
            <div className="flex flex-wrap items-center justify-between gap-sm">
              <input
                type="search"
                aria-label="搜索环境"
                data-testid="cs-env-search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={locale === "zh" ? "搜索环境名称或备注…" : "Search environments…"}
                className="rounded-md border border-outline bg-surface-subtle px-md py-xs text-on-surface"
              />
              <form onSubmit={(ev) => void handleCreateProfile(ev)} className="flex items-center gap-xs">
                <input
                  type="text"
                  aria-label="新建环境名称"
                  data-testid="cs-env-create-name"
                  value={newProfileName}
                  onChange={(e) => setNewProfileName(e.target.value)}
                  placeholder={locale === "zh" ? "新环境名称" : "New profile name"}
                  className="rounded-md border border-outline bg-surface-subtle px-sm py-xs text-on-surface"
                />
                <button
                  type="submit"
                  data-testid="cs-env-create-btn"
                  className="rounded-md bg-primary px-md py-xs text-on-accent"
                >
                  {locale === "zh" ? "新建环境" : "Create"}
                </button>
              </form>
            </div>

            <UnifiedIntentProgressBar
              total={intentSummary.total}
              processed={intentSummary.processed}
              failed={intentSummary.failed}
              locale={locale}
            />

            {guardIssues && (
              <IdentityGuardBanner
                issues={guardIssues.issues}
                locale={locale}
                onAlignClick={() => {
                  void client.alignProfileIdentity(guardIssues.profileId).then(async () => {
                    setGuardIssues(null);
                    await refreshAll();
                  });
                }}
              />
            )}

            <div className="flex flex-col gap-xs">
              {profiles.map((p) => {
                const pid = String(p.profile_id ?? "");
                const pname = String(p.name ?? pid);
                const state = String(p.observed_state ?? "stopped");
                const pending = Boolean(p.config_pending);
                return (
                  <div
                    key={pid}
                    data-testid={`cs-env-row-${pid}`}
                    className="flex items-center justify-between gap-md rounded-lg border border-outline bg-surface-raised px-md py-sm"
                  >
                    <div className="flex items-center gap-sm">
                      <span className="font-medium text-on-surface">{pname}</span>
                      <span className="rounded-sm bg-surface-subtle px-xs py-2xs text-label-sm text-on-surface-muted">
                        {state}
                      </span>
                      {pending && (
                        <button
                          type="button"
                          onClick={() => void client.submitIntent("apply_config_and_restart", [pid])}
                          className="rounded-sm bg-warning-soft px-xs py-2xs text-label-sm text-warning"
                        >
                          {locale === "zh" ? "配置待应用 · 重启" : "Apply & Restart"}
                        </button>
                      )}
                    </div>
                    <div className="flex items-center gap-xs">
                      <button
                        type="button"
                        data-testid={`cs-env-open-${pid}`}
                        onClick={() => {
                          setOpenWorkbenchIds((prev) => (prev.includes(pid) ? prev : [...prev.slice(0, 5), pid]));
                          setNav("workbench");
                        }}
                        className="rounded-sm bg-primary px-sm py-xs text-label-sm text-on-accent"
                      >
                        {locale === "zh" ? "打开" : "Open"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setCloneTarget({ id: pid, name: pname })}
                        className="rounded-sm border border-outline bg-surface px-sm py-xs text-label-sm text-on-surface"
                      >
                        {locale === "zh" ? "克隆" : "Clone"}
                      </button>
                      <button
                        type="button"
                        onClick={() => void client.submitIntent("delete_profile", [pid]).then(() => refreshAll())}
                        className="rounded-sm border border-outline bg-surface px-sm py-xs text-label-sm text-danger"
                      >
                        {locale === "zh" ? "删除" : "Delete"}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>

            {cloneTarget && (
              <DualModeCloneDialog
                sourceName={cloneTarget.name}
                locale={locale}
                onConfirm={(mode, newName) => {
                  void client.cloneProfile(cloneTarget.id, mode, newName).then(async () => {
                    setCloneTarget(null);
                    await refreshAll();
                  });
                }}
              />
            )}
          </section>
        )}

        {nav === "proxies" && (
          <section data-testid="cs-view-proxies" className="flex flex-1 flex-col gap-md overflow-y-auto p-lg">
            <form onSubmit={(ev) => void handleCreateProxy(ev)} className="flex items-center gap-sm">
              <input
                type="text"
                aria-label="代理链接"
                data-testid="cs-proxy-url-input"
                value={newProxyUrl}
                onChange={(e) => setNewProxyUrl(e.target.value)}
                placeholder="socks5://user:pass@host:port 或 host:port:user:pass"
                className="flex-1 rounded-md border border-outline bg-surface-subtle px-md py-xs text-on-surface"
              />
              <button
                type="submit"
                data-testid="cs-proxy-add-btn"
                className="rounded-md bg-primary px-md py-xs text-on-accent"
              >
                {locale === "zh" ? "添加代理" : "Add Proxy"}
              </button>
            </form>

            <div className="flex flex-col gap-xs">
              {proxies.map((prx) => {
                const prxId = String(prx.proxy_id ?? "");
                const obs = (prx.observation ?? null) as Record<string, unknown> | null;
                const diag = (prx.diagnostic ?? null) as Record<string, unknown> | null;
                const status =
                  obs?.status === "ok" || obs?.status === "failed" || obs?.status === "pending"
                    ? obs.status
                    : "unknown";
                const failureKind =
                  diag?.kind === "local_geoip_missing" ||
                  diag?.kind === "proxy_auth_rejected" ||
                  diag?.kind === "proxy_unreachable" ||
                  diag?.kind === "egress_target_blocked"
                    ? diag.kind
                    : null;
                const usedCount = Number(prx.used_by_count ?? 0);
                return (
                  <div
                    key={prxId}
                    className="flex items-center justify-between gap-md rounded-lg border border-outline bg-surface-raised px-md py-sm"
                  >
                    <div className="flex flex-col gap-2xs">
                      <span className="font-mono text-body-sm text-on-surface">{String(prx.proxy_url ?? "")}</span>
                      <span className="text-label-sm text-on-surface-muted">
                        {locale === "zh" ? `被 ${usedCount} 个环境引用` : `Used by ${usedCount} profiles`}
                      </span>
                    </div>
                    <div className="flex items-center gap-sm">
                      <ProxyDiagnosticBadge
                        status={status}
                        latencyMs={typeof obs?.latency_ms === "number" ? obs.latency_ms : null}
                        failureKind={failureKind}
                        locale={locale}
                      />
                      <button
                        type="button"
                        onClick={() => void client.submitIntent("proxy_probe", [prxId])}
                        className="rounded-sm border border-outline bg-surface px-sm py-xs text-label-sm text-on-surface"
                      >
                        {locale === "zh" ? "测速" : "Probe"}
                      </button>
                      <button
                        type="button"
                        disabled={usedCount > 0}
                        onClick={() => void client.deleteProxy(prxId).then(() => refreshAll())}
                        className="rounded-sm border border-outline bg-surface px-sm py-xs text-label-sm text-danger disabled:opacity-50"
                      >
                        {locale === "zh" ? "删除" : "Delete"}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {nav === "workbench" && (
          <WorkbenchSessionPage
            environments={workbenchEnvs}
            initialOpenIds={openWorkbenchIds.length > 0 ? openWorkbenchIds : workbenchEnvs.slice(0, 1).map((e) => e.profileId)}
            buildWsUrl={(pid) => client.buildSurfaceWsUrl(pid)}
          />
        )}
      </main>

      {settingsOpen && (
        <div
          role="dialog"
          aria-label={locale === "zh" ? "系统设置" : "Settings"}
          data-testid="cs-settings-dialog"
          className="fixed inset-none flex items-center justify-center bg-overlay p-lg"
        >
          <div className="flex max-h-dialog-height w-full max-w-dialog-lg flex-col gap-md overflow-y-auto rounded-xl border border-outline bg-surface p-lg shadow-xl">
            <div className="flex items-center justify-between">
              <h2 className="text-headline-md font-semibold">{locale === "zh" ? "系统设置与时光机" : "Settings & Time Machine"}</h2>
              <button
                type="button"
                data-testid="cs-settings-close"
                onClick={() => setSettingsOpen(false)}
                className="rounded-sm border border-outline px-sm py-xs text-on-surface"
              >
                {locale === "zh" ? "关闭" : "Close"}
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-md">
              <label className="flex items-center gap-xs">
                <span>{locale === "zh" ? "界面语言" : "Language"}</span>
                <select
                  aria-label="语言"
                  value={locale}
                  onChange={(e) => setLocale(e.target.value as UiLocale)}
                  className="rounded-sm border border-outline bg-surface-subtle px-sm py-xs"
                >
                  <option value="zh">简体中文</option>
                  <option value="en">English</option>
                </select>
              </label>
              <label className="flex items-center gap-xs">
                <span>{locale === "zh" ? "主题外观" : "Theme"}</span>
                <select
                  aria-label="主题"
                  value={theme}
                  onChange={(e) => setTheme(e.target.value as "light" | "dark")}
                  className="rounded-sm border border-outline bg-surface-subtle px-sm py-xs"
                >
                  <option value="dark">Dark</option>
                  <option value="light">Light</option>
                </select>
              </label>
              <label className="flex items-center gap-xs">
                <input
                  type="checkbox"
                  checked={idleSleepEnabled}
                  onChange={(e) => setIdleSleepEnabled(e.target.checked)}
                />
                <span>{locale === "zh" ? "空闲自动休眠（分钟）" : "Idle Sleep (min)"}</span>
                <input
                  type="number"
                  min={1}
                  max={1440}
                  value={idleSleepMinutes}
                  onChange={(e) => setIdleSleepMinutes(Number(e.target.value) || 15)}
                  className="w-seed rounded-sm border border-outline bg-surface-subtle px-xs py-2xs font-mono"
                />
              </label>
              <button
                type="button"
                data-testid="cs-settings-save"
                onClick={() => void handleSaveSettings()}
                className="rounded-sm bg-primary px-md py-xs text-on-accent"
              >
                {locale === "zh" ? "保存设置" : "Save"}
              </button>
            </div>

            {resources && (
              <div className="rounded-md border border-outline bg-surface-subtle p-sm font-mono text-label-sm text-on-surface-muted">
                RSS: {Math.round(Number(resources.process_rss_bytes ?? 0) / (1024 * 1024))} MiB · Disk Free:{" "}
                {Math.round(Number(resources.disk_free_bytes ?? 0) / (1024 * 1024 * 1024))} GiB · Active Sandboxes:{" "}
                {Number(resources.active_sandboxes ?? 0)}
              </div>
            )}

            <TimeMachineRestorePanel
              restorePoints={restorePoints}
              onCreateSnapshot={() => {
                void client.createRestorePoint().then(() => refreshAll());
              }}
              onRestoreSnapshot={(snapId) => {
                void client.restoreFromPoint(snapId).then(() => refreshAll());
              }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
