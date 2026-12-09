import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { motion } from "motion/react";
import { Minimize2 } from "lucide-react";
import { useI18n, type TranslationKey } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import {
  Button,
  EASE_OUT_QUINT,
  Presence,
  SPRING_SNAPPY,
} from "../../shared/ui";
import {
  useAllProfilesCollectionQuery,
  useFontSetsQuery,
  useGroupsQuery,
  useProxiesQuery,
} from "../profiles/useProfilesQuery";
import { FocusModeToolbar } from "./FocusModeToolbar";
import { LayoutPicker } from "./layout_picker";
import { SessionDetailsPanel } from "./SessionDetailsPanel";
import { SessionEntryPage } from "./SessionEntryPage";
import { SessionHeader } from "./SessionHeader";
import { useSessionFocus } from "./session_focus";
import { SessionPane, type PaneLiveSnapshot } from "./session_pane";
import { WindowPicker } from "./window_picker";
import {
  dropSideFromPoint,
  equalizeSplit,
  geometry,
  landingArea,
  moveWindow,
  rectStyle,
  resizeSplit,
  type DropSide,
  type Split,
} from "./workbench_layout";
import {
  chooseWindows,
  readWorkbench,
  rememberWorkbench,
  replaceWorkbenchMember,
  SPLIT_PATH,
  type Workbench,
} from "./workbench_state";

const DETAILS_OPEN_KEY = "cbrowser.session.details_open";

const DROP_COMMANDS: Record<DropSide, TranslationKey> = {
  center: "wbCenter",
  left: "wbLeft",
  right: "wbRight",
  top: "wbTop",
  bottom: "wbBottom",
};

function readDetailsOpen(): boolean {
  try {
    return localStorage.getItem(DETAILS_OPEN_KEY) === "1";
  } catch {
    return false;
  }
}

function useBelow1280(): boolean {
  const [below, setBelow] = useState(() => {
    if (
      typeof window === "undefined" ||
      typeof window.matchMedia !== "function"
    ) {
      return false;
    }
    return window.matchMedia("(max-width: 1279px)").matches;
  });
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia("(max-width: 1279px)");
    const onChange = () => setBelow(query.matches);
    setBelow(query.matches);
    if (typeof query.addEventListener === "function") {
      query.addEventListener("change", onChange);
      return () => query.removeEventListener("change", onChange);
    }
    query.addListener(onChange);
    return () => query.removeListener(onChange);
  }, []);
  return below;
}

interface UnifiedWorkbenchProps {
  model: Workbench;
  onChange: (model: Workbench) => void;
  onSelect: (ids: string[]) => void;
}

