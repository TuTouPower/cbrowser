import { useRef, useState, type DragEvent, type PointerEvent } from "react";
import { useI18n, type TranslationKey } from "../../i18n";
import { Button } from "../../shared/ui";
import {
  defaultLayout,
  geometry,
  moveWindow,
  rectStyle,
  resizeSplit,
  type DropSide,
  type Layout,
  type Rect,
  type Split,
} from "./workbench_layout";

const commands: Record<DropSide, TranslationKey> = {
  center: "wbCenter",
  left: "wbLeft",
  right: "wbRight",
  top: "wbTop",
  bottom: "wbBottom",
};

function dropSide(event: DragEvent<HTMLElement>): DropSide {
  const rect = event.currentTarget.getBoundingClientRect();
  const x = (event.clientX - rect.left) / rect.width - 0.5;
  const y = (event.clientY - rect.top) / rect.height - 0.5;
  if (Math.max(Math.abs(x), Math.abs(y)) < 0.25) return "center";
  if (Math.abs(x) > Math.abs(y)) return x < 0 ? "left" : "right";
  return y < 0 ? "top" : "bottom";
}

function landingArea(rect: Rect, side: DropSide): Rect {
  switch (side) {
    case "left":
      return { ...rect, w: rect.w / 2 };
    case "right":
      return { ...rect, x: rect.x + rect.w / 2, w: rect.w / 2 };
    case "top":
      return { ...rect, h: rect.h / 2 };
    case "bottom":
      return { ...rect, y: rect.y + rect.h / 2, h: rect.h / 2 };
    default:
      return rect;
  }
}

interface Props {
  layout: Layout;
  ids: string[];
  names: Map<string, string>;
  onApply: (layout: Layout) => void;
  onCancel: () => void;
}

