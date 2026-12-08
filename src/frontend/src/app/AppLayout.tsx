import {
  useEffect,
  useState,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";
import { Link, Outlet, useLocation } from "react-router";
import {
  Globe2,
  Layers,
  Menu,
  MonitorPlay,
  PanelLeftClose,
  Settings as SettingsIcon,
  X,
} from "lucide-react";
import { useApiClient } from "../shared/api/client_context";
import { useI18n } from "../i18n";
import { Banner, IconButton } from "../shared/ui";
import { runtimeErrorBanner, useRuntimeSnapshot } from "./useRuntimeSnapshot";
import { lastSessionPath } from "../features/browser-session/workbench_state";
import { useSessionFocus } from "../features/browser-session/session_focus";
import { SettingsDialog } from "../features/settings/SettingsDialog";
import { useDesktopCapabilities } from "../features/desktop/useDesktopCapabilities";

const MIN_WIDTH = 200;
const MAX_WIDTH = 360;
const DEFAULT_WIDTH = 232;
const COLLAPSED_WIDTH = 72;
const WIDTH_KEY = "cbrowser.sidebar.width";
const COLLAPSED_KEY = "cbrowser.sidebar.collapsed";


function clampWidth(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_WIDTH;
  return Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, Math.round(value)));
}

function readWidth(): number {
  try {
    const stored = localStorage.getItem(WIDTH_KEY);
    return stored === null ? DEFAULT_WIDTH : clampWidth(Number(stored));
  } catch {
    return DEFAULT_WIDTH;
  }
}

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

function useNarrowLayout(): boolean {
  const [narrow, setNarrow] = useState(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return false;
    }
    return window.matchMedia("(max-width: 1023px)").matches;
  });
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia("(max-width: 1023px)");
    const onChange = () => setNarrow(query.matches);
    setNarrow(query.matches);
    if (typeof query.addEventListener === "function") {
      query.addEventListener("change", onChange);
      return () => query.removeEventListener("change", onChange);
    }
    query.addListener(onChange);
    return () => query.removeListener(onChange);
  }, []);
  return narrow;
}