function UnifiedWorkbench({
  model,
  onChange,
  onSelect,
}: UnifiedWorkbenchProps) {
  const client = useApiClient();
  const { t } = useI18n();
  const below1280 = useBelow1280();
  const { focusMode, setFocusMode } = useSessionFocus();
  const profiles = useAllProfilesCollectionQuery({}, client).data ?? [];
  const groups = useGroupsQuery(client).data ?? [];
  const proxies = useProxiesQuery(client).data ?? [];
  const fontSets = useFontSetsQuery(client).data?.items ?? [];

  useEffect(() => {
    return () => setFocusMode(false);
  }, [setFocusMode]);

  const isMultiPane = model.ids.length >= 2;
  const [detailsOpen, setDetailsOpen] = useState(readDetailsOpen);
  const [diagnosticsById, setDiagnosticsById] = useState<
    Record<string, boolean>
  >({});
  const [snapshots, setSnapshots] = useState<Record<string, PaneLiveSnapshot>>(
    {},
  );
  const [zoom, setZoom] = useState<string | null>(null);
  const [resizingPath, setResizingPath] = useState<string | null>(null);
  const [dragSourceId, setDragSourceId] = useState<string | null>(null);
  const [landing, setLanding] = useState<{
    id: string;
    side: DropSide;
  } | null>(null);
  const stageRef = useRef<HTMLDivElement>(null);

  const handleDetailsOpenChange = useCallback((next: boolean) => {
    setDetailsOpen(next);
    try {
      localStorage.setItem(DETAILS_OPEN_KEY, next ? "1" : "0");
    } catch {
      return;
    }
  }, []);

  const handleSnapshotChange = useCallback((snap: PaneLiveSnapshot) => {
    setSnapshots((prev) => {
      const cur = prev[snap.id];
      if (
        cur &&
        cur.ready === snap.ready &&
        cur.profile === snap.profile &&
        cur.runtime === snap.runtime &&
        cur.audioMuted === snap.audioMuted &&
        cur.isPending === snap.isPending &&
        cur.applyPending === snap.applyPending
      ) {
        return prev;
      }
      return { ...prev, [snap.id]: snap };
    });
  }, []);

  const enlargedId =
    isMultiPane && zoom !== null && model.ids.includes(zoom) ? zoom : null;
  const activeId = model.ids.includes(model.active)
    ? model.active
    : model.ids[0]!;
  const activeSnap = snapshots[activeId];
  const activeProfile = activeSnap?.profile ?? null;
  const headerProfile = isMultiPane
    ? (activeProfile ?? profiles.find((p) => p.id === activeId) ?? null)
    : activeSnap?.ready
      ? activeProfile
      : null;
  const activeRuntime = activeSnap?.runtime ?? null;
  const activeDiagnosticsOpen = Boolean(diagnosticsById[activeId]);

  const names = new Map(profiles.map((p) => [p.id, p.name]));
  for (const id of model.ids) {
    const snapName = snapshots[id]?.profile?.name;
    if (snapName && !names.has(id)) names.set(id, snapName);
  }

  const { panes: rects, splits } = geometry(model.layout);

  const activate = useCallback(
    (id: string) => {
      if (isMultiPane && model.active !== id) {
        onChange({ ...model, active: id });
      }
    },
    [isMultiPane, model, onChange],
  );

  const handleReplacePane = useCallback(
    (fromId: string, toId: string) => {
      if (zoom === fromId) setZoom(null);
      onChange(replaceWorkbenchMember(model, fromId, toId));
    },
    [model, onChange, zoom],
  );

  const handleDividerMove = (
    event: ReactPointerEvent<HTMLElement>,
    split: Split,
  ) => {
    if (resizingPath !== split.path || !stageRef.current) return;
    const bounds = stageRef.current.getBoundingClientRect();
    if (bounds.width <= 0 || bounds.height <= 0) return;
    const location =
      split.axis === "x"
        ? (event.clientX - bounds.left) / bounds.width
        : (event.clientY - bounds.top) / bounds.height;
    const span = split.axis === "x" ? split.area.w : split.area.h;
    if (span <= 0) return;
    onChange({
      ...model,
      layout: resizeSplit(
        model.layout,
        split.path,
        (location - split.area[split.axis]) / span,
      ),
    });
  };

  const picker = (
    <WindowPicker
      profiles={profiles}
      selected={model.ids}
      countBadge={isMultiPane ? model.ids.length : undefined}
      onApply={(ids) => {
        setZoom(null);
        onSelect(ids);
      }}
    />
  );

  const layoutPicker = isMultiPane ? (
    <LayoutPicker
      ids={model.ids}
      layout={model.layout}
      names={names}
      onApply={(layout) => {
        setZoom(null);
        onChange({ ...model, layout });
      }}
    />
  ) : undefined;

  const landingRect = landing ? rects.get(landing.id) : undefined;
  const enlargedName = enlargedId
    ? (names.get(enlargedId) ?? enlargedId)
    : "";
  const useOverlayDrawer = isMultiPane && below1280;

  return (
    <div
      className="flex h-full min-h-none flex-1 flex-col bg-background"
      data-testid="wb-canvas"
    >
      <div className={focusMode ? "hidden" : "shrink-0"}>
        {headerProfile ? (
          <SessionHeader
            profile={headerProfile}
            runtime={activeRuntime}
            profiles={profiles}
            groups={groups}
            windowPicker={picker}
            layoutPicker={layoutPicker}
            workbenchIds={isMultiPane ? model.ids : undefined}
            onFocusWorkbenchPane={activate}
            onReplaceActivePane={(nextId) =>
              handleReplacePane(activeId, nextId)
            }
            confirmStop={isMultiPane}
            audioMuted={activeSnap?.audioMuted ?? false}
            diagnosticsOpen={activeDiagnosticsOpen}
            detailsOpen={detailsOpen}
            focusMode={focusMode}
            isPending={activeSnap?.isPending ?? false}
            onAudioToggle={() => activeSnap?.toggleAudio()}
            onDiagnosticsToggle={() =>
              setDiagnosticsById((prev) => ({
                ...prev,
                [activeId]: !prev[activeId],
              }))
            }
            onDetailsToggle={() => handleDetailsOpenChange(!detailsOpen)}
            onFocusToggle={() => setFocusMode(!focusMode)}
            onStop={() => activeSnap?.stop()}
            onApplyRestart={() => activeSnap?.applyRestart()}
          />
        ) : null}
      </div>

      <Presence initial={false}>
        {enlargedId && !focusMode ? (
          <motion.div
            key="wb-enlarged-banner"
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{
              opacity: 0,
              y: -4,
              transition: { duration: 0.12, ease: EASE_OUT_QUINT },
            }}
            transition={SPRING_SNAPPY}
            data-testid="wb-enlarged-banner"
            className="flex shrink-0 items-center justify-between gap-sm border-b border-outline bg-surface-subtle px-md py-xs font-ui text-label-sm text-on-surface"
          >
            <span className="truncate">
              {t("wbEnlargedNotice", { name: enlargedName })}
            </span>
            <Button
              size="sm"
              data-testid="wb-enlarged-restore"
              onClick={() => setZoom(null)}
            >
              <Minimize2
                aria-hidden="true"
                className="size-(--component-icon-sm-size) shrink-0"
              />
              <span>{t("wbRestoreSplit")}</span>
            </Button>
          </motion.div>
        ) : null}
      </Presence>

      <div
        className={`relative flex min-h-none flex-1 ${
          focusMode || isMultiPane ? "p-none" : "gap-xs p-xs"
        }`}
      >
        <div
          ref={stageRef}
          data-testid="wb-stage"
          className="relative min-h-none min-w-none flex-1 overflow-hidden bg-stage"
        >
          {model.ids.map((id) => {
            const active = activeId === id;
            const visible = !enlargedId || enlargedId === id;
            const paneRect =
              !isMultiPane || enlargedId === id
                ? { x: 0, y: 0, w: 1, h: 1 }
                : rects.get(id)!;
            return (
              <section
                key={id}
                data-testid="wb-pane"
                data-profile={id}
                data-active={active}
                aria-label={names.get(id) ?? t("sessTitle")}
                aria-hidden={!visible}
                inert={!visible}
                style={rectStyle(paneRect)}
                className={`absolute min-w-none overflow-hidden ${
                  visible ? "" : "invisible"
                } ${isMultiPane && !focusMode ? "p-2xs" : ""}`}
              >
                <div
                  className={`h-full overflow-hidden ${
                    resizingPath ? "pointer-events-none select-none " : ""
                  }${
                    isMultiPane && !focusMode
                      ? `rounded-md border transition-colors duration-150 ease-out-quint ${
                          active
                            ? "border-accent shadow-pill"
                            : "border-outline"
                        }`
                      : ""
                  }`}
                >
                  <SessionPane
                    id={id}
                    profiles={profiles}
                    workbenchIds={model.ids}
                    split={isMultiPane}
                    active={active}
                    enlarged={enlargedId === id}
                    focusMode={focusMode}
                    diagnosticsOpen={Boolean(diagnosticsById[id])}
                    onCloseDiagnostics={() =>
                      setDiagnosticsById((prev) => ({ ...prev, [id]: false }))
                    }
                    onActivate={() => activate(id)}
                    onEnlarge={() => {
                      activate(id);
                      setZoom(enlargedId === id ? null : id);
                    }}
                    onRemove={() => {
                      if (zoom === id) setZoom(null);
                      onSelect(model.ids.filter((member) => member !== id));
                    }}
                    onKeepOnly={() => {
                      setZoom(null);
                      onSelect([id]);
                    }}
                    onReplaceWith={(nextId) => handleReplacePane(id, nextId)}
                    onDragHeaderStart={(event) => {
                      setDragSourceId(id);
                      event.dataTransfer.effectAllowed = "move";
                      event.dataTransfer.setData("text/plain", id);
                    }}
                    onDragHeaderEnd={() => {
                      setDragSourceId(null);
                      setLanding(null);
                    }}
                    onSnapshotChange={handleSnapshotChange}
                  />
                </div>
                {isMultiPane && dragSourceId && dragSourceId !== id ? (
                  <div
                    data-testid={`wb-drop-zone-${id}`}
                    onDragOver={(event) => {
                      event.preventDefault();
                      const side = dropSideFromPoint(
                        event.clientX,
                        event.clientY,
                        event.currentTarget.getBoundingClientRect(),
                      );
                      setLanding({ id, side });
                    }}
                    onDragLeave={() => {
                      setLanding((prev) => (prev?.id === id ? null : prev));
                    }}
                    onDrop={(event) => {
                      event.preventDefault();
                      const side = dropSideFromPoint(
                        event.clientX,
                        event.clientY,
                        event.currentTarget.getBoundingClientRect(),
                      );
                      const nextLayout = moveWindow(
                        model.layout,
                        dragSourceId,
                        id,
                        side,
                      );
                      setDragSourceId(null);
                      setLanding(null);
                      onChange({ ...model, layout: nextLayout });
                    }}
                    className="absolute inset-none z-20"
                  />
                ) : null}
              </section>
            );
          })}

          {isMultiPane && !enlargedId
            ? splits.map((split, i) => {
                const vertical = split.axis === "x";
                const divider = { ...split.area };
                if (vertical) {
                  divider.x += divider.w * split.ratio;
                } else {
                  divider.y += divider.h * split.ratio;
                }
                return (
                  <div
                    key={split.path}
                    role="separator"
                    data-testid={`wb-divider-${i}`}
                    tabIndex={0}
                    aria-label={t("wbDivider", { n: i + 1 })}
                    aria-orientation={vertical ? "vertical" : "horizontal"}
                    aria-valuenow={Math.round(split.ratio * 100)}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    style={{
                      ...rectStyle(divider),
                      ...(vertical
                        ? { width: "var(--spacing-sm)" }
                        : { height: "var(--spacing-sm)" }),
                    }}
                    className={`absolute z-10 touch-none rounded-sm transition-colors duration-150 ease-out-quint hover:bg-accent focus-visible:bg-accent ${
                      vertical
                        ? "-translate-x-1/2 cursor-col-resize"
                        : "-translate-y-1/2 cursor-row-resize"
                    }`}
                    onPointerDown={(event) => {
                      event.preventDefault();
                      event.currentTarget.focus();
                      event.currentTarget.setPointerCapture(event.pointerId);
                      setResizingPath(split.path);
                    }}
                    onPointerMove={(event) => handleDividerMove(event, split)}
                    onPointerUp={() => setResizingPath(null)}
                    onPointerCancel={() => setResizingPath(null)}
                    onDoubleClick={() =>
                      onChange({
                        ...model,
                        layout: equalizeSplit(model.layout, split.path),
                      })
                    }
                    onKeyDown={(event) => {
                      const keys = vertical
                        ? ["ArrowLeft", "ArrowRight"]
                        : ["ArrowUp", "ArrowDown"];
                      const index = keys.indexOf(event.key);
                      if (index < 0) return;
                      event.preventDefault();
                      onChange({
                        ...model,
                        layout: resizeSplit(
                          model.layout,
                          split.path,
                          split.ratio + (index === 0 ? -0.05 : 0.05),
                        ),
                      });
                    }}
                  />
                );
              })
            : null}

          {landing && landingRect ? (
            <div
              data-testid="wb-drop-preview"
              aria-hidden="true"
              style={rectStyle(landingArea(landingRect, landing.side))}
              className="pointer-events-none absolute z-30 flex items-center justify-center rounded-md border-2 border-accent bg-accent-soft font-ui text-label-md text-on-surface shadow-lg transition-[left,top,width,height] duration-150 ease-out-quint"
            >
              {t(DROP_COMMANDS[landing.side])}
            </div>
          ) : null}
        </div>

        <Presence initial={false}>
          {!focusMode && headerProfile && detailsOpen ? (
            useOverlayDrawer ? (
              <div
                key="sess-details-drawer"
                data-testid="sess-details-drawer"
                className="absolute inset-none z-30 flex justify-end"
              >
                <motion.div
                  data-testid="sess-details-backdrop"
                  aria-hidden="true"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{
                    opacity: 0,
                    transition: { duration: 0.14, ease: EASE_OUT_QUINT },
                  }}
                  transition={{ duration: 0.18, ease: EASE_OUT_QUINT }}
                  className="absolute inset-none bg-overlay"
                  onClick={() => handleDetailsOpenChange(false)}
                />
                <motion.div
                  initial={{ x: 24, opacity: 0 }}
                  animate={{ x: 0, opacity: 1 }}
                  exit={{
                    x: 20,
                    opacity: 0,
                    transition: { duration: 0.14, ease: EASE_OUT_QUINT },
                  }}
                  transition={SPRING_SNAPPY}
                  className="relative z-10 flex h-full shadow-xl"
                >
                  <SessionDetailsPanel
                    profile={headerProfile}
                    runtime={activeRuntime}
                    groups={groups}
                    proxies={proxies}
                    fontSets={fontSets}
                    open={detailsOpen}
                    showActiveIdentity
                    onApplyConfig={() => activeSnap?.applyRestart()}
                    applyPending={activeSnap?.applyPending}
                  />
                </motion.div>
              </div>
            ) : (
              <motion.div
                key="sess-details-dock"
                data-testid="sess-details-dock"
                initial={{ opacity: 0, x: 12 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{
                  opacity: 0,
                  x: 10,
                  transition: { duration: 0.13, ease: EASE_OUT_QUINT },
                }}
                transition={SPRING_SNAPPY}
                className="flex shrink-0"
              >
                <SessionDetailsPanel
                  profile={headerProfile}
                  runtime={activeRuntime}
                  groups={groups}
                  proxies={proxies}
                  fontSets={fontSets}
                  open={detailsOpen}
                  showActiveIdentity={isMultiPane}
                  onApplyConfig={() => activeSnap?.applyRestart()}
                  applyPending={activeSnap?.applyPending}
                />
              </motion.div>
            )
          ) : null}
        </Presence>
      </div>

      {focusMode ? (
        <FocusModeToolbar onExit={() => setFocusMode(false)} />
      ) : null}
    </div>
  );
}