export function LayoutEditor({ layout, ids, names, onApply, onCancel }: Props) {
  const { t } = useI18n();
  const [draft, setDraft] = useState(layout);
  const [source, setSource] = useState(ids[0]!);
  const [target, setTarget] = useState(ids[1] ?? ids[0]!);
  const [drag, setDrag] = useState<string | null>(null);
  const [landing, setLanding] = useState<{ id: string; side: DropSide } | null>(
    null,
  );
  const canvas = useRef<HTMLDivElement>(null);
  const { panes, splits } = geometry(draft);
  const name = (id: string) => names.get(id) ?? t("profileNotFound");
  function selectSource(id: string) {
    setSource(id);
    if (id === target) setTarget(ids.find((other) => other !== id) ?? id);
  }
  function move(to: string, side: DropSide, from = source) {
    setDraft((current) => moveWindow(current, from, to, side));
    setLanding(null);
    setDrag(null);
  }
  function resize(event: PointerEvent<HTMLElement>, split: Split) {
    if (
      !event.currentTarget.hasPointerCapture(event.pointerId) ||
      !canvas.current
    )
      return;
    const bounds = canvas.current.getBoundingClientRect();
    const { axis, area } = split;
    const location =
      axis === "x"
        ? (event.clientX - bounds.left) / bounds.width
        : (event.clientY - bounds.top) / bounds.height;
    setDraft((current) =>
      resizeSplit(
        current,
        split.path,
        (location - area[axis]) / (axis === "x" ? area.w : area.h),
      ),
    );
  }
  const landingRect = landing && panes.get(landing.id);
  return (
    <div className="flex flex-col gap-md">
      <p className="text-body-sm text-on-surface-muted">{t("wbEditHint")}</p>
      <div
        ref={canvas}
        data-testid="wb-editor-canvas"
        className="relative aspect-video overflow-hidden rounded-md bg-stage"
      >
        {ids.map((id) => (
          <button
            type="button"
            key={id}
            draggable={ids.length > 1}
            title={name(id)}
            aria-pressed={source === id}
            style={rectStyle(panes.get(id)!)}
            className="absolute overflow-hidden p-2xs text-label-md"
            onClick={() => selectSource(id)}
            onDragStart={(event) => {
              selectSource(id);
              setDrag(id);
              event.dataTransfer.effectAllowed = "move";
              event.dataTransfer.setData("text/plain", "");
            }}
            onDragOver={(event) => {
              if (!drag || drag === id) {
                setLanding(null);
                return;
              }
              event.preventDefault();
              setLanding({ id, side: dropSide(event) });
            }}
            onDrop={(event) => {
              event.preventDefault();
              if (drag && drag !== id) move(id, dropSide(event), drag);
            }}
            onDragEnd={() => {
              setDrag(null);
              setLanding(null);
            }}
          >
            <span
              className={`flex h-full items-center justify-center rounded-sm border px-xs ${source === id ? "border-accent bg-accent-soft text-on-surface" : "border-outline bg-surface text-on-surface"}`}
            >
              <span className="truncate">{name(id)}</span>
            </span>
          </button>
        ))}
        {splits.map((split, i) => {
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
              className={`absolute touch-none rounded-sm hover:bg-accent focus-visible:bg-accent ${vertical ? "-translate-x-1/2 cursor-col-resize" : "-translate-y-1/2 cursor-row-resize"}`}
              onPointerDown={(event) => {
                event.preventDefault();
                event.currentTarget.focus();
                event.currentTarget.setPointerCapture(event.pointerId);
              }}
              onPointerMove={(event) => resize(event, split)}
              onKeyDown={(event) => {
                const keys = vertical
                  ? ["ArrowLeft", "ArrowRight"]
                  : ["ArrowUp", "ArrowDown"];
                const index = keys.indexOf(event.key);
                if (index < 0) return;
                event.preventDefault();
                setDraft((current) =>
                  resizeSplit(
                    current,
                    split.path,
                    split.ratio + (index === 0 ? -0.05 : 0.05),
                  ),
                );
              }}
            />
          );
        })}
        {landing && landingRect && (
          <div
            aria-hidden="true"
            style={rectStyle(landingArea(landingRect, landing.side))}
            className="pointer-events-none absolute flex items-center justify-center rounded-sm border-2 border-accent bg-accent-soft text-label-md text-on-surface"
          >
            {t(commands[landing.side])}
          </div>
        )}
      </div>
      {ids.length > 1 && (
        <>
          <div className="grid grid-cols-2 gap-sm">
            {[true, false].map((isSource) => (
              <label
                key={String(isSource)}
                className="flex min-w-none flex-col gap-xs text-label-sm text-on-surface-muted"
              >
                {t(isSource ? "wbSource" : "wbTarget")}
                <select
                  value={isSource ? source : target}
                  className="min-w-none rounded-md border border-outline bg-surface px-sm py-xs text-body-sm text-on-surface"
                  onChange={(event) =>
                    isSource
                      ? selectSource(event.target.value)
                      : setTarget(event.target.value)
                  }
                >
                  {ids
                    .filter((id) => isSource || id !== source)
                    .map((id) => (
                      <option key={id} value={id}>
                        {name(id)}
                      </option>
                    ))}
                </select>
              </label>
            ))}
          </div>
          <div className="flex flex-wrap gap-xs">
            {(Object.keys(commands) as DropSide[]).map((side) => (
              <Button key={side} size="sm" onClick={() => move(target, side)}>
                {t(commands[side])}
              </Button>
            ))}
          </div>
        </>
      )}
      <div className="flex flex-wrap items-center gap-sm border-t border-outline pt-md">
        <Button size="sm" onClick={() => setDraft(defaultLayout(ids))}>
          {t("wbDefault")}
        </Button>
        <div className="ml-auto flex gap-xs">
          <Button size="sm" onClick={onCancel}>
            {t("cancel")}
          </Button>
          <Button size="sm" variant="primary" onClick={() => onApply(draft)}>
            {t("wbApply")}
          </Button>
        </div>
      </div>
    </div>
  );
}