export function AppLayout() {
  const { t } = useI18n();
  const client = useApiClient();
  const location = useLocation();
  const narrow = useNarrowLayout();
  const { focusMode } = useSessionFocus();
  const capabilities = useDesktopCapabilities();
  const isSessionPage = /^\/session(\/[^/]+)?$/.test(location.pathname);

  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [width, setWidth] = useState(readWidth);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const { runtimeError } = useRuntimeSnapshot(client);
  const runtimeBanner = runtimeError ? runtimeErrorBanner(runtimeError) : null;

  useEffect(() => {
    try {
      localStorage.setItem(WIDTH_KEY, String(width));
    } catch {
      return;
    }
  }, [width]);
  useEffect(() => {
    try {
      localStorage.setItem(COLLAPSED_KEY, collapsed ? "1" : "0");
    } catch {
      return;
    }
  }, [collapsed]);

  useEffect(() => {
    const handleHostPointerDown = (event: MouseEvent | PointerEvent) => {
      const active = document.activeElement;
      if (active && active.tagName === "IFRAME" && event.target !== active) {
        (active as HTMLElement).blur();
        window.focus();
      }
    };
    window.addEventListener("pointerdown", handleHostPointerDown, true);
    window.addEventListener("mousedown", handleHostPointerDown, true);
    return () => {
      window.removeEventListener("pointerdown", handleHostPointerDown, true);
      window.removeEventListener("mousedown", handleHostPointerDown, true);
    };
  }, []);

  const startResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = width;
    const onMove = (move: PointerEvent) => {
      setWidth(clampWidth(startWidth + move.clientX - startX));
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const sessionPath = isSessionPage ? location.pathname + location.search : lastSessionPath();

  // t0349 AC-0004: desktop runtimes have no remote display, so the
  // workbench entry is not rendered at all (no dead navigation target).
  const navItems = [
    { to: "/", label: t("navEnvironments"), icon: Layers, key: "navEnvironments" },
    { to: "/proxies", label: t("navProxies"), icon: Globe2, key: "navProxies" },
    ...(capabilities.remote_display_supported
      ? [
          {
            to: sessionPath,
            label: t("navSessions"),
            icon: MonitorPlay,
            key: "navSessions",
          },
        ]
      : []),
  ];

  const [settingsOpen, setSettingsOpen] = useState(false);

  const sidebarContent: ReactNode = (
    <div className="flex h-full flex-col bg-sidebar text-on-surface">
      <div
        className={`flex h-(--component-app-height) shrink-0 items-center border-b border-outline px-md ${
          collapsed && !narrow ? "justify-center" : "justify-between gap-sm"
        }`}
      >
        {collapsed && !narrow ? (
          <button
            type="button"
            data-testid="sidebar-brand-expand"
            aria-label={t("sidebarExpand")}
            title={t("sidebarExpand")}
            onClick={() => setCollapsed(false)}
            className="flex size-(--component-icon-button-height) items-center justify-center rounded-md text-on-surface hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-focus"
          >
            <img src="/menubar-icon.svg" alt="" className="size-(--component-icon-lg-size) shrink-0" />
          </button>
        ) : (
          <Link to="/" className="flex items-center gap-sm overflow-hidden">
            <img src="/menubar-icon.svg" alt="" className="size-(--component-icon-lg-size) shrink-0" />
            <span className="truncate font-ui text-title-sm tracking-wide">cbrowser</span>
          </Link>
        )}
        {narrow ? (
          <IconButton label={t("closeNavigation")} onClick={() => setDrawerOpen(false)}>
            <X aria-hidden="true" className="size-(--component-icon-md-size)" />
          </IconButton>
        ) : !collapsed ? (
          <IconButton
            data-testid="sidebar-collapse-btn"
            label={t("sidebarCollapse")}
            onClick={() => setCollapsed(true)}
          >
            <PanelLeftClose aria-hidden="true" className="size-(--component-icon-md-size)" />
          </IconButton>
        ) : null}
      </div>

      <nav aria-label={t("openNavigation")} className="flex-1 overflow-y-auto p-sm">
        <ul className="flex flex-col gap-xs">
          {navItems.map((item) => {
            const active = item.key === "navEnvironments"
              ? location.pathname === "/" || location.pathname.startsWith("/profiles/")
              : item.key === "navSessions"
                ? location.pathname.startsWith("/session")
                : location.pathname.startsWith(item.to);
            const Icon = item.icon;
            return (
              <li key={item.key}>
                <Link
                  to={item.to}
                  aria-current={active ? "page" : undefined}
                  title={collapsed ? item.label : undefined}
                  onClick={() => setDrawerOpen(false)}
                  className={`flex h-(--component-nav-item-height) items-center gap-md rounded-md px-sm font-ui text-label-md text-on-surface-muted hover:bg-surface-hover hover:text-on-surface aria-[current=page]:bg-accent-soft aria-[current=page]:text-on-surface ${
                    collapsed && !narrow ? "justify-center" : ""
                  }`}
                >
                  <Icon aria-hidden="true" className="size-(--component-icon-md-size) shrink-0" />
                  {(!collapsed || narrow) && <span className="truncate">{item.label}</span>}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="shrink-0 border-t border-outline p-sm">
        <button
          type="button"
          data-testid="sidebar-settings-link"
          aria-current={settingsOpen ? "page" : undefined}
          title={collapsed ? t("navSettings") : undefined}
          onClick={() => {
            setDrawerOpen(false);
            setSettingsOpen(true);
          }}
          className={`flex h-(--component-nav-item-height) items-center gap-md rounded-md px-sm font-ui text-label-md text-on-surface-muted hover:bg-surface-hover hover:text-on-surface aria-[current=page]:bg-accent-soft aria-[current=page]:text-on-surface ${
            collapsed && !narrow ? "justify-center" : ""
          }`}
        >
          <SettingsIcon aria-hidden="true" className="size-(--component-icon-md-size) shrink-0" />
          {(!collapsed || narrow) && <span className="truncate">{t("navSettings")}</span>}
        </button>
      </div>
    </div>
  );

  const sidebarWidth = collapsed ? COLLAPSED_WIDTH : width;

  return (
    <div className={`relative flex h-dvh overflow-hidden bg-background text-on-surface${narrow ? " flex-col" : ""}`}>
      {narrow ? (
        <>
          <div className={`flex h-(--component-app-height) shrink-0 items-center gap-sm border-b border-outline bg-sidebar px-md${focusMode ? " hidden" : ""}`}>
            <IconButton label={t("openNavigation")} onClick={() => setDrawerOpen(true)}>
              <Menu aria-hidden="true" className="size-(--component-icon-md-size)" />
            </IconButton>
            <span className="font-ui text-title-sm">cbrowser</span>
          </div>
          {drawerOpen && (
            <div className={`fixed inset-none z-40 flex${focusMode ? " hidden" : ""}`} data-testid="sidebar-drawer">
              <div
                className="absolute inset-none bg-overlay"
                onClick={() => setDrawerOpen(false)}
                aria-hidden="true"
              />
              <aside
                data-testid="sidebar"
                style={{ width: sidebarWidth }}
                className="relative h-full shrink-0 border-r border-outline"
              >
                {sidebarContent}
              </aside>
            </div>
          )}
        </>
      ) : (
        <div className={`relative flex shrink-0${focusMode ? " hidden" : ""}`} style={{ width: sidebarWidth }}>
          <aside
            data-testid="sidebar"
            className="h-full w-full border-r border-outline"
          >
            {sidebarContent}
          </aside>
          {!collapsed && (
            <div
              data-testid="sidebar-resize-handle"
              role="separator"
              aria-label={t("sidebarResize")}
              aria-orientation="vertical"
              tabIndex={0}
              onPointerDown={startResize}
              onDoubleClick={() => setWidth(DEFAULT_WIDTH)}
              onKeyDown={(event) => {
                if (event.key === "ArrowLeft") setWidth(clampWidth(width - 8));
                if (event.key === "ArrowRight") setWidth(clampWidth(width + 8));
              }}
              className="absolute -right-xs top-none z-10 h-full w-(--spacing-sm) cursor-col-resize"
            />
          )}
        </div>
      )}

      <main className="relative flex min-h-none min-w-none flex-1 flex-col overflow-y-auto">
        <div
          className={
            isSessionPage
              ? "flex min-h-none flex-1 flex-col"
              : "mx-auto flex w-full max-w-page flex-1 flex-col px-lg py-md"
          }
        >
          {runtimeBanner && (
            <div className="mb-sm" data-testid="runtime-error-slot">
              <Banner tone="warning" testId="runtime-error">
                {t(runtimeBanner.key, runtimeBanner.params)}
              </Banner>
            </div>
          )}
          <div
            className={
              isSessionPage
                ? "flex min-h-none flex-1 flex-col"
                : "flex flex-1 flex-col"
            }
          >
            <Outlet />
          </div>
        </div>
      </main>

      <SettingsDialog open={settingsOpen} onOpenChange={setSettingsOpen} />
    </div>
  );
}