export function SessionPage() {
  const { profileId } = useParams<{ profileId: string }>();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const split = !profileId && params.get("view") === "split";
  const [saved, setSaved] = useState(readWorkbench);

  const model = profileId
    ? chooseWindows(null, [profileId])
    : split && saved && saved.ids.length >= 1
      ? saved
      : null;

  useEffect(() => {
    if (profileId) {
      setSaved((prev) => (prev && prev.ids.length === 1 ? null : prev));
      rememberWorkbench(null, profileId);
    }
  }, [profileId]);

  useEffect(() => {
    if (!split || !saved) return;
    if (saved.ids.length === 1) {
      const onlyId = saved.ids[0]!;
      rememberWorkbench(null, onlyId);
      navigate(`/session/${encodeURIComponent(onlyId)}`, { replace: true });
    } else if (saved.ids.length >= 2) {
      rememberWorkbench(saved);
    }
  }, [split, saved, navigate]);

  const save = useCallback((next: Workbench) => {
    rememberWorkbench(next);
    setSaved(next);
  }, []);

  const select = useCallback(
    (ids: string[]) => {
      const next = chooseWindows(model, ids);
      if (!next || next.ids.length === 0) {
        setSaved(null);
        rememberWorkbench(null);
        navigate("/session", { replace: true });
        return;
      }
      if (next.ids.length === 1) {
        const onlyId = next.ids[0]!;
        setSaved(next);
        rememberWorkbench(null, onlyId);
        navigate(`/session/${encodeURIComponent(onlyId)}`, { replace: true });
        return;
      }
      setSaved(next);
      rememberWorkbench(next);
      if (!split) {
        navigate(SPLIT_PATH);
      }
    },
    [model, navigate, split],
  );

  if (!model) return <SessionEntryPage onSelectWindows={select} />;
  return <UnifiedWorkbench model={model} onChange={save} onSelect={select} />;
}
