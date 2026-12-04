import { useState } from "react";
import { Check, ChevronDown } from "lucide-react";
import { useI18n } from "../../i18n";
import { Button, Popover } from "../../shared/ui";
import {
  arrangements,
  buildLayout,
  commonPresets,
  defaultLayout,
  geometry,
  rectStyle,
  type Axis,
  type Layout,
  type Preset,
} from "./workbench_layout";

function LayoutGlyph({
  layout,
  small = false,
}: {
  layout: Layout;
  small?: boolean;
}) {
  return (
    <span
      aria-hidden="true"
      className={`relative block overflow-hidden rounded-sm bg-outline ${small ? "aspect-square w-(--component-icon-md-size)" : "aspect-video w-full"}`}
    >
      {[...geometry(layout).panes].map(([id, rect]) => (
        <span
          key={id}
          style={rectStyle(rect)}
          className="absolute border border-surface-raised bg-on-surface-subtle"
        />
      ))}
    </span>
  );
}

function presetName(
  { axis, groups }: Preset,
  t: ReturnType<typeof useI18n>["t"],
  locale: string,
) {
  const n = groups.reduce((a, b) => a + b, 0);
  const number = (value: number) =>
    locale === "zh" ? "〇一二三四五六"[value]! : String(value);
  if (n === 1) return t("wbSingle");
  if (groups.every((size) => size === 1) || groups.length === 1) {
    const row = groups.length === 1 ? axis === "y" : axis === "x";
    return t(row ? "wbRow" : "wbColumn", { n: number(n) });
  }
  if (n === 4 && groups.every((size) => size === 2)) return t("wbQuad");
  if (groups.length === 2)
    return t(axis === "y" ? "wbTopBottom" : "wbLeftRight", {
      a: number(groups[0]!),
      b: number(groups[1]!),
    });
  return t(axis === "y" ? "wbRows" : "wbColumns") + " " + groups.join(" + ");
}

function samePositions(a: Layout, b: Layout) {
  const aa = geometry(a).panes;
  const bb = geometry(b).panes;
  return [...aa].every(([id, r]) => {
    const other = bb.get(id);
    return (
      other &&
      Math.max(
        Math.abs(other.x - r.x),
        Math.abs(other.y - r.y),
        Math.abs(other.w - r.w),
        Math.abs(other.h - r.h),
      ) < 0.000001
    );
  });
}

export function LayoutPicker({
  layout,
  ids,
  onApply,
}: {
  layout: Layout;
  ids: string[];
  names?: Map<string, string>;
  onApply: (layout: Layout) => void;
}) {
  const { t, locale } = useI18n();
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<Axis | "common">("common");
  const cards =
    category === "common"
      ? commonPresets(ids.length)
      : arrangements(ids.length).map((groups) => ({ axis: category, groups }));

  function apply(next: Layout) {
    onApply(next);
    setOpen(false);
  }

  return (
    <Popover
      ariaLabel={t("wbLayout")}
      open={open}
      contentClassName="w-full max-w-dialog-md"
      onOpenChange={(next) => {
        if (next) {
          setCategory("common");
        }
        setOpen(next);
      }}
      trigger={
        <Button
          size="sm"
          variant="ghost"
          aria-label={t("wbLayout")}
          data-testid="wb-layout"
        >
          <LayoutGlyph layout={layout} small />
          <span className="hidden sm:inline">{t("wbLayout")}</span>
          <ChevronDown
            aria-hidden="true"
            className="size-(--component-icon-sm-size)"
          />
        </Button>
      }
    >
      <div
        data-testid="wb-layout-popover"
        className="flex flex-1 flex-col gap-sm overflow-hidden"
      >
        {category !== "common" ? (
          <div className="flex gap-xs">
            {(["y", "x"] as Axis[]).map((axis) => (
              <Button
                size="sm"
                key={axis}
                aria-pressed={category === axis}
                onClick={() => setCategory(axis)}
              >
                {t(axis === "y" ? "wbRows" : "wbColumns")}
              </Button>
            ))}
          </div>
        ) : null}
        <div className="grid max-h-dropdown-list grid-cols-2 gap-sm overflow-y-auto sm:grid-cols-3">
          {cards.map((preset) => {
            const candidate = buildLayout(ids, preset.axis, preset.groups);
            const chosen = samePositions(candidate, layout);
            const label = presetName(preset, t, locale);
            return (
              <button
                type="button"
                data-testid="wb-preset"
                key={preset.axis + preset.groups.join("-")}
                aria-pressed={chosen}
                aria-label={label}
                className={`flex flex-col gap-xs rounded-md border p-sm text-left text-label-sm hover:bg-surface-hover focus-visible:outline-2 focus-visible:outline-focus ${chosen ? "border-accent bg-accent-soft" : "border-outline bg-surface"}`}
                onClick={() => apply(candidate)}
              >
                <LayoutGlyph layout={candidate} />
                <span className="flex w-full items-center justify-between gap-xs">
                  <span className="truncate">{label}</span>
                  {chosen ? (
                    <Check
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size) shrink-0"
                    />
                  ) : null}
                </span>
              </button>
            );
          })}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-sm border-t border-outline pt-sm">
          <Button
            size="sm"
            onClick={() => setCategory(category === "common" ? "y" : "common")}
          >
            {t(category === "common" ? "wbMore" : "wbCommon")}
          </Button>
          <Button
            size="sm"
            data-testid="wb-layout-default"
            onClick={() => apply(defaultLayout(ids))}
          >
            {t("wbDefault")}
          </Button>
        </div>
      </div>
    </Popover>
  );
}
